"""Base jurídica pública. Nunca guarda documentos de expedientes."""
from datetime import date, datetime

from sqlalchemy import JSON, ForeignKey, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import BasePublica
from .modelos_privados import ahora, nuevo_id


class Fuente(BasePublica):
    __tablename__ = "fuentes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    tipo: Mapped[str] = mapped_column(String(20))  # norma | fallo | doctrina
    titulo: Mapped[str] = mapped_column(String(400))
    numero: Mapped[str | None] = mapped_column(String(40), index=True)
    jurisdiccion: Mapped[str] = mapped_column(String(40))  # nacional | san_juan | ...
    ramas: Mapped[list] = mapped_column(JSON, default=list)
    oficial: Mapped[bool] = mapped_column(default=False)
    primaria: Mapped[bool] = mapped_column(default=False)
    url: Mapped[str | None] = mapped_column(String(800))
    fecha: Mapped[date | None]
    tribunal: Mapped[str | None] = mapped_column(String(200))
    caratula: Mapped[str | None] = mapped_column(String(400))
    derogada: Mapped[bool] = mapped_column(default=False)
    infoleg_id: Mapped[int | None] = mapped_column(index=True)
    creada_en: Mapped[datetime] = mapped_column(default=ahora)


class VersionFuente(BasePublica):
    """Instantánea inmutable. Los bloques son recortes exactos de `texto`."""

    __tablename__ = "versiones_fuente"
    __table_args__ = (UniqueConstraint("fuente_id", "hash"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    fuente_id: Mapped[str] = mapped_column(ForeignKey("fuentes.id"), index=True)
    hash: Mapped[str] = mapped_column(String(64), index=True)
    metodo: Mapped[str] = mapped_column(String(20))  # archivo | backend | web_fetch
    formato: Mapped[str] = mapped_column(String(10))  # pdf | html | txt
    texto: Mapped[str] = mapped_column(Text)
    avisos: Mapped[list] = mapped_column(JSON, default=list)
    texto_al: Mapped[date | None]  # hasta qué fecha está actualizado el texto; no es la de descarga
    consultada_en: Mapped[datetime] = mapped_column(default=ahora)


class ArchivoFuente(BasePublica):
    """Archivo original, para mostrar el PDF tal como se cargó."""

    __tablename__ = "archivos_fuente"
    version_id: Mapped[str] = mapped_column(ForeignKey("versiones_fuente.id"), primary_key=True)
    contenido: Mapped[bytes] = mapped_column(LargeBinary)


class Bloque(BasePublica):
    __tablename__ = "bloques"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("versiones_fuente.id"), index=True)
    orden: Mapped[int]
    articulo: Mapped[str | None] = mapped_column(String(30))
    pagina: Mapped[int | None]
    rol: Mapped[str] = mapped_column(String(20), default="texto")
    inicio: Mapped[int]
    fin: Mapped[int]
    texto: Mapped[str] = mapped_column(Text)


class FichaInfoleg(BasePublica):
    __tablename__ = "infoleg_fichas"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    tipo: Mapped[str] = mapped_column(String(40))
    numero: Mapped[str | None] = mapped_column(String(20), index=True)
    titulo: Mapped[str | None] = mapped_column(String(400))
    sumario: Mapped[str | None] = mapped_column(String(400))
    fecha_boletin: Mapped[date | None]
    url_original: Mapped[str | None] = mapped_column(String(200))
    url_actualizada: Mapped[str | None] = mapped_column(String(200))


class ModificacionInfoleg(BasePublica):
    __tablename__ = "infoleg_modificaciones"
    modificada_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    modificatoria_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    tipo: Mapped[str] = mapped_column(String(40))
    numero: Mapped[str | None] = mapped_column(String(20))
    fecha_boletin: Mapped[date | None]


class EstadoInfoleg(BasePublica):
    """Fecha de los datos importados: sin ella no se puede informar vigencia."""

    __tablename__ = "infoleg_estado"
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    datos_al: Mapped[date]
    importado_en: Mapped[datetime] = mapped_column(default=ahora)
