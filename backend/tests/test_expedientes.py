"""Expedientes ficticios: aislamiento entre estudios, inmutabilidad, agenda e investigación con hechos."""
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.expedientes import Expedientes
from app.ia import investigador_simulado, usar
from app.investigacion import BUSCAR_EXPEDIENTE
from tests.conftest import CLAVE
from tests.test_investigacion import CITA_ART1, afirmacion, armar, correr, fuentes  # noqa: F401

CARTA = ("Carta documento de prueba. La trabajadora fue notificada del despido el 3 de marzo de 2025.\n\n"
         "El empleador invocó como causa la reestructuración del área de ventas.\n").encode()
CONSULTA = "¿Hasta cuándo puede reclamar la indemnización por el despido notificado?"


@pytest.fixture
def expedientes(bases):
    return Expedientes(bases.privada)


@pytest.fixture
def otra(acceso):
    """Usuaria de otro estudio."""
    return acceso.crear_usuario(usuario="otra", nombre="Otra", rol="abogada", clave=CLAVE)


@pytest.fixture
def caso(expedientes, abogada):
    e = expedientes.crear(abogada.estudio_id, caratula="Gómez c/ Empresa Ficticia s/ despido", numero="123/2025")
    doc, _ = expedientes.agregar_documento(abogada.estudio_id, e.id, "Carta documento", CARTA)
    return e, doc


def test_documento_buscable_inmutable_y_sin_duplicar(expedientes, abogada, caso, bases):
    e, doc = caso
    assert expedientes.agregar_documento(abogada.estudio_id, e.id, "Otra vez", CARTA) == (doc, False)
    hallados = expedientes.buscar(abogada.estudio_id, e.id, "notificada del despido")
    assert hallados and "3 de marzo de 2025" in hallados[0]["texto"]
    detalle = expedientes.detalle(abogada.estudio_id, e.id)
    assert [d["nombre"] for d in detalle["documentos"]] == ["Carta documento"] and detalle["documentos"][0]["bloques"]
    with pytest.raises(DBAPIError):
        with bases.privada.escritura() as s:
            s.execute(text("update bloques_expediente set texto = 'otro'"))


def test_otro_estudio_no_ve_nada(expedientes, otra, caso):
    e, doc = caso
    bloque = expedientes.buscar(caso[0].estudio_id, e.id, "despido")[0]["bloque_id"]
    assert expedientes.detalle(otra.estudio_id, e.id) is None
    assert expedientes.archivo(otra.estudio_id, doc) is None
    assert expedientes.buscar(otra.estudio_id, e.id, "despido") == []
    assert expedientes.bloque(otra.estudio_id, bloque) is None
    assert expedientes.agregar_documento(otra.estudio_id, e.id, "x", b"intruso") is None
    assert expedientes.agregar_nota(otra.estudio_id, e.id, otra.id, "x") is None
    assert expedientes.agregar_vencimiento(otra.estudio_id, titulo="x", fecha=date(2026, 1, 1),
                                           expediente_id=e.id) is None
    assert not expedientes.cambiar_estado(otra.estudio_id, e.id, "archivado")


def test_agenda(expedientes, abogada, caso):
    e, _ = caso
    a = expedientes.agregar_vencimiento(abogada.estudio_id, titulo="Contestar demanda", fecha=date(2026, 12, 10),
                                        expediente_id=e.id)
    expedientes.agregar_vencimiento(abogada.estudio_id, titulo="Audiencia", fecha=date(2026, 12, 5), tipo="audiencia")
    assert [v.titulo for v, _ in expedientes.agenda(abogada.estudio_id)] == ["Audiencia", "Contestar demanda"]
    assert expedientes.agenda(abogada.estudio_id, desde=date(2026, 12, 6))[0][1] == e.caratula
    assert expedientes.marcar(abogada.estudio_id, a.id, True)
    assert [v.titulo for v, _ in expedientes.agenda(abogada.estudio_id)] == ["Audiencia"]
    assert len(expedientes.agenda(abogada.estudio_id, incluir_hechos=True)) == 2
    with pytest.raises(ValueError):
        expedientes.agregar_vencimiento(abogada.estudio_id, titulo="x", fecha=date(2026, 1, 1), tipo="otro")


def test_investigacion_cita_hechos_del_expediente(armar, fuentes, abogada, caso):
    e, _ = caso
    trabajador, _ = armar()
    t, eventos = correr(trabajador, abogada, texto=CONSULTA, expediente_id=e.id)
    assert t.estado == "completado", t.error
    hechos = [a for a in t.resultado["afirmaciones"] if a["etiqueta"] == "hecho"]
    assert hechos and all(a["estado"] == "aprobada" for a in hechos)
    assert all(c["bloque_id"] < 0 for a in hechos for c in a["citas"])
    assert {"motivo": "expediente", "encontrados": 1} in [ev.datos for ev in eventos if ev.tipo == "buscando"]


def test_trampas_con_el_expediente(armar, fuentes, abogada, expedientes, caso):
    e, _ = caso
    ajeno = expedientes.crear(abogada.estudio_id, caratula="Otro expediente del mismo estudio")
    otro_hecho = "Un hecho que consta en otro expediente distinto del estudio."
    expedientes.agregar_documento(abogada.estudio_id, ajeno.id, "Ajeno", otro_hecho.encode())
    ajeno_id = -expedientes.buscar(abogada.estudio_id, ajeno.id, "hecho distinto")[0]["bloque_id"]
    propio = -expedientes.buscar(abogada.estudio_id, e.id, "notificada")[0]["bloque_id"]
    cita = "La trabajadora fue notificada del despido el 3 de marzo de 2025."

    def trampa(m):
        return usar(("concluir", {"afirmaciones": [
            afirmacion("a1", cita, propio, cita, "conclusion", "hecho"),
            afirmacion("a2", "El plazo para reclamar es de dos (2) años.", propio, cita, "sustento", "norma"),
            afirmacion("a3", "La trabajadora fue notificada.", fuentes["art1"], CITA_ART1, "sustento", "hecho"),
            afirmacion("a4", otro_hecho, ajeno_id, otro_hecho, "sustento", "hecho"),
        ]}))

    def simulado(m):
        return investigador_simulado(m, [BUSCAR_EXPEDIENTE])

    trabajador, _ = armar({"investigar": [simulado, simulado, trampa], "corregir": [trampa]})  # insiste al corregir
    t, _ = correr(trabajador, abogada, texto=CONSULTA, expediente_id=e.id)
    fallas = {a["id"]: {f["codigo"] for f in a["fallas"]} for a in t.resultado["afirmaciones"]}
    assert fallas["a1"] == set()
    assert "documento_privado" in fallas["a2"]  # el expediente no sustenta derecho
    assert "fuente_inadecuada" in fallas["a3"]  # un hecho no sale de una norma
    assert fallas["a4"] == {"fuente_inexistente"}  # otro expediente: para esta investigación no existe


def test_expediente_ajeno_no_se_investiga(armar, abogada, otra, expedientes):
    e = expedientes.crear(otra.estudio_id, caratula="Expediente de otro estudio")
    trabajador, ia = armar()
    t, _ = correr(trabajador, abogada, texto=CONSULTA, expediente_id=e.id)
    assert t.estado == "fallido" and "expediente" in t.error and ia.llamadas == []
