"""Migraciones Alembic de las dos bases, con historiales separados."""
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine

from .db import BasePrivada, BasePublica, Bases
from . import modelos_privados, modelos_publicos  # noqa: F401  (registran las tablas)

CARPETA = Path(__file__).resolve().parents[1] / "migrations"
METADATOS = {"publica": BasePublica.metadata, "privada": BasePrivada.metadata}


def configurar(nombre: str, motor: Engine) -> AlembicConfig:
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(CARPETA / nombre))
    cfg.attributes.update(motor=motor, metadata=METADATOS[nombre])
    return cfg


def migrar(bases: Bases) -> None:
    for nombre in METADATOS:
        command.upgrade(configurar(nombre, getattr(bases, nombre).motor), "head")
