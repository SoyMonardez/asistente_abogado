from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text, update

from app.auth import AccesoDenegado
from app.cola import Cola
from app.config import Config
from app.modelos_privados import Auditoria, Bolsa, Movimiento, Trabajo, Usuario, ahora
from app.presupuesto import SinSaldo
from app.router_modelos import FuncionDeshabilitada, Uso
from tests.conftest import CLAVE


def test_bases_cifradas_y_separadas(bases, tmp_path):
    for nombre in ("publica", "privada"):
        assert (tmp_path / f"{nombre}.db").read_bytes()[:15] != b"SQLite format 3"
    with bases.publica.lectura() as s:
        tablas = set(s.scalars(text("select name from sqlite_master where type='table'")))
    assert "fuentes" in tablas and "usuarios" not in tablas


def test_entorno_real_apagado():
    with pytest.raises(ValidationError, match="deshabilitado"):
        Config(_env_file=None, entorno="real", clave_db="ab" * 32)


# --- acceso ---
def test_acceso_con_usuario_y_clave(acceso, abogada):
    token = acceso.entrar(" ABOGADA ", CLAVE)
    assert acceso.usuario_de(token).id == abogada.id
    with pytest.raises(AccesoDenegado):
        acceso.entrar("nadie", CLAVE)
    with pytest.raises(ValueError, match="ya existe"):
        acceso.crear_usuario(usuario="abogada", nombre="Otra", rol="abogada", clave=CLAVE)
    with pytest.raises(ValueError, match="sin espacios"):
        acceso.crear_usuario(usuario="con espacio", nombre="Otra", rol="abogada", clave=CLAVE)
    acceso.salir(token)
    assert acceso.usuario_de(token) is None


def test_bloqueo_por_intentos(acceso, abogada, bases):
    for _ in range(5):
        with pytest.raises(AccesoDenegado):
            acceso.entrar(abogada.usuario, "incorrecta")
    with pytest.raises(AccesoDenegado):
        acceso.entrar(abogada.usuario, CLAVE)
    with bases.privada.lectura() as s:
        assert s.get(Usuario, abogada.id).bloqueado_hasta > ahora()
        assert len(s.scalars(select(Auditoria).where(Auditoria.accion == "acceso_fallido")).all()) == 5


# --- cola ---
def _encolar(cola, u, clave="k1"):
    return cola.encolar(estudio_id=u.estudio_id, usuario_id=u.id, tipo="investigar", clave=clave, datos={})


def test_cola_idempotente_y_cancelable(bases, abogada):
    cola = Cola(bases.privada)
    t = _encolar(cola, abogada)
    assert _encolar(cola, abogada).id == t.id
    assert cola.tomar("w1", ["investigar"]).id == t.id
    assert cola.tomar("w2", ["investigar"]) is None
    assert cola.avanzar(t.id, "w1", "leyendo", {"fuente": "x"})
    assert not cola.cancelar(t.id, "otro-estudio")
    assert cola.ver(t.id, "otro-estudio") is None
    assert cola.cancelar(t.id, abogada.estudio_id)
    assert not cola.avanzar(t.id, "w1", "leyendo")  # el worker se entera y frena
    assert not cola.terminar(t.id, "w1", resultado={})
    assert [e.tipo for e in cola.ver(t.id, abogada.estudio_id)[1]] == ["encolado", "leyendo", "cancelado"]


def test_cola_recupera_worker_caido(bases, abogada):
    cola = Cola(bases.privada)
    t = _encolar(cola, abogada)

    def vencer():
        with bases.privada.escritura() as s:
            s.execute(update(Trabajo).values(arriendo_hasta=ahora() - timedelta(seconds=1)))

    cola.tomar("w1", ["investigar"]); vencer()
    assert cola.tomar("w2", ["investigar"]).intentos == 2
    assert not cola.terminar(t.id, "w1", resultado={})  # el worker viejo ya no manda
    vencer()
    assert cola.tomar("w3", ["investigar"]) is None
    assert cola.ver(t.id, abogada.estudio_id)[0].estado == "fallido"


# --- router ---
def test_costos(router):
    assert router.costo("claude-opus-5-5", Uso(entrada=1_000_000)) == 4_000_000
    assert router.costo("claude-haiku-5-5", Uso(entrada=100_000)) == 10_000
    assert router.costo("claude-haiku-5-5", Uso(entrada=100_001)) == 50_001  # cambia de tramo
    assert router.costo("claude-opus-5-5", Uso(busquedas_web=2)) == 20_000
    # 20.000 tokens a precio de escritura de caché (5 USD/M) y 16.000 de salida (20 USD/M).
    assert router.peor_caso("investigar", 20_000) == 420_000


