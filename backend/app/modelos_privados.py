"""Tablas privadas. Todo lleva estudio_id para sumar profesionales sin rehacer el sistema."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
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
    correo: Mapped[str] = mapped_column(String(200), unique=True)
    nombre: Mapped[str] = mapped_column(String(200))
    rol: Mapped[str] = mapped_column(String(20))  # abogada | admin
    clave_hash: Mapped[str] = mapped_column(String(300))
    totp_secreto: Mapped[str] = mapped_column(String(64))
    totp_ultimo_paso: Mapped[int] = mapped_column(default=0)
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
