import pytest

from app.auth import Acceso
from app.config import RAIZ
from app.db import Bases
from app.migraciones import migrar
from app.presupuesto import Presupuesto
from app.router_modelos import Router

CLAVE = "contraseña-de-prueba"


@pytest.fixture
def bases(tmp_path):
    b = Bases(tmp_path, "ab" * 32)
    migrar(b)
    yield b
    b.publica.motor.dispose()
    b.privada.motor.dispose()


@pytest.fixture
def router():
    return Router(RAIZ / "config" / "modelos.yaml")


@pytest.fixture
def acceso(bases):
    return Acceso(bases.privada)


@pytest.fixture
def abogada(acceso):
    return acceso.crear_usuario(correo="abogada@ejemplo.test", nombre="Abogada", rol="abogada", clave=CLAVE)[0]


@pytest.fixture
def admin(acceso, abogada):
    return acceso.crear_usuario(correo="admin@ejemplo.test", nombre="Admin", rol="admin", clave=CLAVE,
                                estudio_id=abogada.estudio_id)[0]


@pytest.fixture
def presupuesto(bases, router, abogada):
    p = Presupuesto(bases.privada, router)
    p.crear_bolsas(abogada.estudio_id)
    return p
