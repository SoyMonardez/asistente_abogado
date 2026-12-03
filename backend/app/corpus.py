"""Base jurídica pública: ingesta, versiones y lectura con contexto."""
import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import or_, select

from .db import Base
from .extraccion import dividir, extraer
from .modelos_publicos import (ArchivoFuente, Bloque, EstadoInfoleg, FichaInfoleg, Fuente, ModificacionInfoleg,
                               VersionFuente)

TIPOS = {"norma", "fallo", "doctrina"}
ROLES_FALLO = {"decision", "disidencia", "argumento_parte", "sin_clasificar"}


@dataclass
class DatosFuente:
    tipo: str
    titulo: str
    jurisdiccion: str
    numero: str | None = None
    ramas: list[str] = field(default_factory=list)
    oficial: bool = False
    url: str | None = None
    fecha: date | None = None
    tribunal: str | None = None
    caratula: str | None = None
    derogada: bool = False
    infoleg_id: int | None = None


@dataclass
class Vigencia:
    estado: str  # sin_modificatorias | posible_cambio | derogada | no_verificable
    texto: str


class Corpus:
    def __init__(self, base: Base):
        self.base = base

    def agregar(self, datos: DatosFuente, contenido: bytes, *, metodo: str = "archivo",
                fuente_id: str | None = None, consultada_en: datetime | None = None,
                texto_al: date | None = None) -> tuple[str, bool]:
        """Devuelve (version_id, es_nueva). El mismo archivo no se guarda dos veces."""
        if datos.tipo not in TIPOS:
            raise ValueError("Solo normas, fallos o doctrina: los documentos del caso van al expediente")
        if datos.tipo == "fallo" and not (datos.tribunal and datos.fecha and datos.caratula):
            raise ValueError("Un fallo necesita tribunal, fecha y carátula")
        huella = hashlib.sha256(contenido).hexdigest()
        with self.base.lectura() as s:
            repetida = self._repetida(s, huella, fuente_id)
        if repetida:
            return repetida, False
        e = extraer(contenido)
        recortes = dividir(e)
        with self.base.escritura() as s:
            # Otro proceso pudo cargarlo mientras se leía el archivo.
            repetida = self._repetida(s, huella, fuente_id)
            if repetida:
                return repetida, False
            if fuente_id is None:
                f = Fuente(**datos.__dict__, primaria=datos.oficial and datos.tipo != "doctrina")
                s.add(f)
                s.flush()
                fuente_id = f.id
            elif s.get(Fuente, fuente_id) is None:
                raise ValueError("La fuente no existe")
            v = VersionFuente(fuente_id=fuente_id, hash=huella, metodo=metodo, formato=e.formato,
                              texto=e.texto, avisos=e.avisos, texto_al=texto_al)
            if consultada_en:
                v.consultada_en = consultada_en
            s.add(v)
            s.flush()
            s.add(ArchivoFuente(version_id=v.id, contenido=contenido))
            # El rol de cada parte de un fallo lo clasifica la abogada.
            rol = "sin_clasificar" if datos.tipo == "fallo" else "texto"
            s.add_all(Bloque(version_id=v.id, orden=i, articulo=r.articulo, pagina=r.pagina, rol=rol,
                             inicio=r.inicio, fin=r.fin, texto=e.texto[r.inicio:r.fin])
                      for i, r in enumerate(recortes))
            return v.id, True

    def clasificar(self, bloque_id: int, rol: str) -> bool:
        """La abogada indica qué parte de un fallo es cada bloque. El texto no se toca."""
        if rol not in ROLES_FALLO:
            raise ValueError("Rol desconocido")
        with self.base.escritura() as s:
            b = s.get(Bloque, bloque_id)
            if b is None or s.get(Fuente, s.get(VersionFuente, b.version_id).fuente_id).tipo != "fallo":
                return False
            b.rol = rol
            return True

    def archivo(self, version_id: str) -> tuple[str, bytes] | None:
        with self.base.lectura() as s:
            a = s.get(ArchivoFuente, version_id)
            return (s.get(VersionFuente, version_id).formato, a.contenido) if a else None

    @staticmethod
    def _repetida(s, huella: str, fuente_id: str | None) -> str | None:
        v = s.scalar(select(VersionFuente).where(VersionFuente.hash == huella))
        if v and fuente_id and v.fuente_id != fuente_id:
            raise ValueError("Ese archivo ya está cargado como otra fuente")
        return v.id if v else None

    def contexto(self, bloque_id: int, vecinos: int = 1) -> dict | None:
        """Pasaje, artículo completo y entorno: lo que muestra el panel derecho."""
        with self.base.lectura() as s:
            b = s.get(Bloque, bloque_id)
            if b is None:
                return None
            v = s.get(VersionFuente, b.version_id)
            f = s.get(Fuente, v.fuente_id)
            todos = s.scalars(select(Bloque).where(Bloque.version_id == v.id).order_by(Bloque.orden)).all()
            a = z = b.orden
            if b.articulo:  # un artículo largo ocupa varios bloques seguidos
                while a > 0 and todos[a - 1].articulo == b.articulo:
                    a -= 1
                while z + 1 < len(todos) and todos[z + 1].articulo == b.articulo:
                    z += 1
            return {"bloque": b, "version": v, "fuente": f, "articulo": todos[a:z + 1],
                    "antes": todos[max(0, a - vecinos):a], "despues": todos[z + 1:z + 1 + vecinos],
                    "vigencia": self._vigencia(s, f, v)}

    @staticmethod
    def _vigencia(s, f: Fuente, v: VersionFuente) -> Vigencia:
        """Nunca dice 'vigente': informa qué se pudo contrastar y hasta cuándo."""
        if f.derogada:
            return Vigencia("derogada", "Marcada como derogada")
        estado = s.get(EstadoInfoleg, 1)
        if f.tipo != "norma" or f.jurisdiccion != "nacional" or not f.infoleg_id or not estado \
                or s.get(FichaInfoleg, f.infoleg_id) is None:
            return Vigencia("no_verificable", "No se pudo contrastar su vigencia")
        if v.texto_al is None:
            return Vigencia("no_verificable", "No consta a qué fecha está actualizado este texto")
        if estado.datos_al < v.texto_al:
            return Vigencia("no_verificable",
                            f"Los datos de InfoLEG son del {estado.datos_al:%d/%m/%Y}, anteriores a este texto")
        n = len(s.scalars(select(ModificacionInfoleg.modificatoria_id).where(
            ModificacionInfoleg.modificada_id == f.infoleg_id,
            or_(ModificacionInfoleg.fecha_boletin >= v.texto_al,
                ModificacionInfoleg.fecha_boletin.is_(None)))).all())
        if n:
            return Vigencia("posible_cambio", f"Posible cambio: {n} norma(s) pudieron modificarla después del {v.texto_al:%d/%m/%Y}")
        return Vigencia("sin_modificatorias",
                        f"Texto al {v.texto_al:%d/%m/%Y}, sin modificatorias posteriores según InfoLEG "
                        f"al {estado.datos_al:%d/%m/%Y}")
