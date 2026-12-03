"""Comandos de administración: python -m app.cli <comando>"""
import argparse
import getpass
import os
import secrets
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import select

from . import infoleg
from .auth import Acceso
from .config import RAIZ, obtener_config
from .corpus import Corpus, DatosFuente
from .db import Bases
from .fuentes import Sitios
from .migraciones import migrar
from .modelos_privados import Estudio
from .presupuesto import Presupuesto
from .router_modelos import Router


def preparar(_):
    """Crea .env con una clave de cifrado nueva. Nunca pisa uno existente ni muestra la clave."""
    ejemplo = (RAIZ / ".env.example").read_text("utf-8")
    texto = ejemplo.replace("ASISTENTE_CLAVE_DB=\n", f"ASISTENTE_CLAVE_DB={secrets.token_hex(32)}\n")
    try:
        fd = os.open(RAIZ / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        sys.exit("Ya existe .env: no se tocó.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texto)
    print("Se creó .env. Guardá una copia segura: sin esa clave no se pueden abrir las bases.")


def _bases() -> Bases:
    c = obtener_config()
    b = Bases(c.carpeta, c.clave_db.get_secret_value())
    migrar(b)
    return b


def cmd_migrar(_):
    _bases()
    print("Bases al día.")


def crear_usuario(a):
    import segno

    b, c = _bases(), obtener_config()
    clave = getpass.getpass("Contraseña (12 caracteres o más): ")
    if clave != getpass.getpass("Repetila: "):
        sys.exit("No coinciden.")
    with b.privada.lectura() as s:
        estudios = s.scalars(select(Estudio.id)).all()
    try:
        u, uri = Acceso(b.privada).crear_usuario(correo=a.correo, nombre=a.nombre, rol=a.rol, clave=clave,
                                                 estudio_id=estudios[0] if estudios else None)
    except ValueError as e:
        sys.exit(str(e))
    Presupuesto(b.privada, Router(c.config_dir / "modelos.yaml")).crear_bolsas(u.estudio_id)
    print("\nEscaneá este código con la aplicación de segundo factor. No se vuelve a mostrar.\n")
    segno.make(uri).terminal(compact=True)


def importar_infoleg(a):
    n, m = infoleg.importar(_bases().publica, a.fichas, a.modificadas, a.datos_al)
    print(f"{n} fichas y {m} modificaciones. Datos al {a.datos_al:%d/%m/%Y}.")


def agregar_fuente(a):
    sitio = Sitios(obtener_config().config_dir / "fuentes.yaml").de(a.url)
    datos = DatosFuente(a.tipo, a.titulo, a.jurisdiccion, numero=a.numero, url=a.url,
                        oficial=sitio is not None and a.tipo != "doctrina", infoleg_id=a.infoleg_id)
    try:
        version, nueva = Corpus(_bases().publica).agregar(datos, a.archivo.read_bytes(), texto_al=a.texto_al)
    except ValueError as e:
        sys.exit(str(e))
    print(f"{'Cargada' if nueva else 'Ya estaba'}: {version} ({'oficial' if datos.oficial else 'no oficial'})")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(required=True)
    sub.add_parser("preparar", help="crea .env con una clave nueva").set_defaults(f=preparar)
    sub.add_parser("migrar", help="crea o actualiza las bases").set_defaults(f=cmd_migrar)
    u = sub.add_parser("crear-usuario")
    u.add_argument("correo")
    u.add_argument("nombre")
    u.add_argument("rol", choices=["abogada", "admin"])
    u.set_defaults(f=crear_usuario)
    i = sub.add_parser("importar-infoleg")
    i.add_argument("fichas", type=Path)
    i.add_argument("modificadas", type=Path)
    i.add_argument("--datos-al", type=date.fromisoformat, required=True, help="fecha de los datos, AAAA-MM-DD")
    i.set_defaults(f=importar_infoleg)
    g = sub.add_parser("agregar-fuente", help="carga una norma o doctrina (los fallos, desde la aplicación)")
    g.add_argument("archivo", type=Path)
    g.add_argument("titulo")
    g.add_argument("jurisdiccion")
    g.add_argument("--tipo", choices=["norma", "doctrina"], default="norma")
    g.add_argument("--numero")
    g.add_argument("--url")
    g.add_argument("--texto-al", type=date.fromisoformat, help="fecha hasta la que está actualizado el texto")
    g.add_argument("--infoleg-id", type=int)
    g.set_defaults(f=agregar_fuente)
    a = p.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