def test_sonnet_apagado(router):
    with pytest.raises(FuncionDeshabilitada):
        router.parametros("investigar_intermedio")


# --- gasto ---
def test_prueba_interna_no_gasta_lo_de_la_abogada(presupuesto, abogada, admin):
    presupuesto.reservar(admin, "investigar", 1_000_000)
    saldo = {b["bolsa"]: b["comprometido"] for b in presupuesto.resumen(abogada.estudio_id)}
    assert saldo == {"interna": 1_000_000, "abogada": 0, "voz": 0}


def test_resumen_con_lo_de_hoy_y_el_costo_por_investigacion(presupuesto, abogada):
    for inv, funcion, monto in (("i1", "conversar", 1_000), ("i1", "investigar", 300_000), ("i1", "verificar", 100_000),
                                ("i2", "investigar_profundo", 200_000), ("c3", "conversar", 2_000)):
        m = presupuesto.reservar(abogada, funcion, monto, investigacion_id=inv, modo="investigar")
        presupuesto.liquidar_monto(m, monto, {})
    b = next(x for x in presupuesto.resumen(abogada.estudio_id) if x["bolsa"] == "abogada")
    assert b["hoy"] == b["comprometido"] == 603_000
    assert b["investigaciones"] == {"cantidad": 2, "costo": 601_000}  # la charla sola (c3) no cuenta


def test_tope_por_investigacion_sin_tope_diario(presupuesto, abogada):
    m = presupuesto.reservar(abogada, "investigar", 1_400_000, investigacion_id="i1", modo="investigar")
    with pytest.raises(SinSaldo, match="investigación"):
        presupuesto.reservar(abogada, "verificar", 200_000, investigacion_id="i1", modo="investigar")
    presupuesto.liquidar(m, "claude-opus-5-5", Uso(entrada=10_000))  # 0,04 reales: se libera el resto
    presupuesto.reservar(abogada, "verificar", 200_000, investigacion_id="i1", modo="investigar")
    # Sin tope diario: el día sigue aunque se gaste mucho.
    for _ in range(4):
        presupuesto.reservar(abogada, "investigar", 2_900_000)


def test_tope_diario_si_se_configura(presupuesto, abogada):
    presupuesto.reglas.tope_diario_usd["abogada"] = 3.0
    presupuesto.reservar(abogada, "investigar", 2_900_000)
    with pytest.raises(SinSaldo, match="hoy"):
        presupuesto.reservar(abogada, "investigar", 200_000)


def test_reservas_simultaneas_no_superan_el_tope(presupuesto, abogada):
    def intentar(_):
        try:
            return presupuesto.reservar(abogada, "investigar", 500_000, investigacion_id="i9", modo="investigar")
        except SinSaldo:
            return None

    with ThreadPoolExecutor(8) as ex:
        logradas = [r for r in ex.map(intentar, range(12)) if r]
    assert len(logradas) == 3  # tope de US$ 1,50 por investigación


def test_alertas_una_sola_vez(presupuesto, abogada, bases):
    with bases.privada.escritura() as s:
        s.execute(update(Bolsa).values(tope_diario=None))

    def gastar(monto):
        m = presupuesto.reservar(abogada, "investigar", monto)
        presupuesto.liquidar_monto(m, monto, {})
        return next(b["alertas"] for b in presupuesto.resumen(abogada.estudio_id) if b["bolsa"] == "abogada")

    assert gastar(5_000_000) == []
    assert gastar(500_000) == [50]
    assert gastar(3_300_000) == [50, 80]
    assert gastar(2_200_000) == [50, 80, 100]
    assert gastar(1_000_000) == [50, 80, 100]  # pasado el total avisa, pero no frena


def test_corte_sin_respuesta_cuenta_como_gasto(presupuesto, abogada, bases):
    m = presupuesto.reservar(abogada, "investigar", 500_000)
    with bases.privada.escritura() as s:
        s.execute(update(Movimiento).values(en=ahora() - timedelta(hours=1)))
    assert presupuesto.recuperar_colgados() == 1
    with bases.privada.lectura() as s:
        assert s.get(Movimiento, m).real == 500_000
