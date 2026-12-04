"""Acceso: usuario y contraseña (Argon2), bloqueo por intentos y sesiones guardadas solo como hash."""
import hashlib
import re
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from sqlalchemy import delete, select

from .auditoria import auditar
from .db import Base
from .modelos_privados import Estudio, Sesion, Usuario, ahora

MAX_INTENTOS = 5
BLOQUEO = timedelta(minutes=15)
_USUARIO = re.compile(r"[a-z0-9][a-z0-9._-]{2,39}")
_hasher = PasswordHasher()
# Mismo costo exista o no el usuario, para no revelar quién tiene cuenta.
_HASH_FALSO = _hasher.hash(secrets.token_hex(16))


class AccesoDenegado(Exception):
    pass


def normalizar(usuario: str) -> str:
    return usuario.strip().lower()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _clave_ok(hash_guardado: str, clave: str) -> bool:
    try:
        return _hasher.verify(hash_guardado, clave)
    except (Argon2Error, InvalidHashError):
        return False


class Acceso:
    def __init__(self, base: Base, horas: int = 12):
        self.base, self.duracion = base, timedelta(hours=horas)

    def crear_usuario(self, *, usuario: str, nombre: str, rol: str, clave: str,
                      estudio_id: str | None = None, estudio: str = "Estudio") -> Usuario:
        usuario = normalizar(usuario)
        if not _USUARIO.fullmatch(usuario):
            raise ValueError("El usuario va sin espacios: letras, números, punto, guion o guion bajo (3 a 40)")
        if rol not in {"abogada", "admin"}:
            raise ValueError("Rol desconocido")
        if len(clave) < 12:
            raise ValueError("La contraseña debe tener al menos 12 caracteres")
        with self.base.escritura() as s:
            if s.scalar(select(Usuario.id).where(Usuario.usuario == usuario)):
                raise ValueError("Ese usuario ya existe")
            if estudio_id is None:
                e = Estudio(nombre=estudio)
                s.add(e)
                s.flush()
                estudio_id = e.id
            u = Usuario(estudio_id=estudio_id, usuario=usuario, nombre=nombre, rol=rol, clave_hash=_hasher.hash(clave))
            s.add(u)
            s.flush()
            auditar(s, "usuario_creado", estudio_id=estudio_id, objeto=u.id, detalle={"rol": rol})
        return u

    def entrar(self, usuario: str, clave: str) -> str:
        token = None
        # La excepción se lanza fuera de la transacción: el intento fallido debe quedar guardado.
        with self.base.escritura() as s:
            u = s.scalar(select(Usuario).where(Usuario.usuario == normalizar(usuario)))
            clave_ok = _clave_ok(u.clave_hash if u else _HASH_FALSO, clave)
            if u is not None and not (u.bloqueado_hasta and u.bloqueado_hasta > ahora()):
                if not clave_ok:
                    u.intentos_fallidos += 1
                    if u.intentos_fallidos >= MAX_INTENTOS:
                        u.bloqueado_hasta, u.intentos_fallidos = ahora() + BLOQUEO, 0
                    auditar(s, "acceso_fallido", estudio_id=u.estudio_id, usuario_id=u.id)
                else:
                    u.intentos_fallidos, u.bloqueado_hasta = 0, None
                    token = secrets.token_urlsafe(32)
                    s.execute(delete(Sesion).where(Sesion.vence_en < ahora()))
                    s.add(Sesion(token_hash=_hash_token(token), usuario_id=u.id,
                                 vence_en=ahora() + self.duracion))
                    auditar(s, "acceso", estudio_id=u.estudio_id, usuario_id=u.id)
        if token is None:
            raise AccesoDenegado("Usuario o contraseña incorrectos")
        return token

    def usuario_de(self, token: str | None) -> Usuario | None:
        if not token:
            return None
        with self.base.lectura() as s:
            return s.scalar(select(Usuario).join(Sesion, Sesion.usuario_id == Usuario.id).where(
                Sesion.token_hash == _hash_token(token), Sesion.vence_en > ahora()))

    def salir(self, token: str) -> None:
        with self.base.escritura() as s:
            s.execute(delete(Sesion).where(Sesion.token_hash == _hash_token(token)))
