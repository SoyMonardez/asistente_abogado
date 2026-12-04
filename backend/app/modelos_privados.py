"""Tablas privadas. Todo lleva estudio_id para sumar profesionales sin rehacer el sistema."""
from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, ForeignKey, Index, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import BasePrivada


def nuevo_id() -> str:
    return uuid4().hex


def ahora() -> datetime:
    """UTC sin zona: SQLite no guarda zonas y PostgreSQL lo acepta igual."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Estudio(BasePrivada):
    __tablename__ = "estudios"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    nombre: Mapped[str] = mapped_column(String(200))
    creado_en: Mapped[datetime] = mapped_column(default=ahora)


class Usuario(BasePrivada):
    __tablename__ = "usuarios"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    estudio_id: Mapped[str] = mapped_column(ForeignKey("estudios.id"), index=True)
    usuario: Mapped[str] = mapped_column(String(200), unique=True)
    nombre: Mapped[str] = mapped_column(String(200))
    rol: Mapped[str] = mapped_column(String(20))  # abogada | admin
    clave_hash: Mapped[str] = mapped_column(String(300))
    intentos_fallidos: Mapped[int] = mapped_column(default=0)
    bloqueado_hasta: Mapped[datetime | None]
    creado_en: Mapped[datetime] = mapped_column(default=ahora)


class Sesion(BasePrivada):
    __tablename__ = "sesiones"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    usuario_id: Mapped[str] = mapped_column(ForeignKey("usuarios.id"), index=True)
    vence_en: Mapped[datetime]
    creada_en: Mapped[datetime] = mapped_column(default=ahora)


class Auditoria(BasePrivada):
    __tablename__ = "auditoria"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    estudio_id: Mapped[str | None] = mapped_column(String(32), index=True)
    usuario_id: Mapped[str | None] = mapped_column(String(32))
    accion: Mapped[str] = mapped_column(String(80))
    objeto: Mapped[str | None] = mapped_column(String(120))
    detalle: Mapped[dict] = mapped_column(JSON, default=dict)
    en: Mapped[datetime] = mapped_column(default=ahora, index=True)


class Trabajo(BasePrivada):
    """Cola persistente: sobrevive a cortes de voz, recargas y reinicios."""

    __tablename__ = "trabajos"
    __table_args__ = (
        UniqueConstraint("estudio_id", "clave_idempotencia"),
        Index("ix_trabajos_cola", "estado", "tipo", "creado_en"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    estudio_id: Mapped[str] = mapped_column(ForeignKey("estudios.id"))
    usuario_id: Mapped[str] = mapped_column(ForeignKey("usuarios.id"))
    tipo: Mapped[str] = mapped_column(String(40))
    clave_idempotencia: Mapped[str] = mapped_column(String(100))
    datos: Mapped[dict] = mapped_column(JSON, default=dict)
    estado: Mapped[str] = mapped_column(String(20), default="pendiente")
    intentos: Mapped[int] = mapped_column(default=0)
    max_intentos: Mapped[int] = mapped_column(default=2)
    worker: Mapped[str | None] = mapped_column(String(80))
    arriendo_hasta: Mapped[datetime | None]
    resultado: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(500))
    creado_en: Mapped[datetime] = mapped_column(default=ahora)
    terminado_en: Mapped[datetime | None]


class EventoTrabajo(BasePrivada):
    """Avances reales: alimentan la pantalla y las frases de la voz."""

    __tablename__ = "eventos_trabajo"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    trabajo_id: Mapped[str] = mapped_column(ForeignKey("trabajos.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(40))
    datos: Mapped[dict] = mapped_column(JSON, default=dict)
    en: Mapped[datetime] = mapped_column(default=ahora)


class Bolsa(BasePrivada):
    """Saldo separado. Importes en microdólares enteros, sin decimales flotantes."""

    __tablename__ = "bolsas"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    estudio_id: Mapped[str] = mapped_column(ForeignKey("estudios.id"))
    nombre: Mapped[str] = mapped_column(String(20))  # interna | abogada | voz
    total: Mapped[int]
    tope_diario: Mapped[int | None]
    __table_args__ = (UniqueConstraint("estudio_id", "nombre"),)


class Movimiento(BasePrivada):
    __tablename__ = "movimientos"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    bolsa_id: Mapped[str] = mapped_column(ForeignKey("bolsas.id"), index=True)
    funcion: Mapped[str] = mapped_column(String(40))
    modelo: Mapped[str | None] = mapped_column(String(60))
    investigacion_id: Mapped[str | None] = mapped_column(String(32), index=True)
    estado: Mapped[str] = mapped_column(String(20))  # reservado | liquidado | liberado
    reservado: Mapped[int]
    real: Mapped[int | None]
    uso: Mapped[dict] = mapped_column(JSON, default=dict)
    en: Mapped[datetime] = mapped_column(default=ahora, index=True)


class AlertaGasto(BasePrivada):
    __tablename__ = "alertas_gasto"
    __table_args__ = (UniqueConstraint("bolsa_id", "umbral"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    bolsa_id: Mapped[str] = mapped_column(ForeignKey("bolsas.id"))
    umbral: Mapped[int]
    en: Mapped[datetime] = mapped_column(default=ahora)


# --- expedientes (solo casos ficticios hasta la revisión de privacidad) --------
class Expediente(BasePrivada):
    __tablename__ = "expedientes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    estudio_id: Mapped[str] = mapped_column(ForeignKey("estudios.id"), index=True)
    caratula: Mapped[str] = mapped_column(String(400))
    numero: Mapped[str | None] = mapped_column(String(60))
    fuero: Mapped[str | None] = mapped_column(String(60))
    jurisdiccion: Mapped[str] = mapped_column(String(40), default="san_juan")
    estado: Mapped[str] = mapped_column(String(20), default="abierto")  # abierto | archivado
    creado_en: Mapped[datetime] = mapped_column(default=ahora)


class DocumentoExpediente(BasePrivada):
    """Texto extraído e inmutable. Los bloques son recortes exactos, para citar hechos."""

    __tablename__ = "documentos_expediente"
    __table_args__ = (UniqueConstraint("expediente_id", "hash"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    expediente_id: Mapped[str] = mapped_column(ForeignKey("expedientes.id"), index=True)
    nombre: Mapped[str] = mapped_column(String(200))
    origen: Mapped[str] = mapped_column(String(20), default="archivo")  # archivo | transcripcion
    formato: Mapped[str] = mapped_column(String(10))
    hash: Mapped[str] = mapped_column(String(64))
    texto: Mapped[str] = mapped_column(Text)
    avisos: Mapped[list] = mapped_column(JSON, default=list)
    creado_en: Mapped[datetime] = mapped_column(default=ahora)
    # Una lectura con IA deriva de su imagen; una foto de un chat, del chat.
    deriva_de: Mapped[str | None] = mapped_column(String(32))


class ArchivoExpediente(BasePrivada):
    __tablename__ = "archivos_expediente"
    documento_id: Mapped[str] = mapped_column(ForeignKey("documentos_expediente.id"), primary_key=True)
    contenido: Mapped[bytes] = mapped_column(LargeBinary)


class BloqueExpediente(BasePrivada):
    __tablename__ = "bloques_expediente"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    documento_id: Mapped[str] = mapped_column(ForeignKey("documentos_expediente.id"), index=True)
    orden: Mapped[int]
    pagina: Mapped[int | None]
    inicio: Mapped[int]
    fin: Mapped[int]
    texto: Mapped[str] = mapped_column(Text)
    fecha: Mapped[datetime | None]  # en chats: cuándo se mandó el mensaje
    autor: Mapped[str | None] = mapped_column(String(120))  # en chats: quién lo mandó


class Nota(BasePrivada):
    __tablename__ = "notas"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    expediente_id: Mapped[str] = mapped_column(ForeignKey("expedientes.id"), index=True)
    usuario_id: Mapped[str] = mapped_column(ForeignKey("usuarios.id"))
    texto: Mapped[str] = mapped_column(Text)
    creada_en: Mapped[datetime] = mapped_column(default=ahora)


class Vencimiento(BasePrivada):
    """Agenda. Los plazos los carga la abogada: el sistema todavía no los calcula."""

    __tablename__ = "vencimientos"
    __table_args__ = (Index("ix_vencimientos_agenda", "estudio_id", "hecho", "fecha"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    estudio_id: Mapped[str] = mapped_column(ForeignKey("estudios.id"))
    expediente_id: Mapped[str | None] = mapped_column(ForeignKey("expedientes.id"), index=True)
    titulo: Mapped[str] = mapped_column(String(300))
    fecha: Mapped[date]
    tipo: Mapped[str] = mapped_column(String(20), default="vencimiento")  # vencimiento | audiencia | recordatorio
    hecho: Mapped[bool] = mapped_column(default=False)
    creado_en: Mapped[datetime] = mapped_column(default=ahora)


# --- voz ---------------------------------------------------------------------
class Grabacion(BasePrivada):
    """Audio de una entrevista o audiencia. Se transcribe en el propio servidor: no sale a ningún proveedor."""

    __tablename__ = "grabaciones"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    expediente_id: Mapped[str] = mapped_column(ForeignKey("expedientes.id"), index=True)
    nombre: Mapped[str] = mapped_column(String(200))
    formato: Mapped[str] = mapped_column(String(10))  # mp3 | wav | ogg | m4a | webm
    contenido: Mapped[bytes] = mapped_column(LargeBinary)
    documento_id: Mapped[str | None] = mapped_column(ForeignKey("documentos_expediente.id"))
    creada_en: Mapped[datetime] = mapped_column(default=ahora)


class Audio(BasePrivada):
    """Lectura en voz de una respuesta ya generada: escucharla otra vez no vuelve a pagar."""

    __tablename__ = "audios"
    __table_args__ = (UniqueConstraint("trabajo_id", "hash"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    trabajo_id: Mapped[str] = mapped_column(ForeignKey("trabajos.id"))
    hash: Mapped[str] = mapped_column(String(64))
    tipo: Mapped[str] = mapped_column(String(40))
    contenido: Mapped[bytes] = mapped_column(LargeBinary)
    creado_en: Mapped[datetime] = mapped_column(default=ahora)


# --- conversación con el asistente -------------------------------------------
class Conversacion(BasePrivada):
    __tablename__ = "conversaciones"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    estudio_id: Mapped[str] = mapped_column(ForeignKey("estudios.id"), index=True)
    expediente_id: Mapped[str | None] = mapped_column(ForeignKey("expedientes.id"), index=True)
    usuario_id: Mapped[str] = mapped_column(ForeignKey("usuarios.id"))
    titulo: Mapped[str] = mapped_column(String(200))
    creada_en: Mapped[datetime] = mapped_column(default=ahora)


class Turno(BasePrivada):
    """Cada pregunta es una investigación completa: pasa por las mismas compuertas."""

    __tablename__ = "turnos"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    conversacion_id: Mapped[str] = mapped_column(ForeignKey("conversaciones.id"), index=True)
    trabajo_id: Mapped[str] = mapped_column(ForeignKey("trabajos.id"), unique=True)
    creado_en: Mapped[datetime] = mapped_column(default=ahora)


class Dictado(BasePrivada):
    """Audio de una pregunta dicha en voz. Se borra apenas se transcribe."""

    __tablename__ = "dictados"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=nuevo_id)
    estudio_id: Mapped[str] = mapped_column(ForeignKey("estudios.id"))
    contenido: Mapped[bytes] = mapped_column(LargeBinary)
    creado_en: Mapped[datetime] = mapped_column(default=ahora)
