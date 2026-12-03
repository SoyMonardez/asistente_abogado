"""Acceso a datos: dos bases SQLCipher, pública (jurídica) y privada (expedientes)."""
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, MetaData, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlcipher3 import dbapi2 as sqlcipher

NOMBRES = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class BasePublica(DeclarativeBase):
    metadata = MetaData(naming_convention=NOMBRES)


class BasePrivada(DeclarativeBase):
    metadata = MetaData(naming_convention=NOMBRES)


def crear_motor(ruta: Path, clave_hex: str) -> Engine:
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    def conectar():
        con = sqlcipher.connect(str(ruta), check_same_thread=False, isolation_level=None)
        con.execute(f"PRAGMA key = \"x'{clave_hex}'\"")
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA busy_timeout = 8000")
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA temp_store = MEMORY")
        return con

    motor = create_engine(f"sqlite:///{ruta}", module=sqlcipher, creator=conectar)

    @event.listens_for(motor, "begin")
    def _begin(con):
        # Escribir toma el candado al empezar: evita que dos trabajos reserven el mismo saldo.
        inmediata = con.get_execution_options().get("inmediata", False)
        con.exec_driver_sql("BEGIN IMMEDIATE" if inmediata else "BEGIN")

    return motor


class Base:
    """Par de sesiones de una base: lectura() y escritura()."""

    def __init__(self, motor: Engine):
        self.motor = motor
        self._leer = sessionmaker(motor, expire_on_commit=False)
        self._escribir = sessionmaker(
            motor.execution_options(inmediata=True), expire_on_commit=False
        )

    @contextmanager
    def lectura(self) -> Iterator[Session]:
        with self._leer() as s:
            yield s

    @contextmanager
    def escritura(self) -> Iterator[Session]:
        with self._escribir.begin() as s:
            yield s


class Bases:
    def __init__(self, carpeta: Path, clave_hex: str):
        self.publica = Base(crear_motor(carpeta / "publica.db", clave_hex))
        self.privada = Base(crear_motor(carpeta / "privada.db", clave_hex))
