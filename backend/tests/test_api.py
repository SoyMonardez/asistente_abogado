import time

import pyotp
import pytest
from fastapi.testclient import TestClient

from app.config import RAIZ, Config
from app.fuentes import Sitios
from app.auth import Acceso
from app.main import crear_app
from app.presupuesto import Presupuesto
from app.router_modelos import Router
from tests.conftest import CLAVE

ORIGEN = {"Origin": "http://localhost:5173"}
LEY = "LEY DE PRUEBA\nARTÍCULO 1.- La indemnización se calcula según esta ley de prueba.\n".encode()


@pytest.fixture
def app(tmp_path):
    a = crear_app(Config(_env_file=None, clave_db="ab" * 32, datos=tmp_path, cookie_segura=False))
    acceso = Acceso(a.state.bases.privada)
    u, _ = acceso.crear_usuario(correo="abogada@ejemplo.test", nombre="Abogada", rol="abogada", clave=CLAVE)
    acceso.crear_usuario(correo="admin@ejemplo.test", nombre="Admin", rol="admin", clave=CLAVE, estudio_id=u.estudio_id)
    Presupuesto(a.state.bases.privada, Router(RAIZ / "config" / "modelos.yaml")).crear_bolsas(u.estudio_id)
    return a


def cliente(app, rol=None):
    c = TestClient(app, headers=ORIGEN)
    if rol:
        from sqlalchemy import select
        from app.modelos_privados import Usuario
        with app.state.bases.privada.lectura() as s:
            secreto = s.scalar(select(Usuario.totp_secreto).where(Usuario.rol == rol))
        r = c.post("/api/entrar", json={"correo": f"{rol}@ejemplo.test", "clave": CLAVE,
                                        "codigo": pyotp.TOTP(secreto).at(int(time.time()))})
        assert r.status_code == 200, r.text
    return c


def subir(c, contenido=LEY, **datos):
    base = {"tipo": "norma", "titulo": "Ley de Prueba", "jurisdiccion": "nacional"}
    return c.post("/api/fuentes", data=base | datos, files={"archivo": ("ley.txt", contenido)})


def test_todo_exige_sesion(app):
    c = cliente(app)
    libres = {"/api/salud", "/api/entrar"}
    vistas = 0
    for r in app.routes:
        if r.path in libres:
            continue
        for m in r.methods - {"HEAD"}:
            ruta = r.path.replace("{bloque_id}", "1").replace("{version_id}", "x").replace("{trabajo_id}", "x")
            assert c.request(m, ruta).status_code == 401, ruta
            vistas += 1
    assert vistas >= 10


def test_cookie_y_cabeceras(app):
    c = cliente(app, "abogada")
    assert c.get("/api/yo").json() == {"nombre": "Abogada", "rol": "abogada", "entorno": "demo", "ia": "simulado"}
    r = c.get("/api/salud")
    assert "default-src 'none'" in r.headers["content-security-policy"] and r.headers["cache-control"] == "no-store"
    c.post("/api/salir")
    assert c.get("/api/yo").status_code == 401


def test_origen_tamano_y_codigo(app):
    c = cliente(app, "abogada")
    assert c.post("/api/salir", headers={"Origin": "https://ajeno.test"}).status_code == 403
    assert TestClient(app).post("/api/entrar", json={}).status_code == 403  # sin origen
    assert subir(c, b"x" * (17 * 1024 * 1024)).status_code == 413
    r = c.post("/api/entrar", json={"correo": "a", "clave": "b", "codigo": "１２３４５６"})
    assert r.status_code == 422  # dígitos no ASCII


def test_consumo_solo_admin(app):
    assert cliente(app, "abogada").get("/api/admin/consumo").status_code == 403
    assert {b["bolsa"] for b in cliente(app, "admin").get("/api/admin/consumo").json()} == {"interna", "abogada", "voz"}


def test_cargar_buscar_y_abrir(app):
    c = cliente(app, "abogada")
    r = subir(c, url="https://servicios.infoleg.gob.ar/x", texto_al="2026-01-01")
    assert r.status_code == 201 and r.json()["oficial"] is True
    h = c.post("/api/fuentes/buscar", json={"texto": "indemnización"}).json()
    d = c.get(f"/api/fuentes/bloques/{h[0]['bloque_id']}").json()
    assert d["pasaje"]["texto"].startswith("ARTÍCULO 1.-") and d["copia"]["texto_al"] == "2026-01-01"
    assert d["vigencia"]["estado"] == "no_verificable" and d["fuente"]["sitio"] == "InfoLEG"
    a = c.get(f"/api/fuentes/copias/{d['copia']['id']}/archivo")
    assert a.content == LEY and a.headers["content-type"].startswith("text/plain")


def test_rechazos_de_carga(app):
    c = cliente(app, "abogada")
    assert subir(c, tipo="expediente").status_code == 422
    assert subir(c, tipo="fallo").status_code == 422  # falta tribunal, fecha y carátula
    assert subir(c, url="javascript:alert(1)").status_code == 422
    assert subir(c).json()["oficial"] is False
    assert subir(c, LEY + b"otra doctrina", tipo="doctrina", url="https://saij.gob.ar/x").json()["oficial"] is False


def test_clasificar_fallo(app):
    c = cliente(app, "abogada")
    r = subir(c, "Fallo de prueba. Se hace lugar al recurso interpuesto por la parte actora.".encode(), tipo="fallo",
              fecha="2020-05-08", tribunal="Tribunal de Prueba", caratula="Pérez c/ Gómez")
    assert r.status_code == 201
    b = c.post("/api/fuentes/buscar", json={"texto": "recurso"}).json()[0]["bloque_id"]
    assert c.post(f"/api/fuentes/bloques/{b}/rol", json={"rol": "decision"}).status_code == 200
    assert c.get(f"/api/fuentes/bloques/{b}").json()["pasaje"]["rol"] == "decision"
    assert c.post(f"/api/fuentes/bloques/{b}/rol", json={"rol": "inventado"}).status_code == 422
    assert c.post("/api/fuentes/bloques/999/rol", json={"rol": "decision"}).status_code == 404


@pytest.mark.parametrize("url, ok", [
    ("https://servicios.infoleg.gob.ar/a", True), ("https://infoleg.gob.ar", True),
    ("https://infoleg.gob.ar.ajeno.com/a", False), ("https://falsoinfoleg.gob.ar/a", False),
    ("https://infoleg.gob.ar@ajeno.com/", False), ("ftp://infoleg.gob.ar", False), (None, False), ("http://[", False),
])
def test_dominio_oficial(url, ok):
    assert (Sitios(RAIZ / "config" / "fuentes.yaml").de(url) is not None) is ok
