"""Nombres con IA, renombrar y eliminar chats y proyectos. Todo ficticio."""
from datetime import date

import pytest
from sqlalchemy import func, select

from app.cola import Cola
from app.conversaciones import Conversaciones
from app.expedientes import Expedientes
from app.ia import IASimulada
from app.modelos_privados import (BloqueExpediente, Conversacion, DocumentoExpediente, Grabacion, Nota, Trabajo, Turno,
                                  Vencimiento)
from app.nombres import CHAT_NUEVO, PROYECTO_NUEVO, Nombrador, limpiar
from app.trabajador import Trabajador
from tests.conftest import CLAVE
from tests.test_archivos import CHAT, zip_whatsapp
from tests.test_investigacion import armar, fuentes  # noqa: F401
from app.archivos import Archivos
from app.voz import Transcripciones


@pytest.fixture
def todo(armar, bases, router, presupuesto):  # noqa: F811
    trabajador, _ = armar()
    exp = Expedientes(bases.privada)
    trabajador.nombrador = Nombrador(bases.privada, exp, router, presupuesto, IASimulada())
    return trabajador, exp, Conversaciones(bases.privada, trabajador.cola), Archivos(exp, Transcripciones(bases.privada, exp))


def contar(bases, modelo, *condiciones):
    with bases.privada.lectura() as s:
        return s.scalar(select(func.count()).select_from(modelo).where(*condiciones))


def nombrar(cola, usuario, tipo, objeto_id, auto=False, clave="n1"):
    return cola.encolar(estudio_id=usuario.estudio_id, usuario_id=usuario.id, tipo="nombrar", clave=clave,
                        datos={"tipo": tipo, "id": objeto_id, "auto": auto})


@pytest.mark.parametrize("crudo, limpio", [
    ('"Plazo para reclamar."', "Plazo para reclamar"),
    ("Despido\n por   WhatsApp", "Despido por WhatsApp"),
    ("x" * 120, "x" * 80),
])
def test_limpiar(crudo, limpio):
    assert limpiar(crudo) == limpio


def test_chat_se_nombra_y_no_pisa_lo_manual(todo, abogada):
    trabajador, _, conv, _ = todo
    c = conv.crear(abogada, expediente_id=None, titulo=CHAT_NUEVO)
    conv.preguntar(abogada, c, texto="¿Cuál es el plazo para reclamar la indemnización?", clave="p-000001",
                   modo="investigar", jurisdiccion="san_juan")
    nombrar(trabajador.cola, abogada, "conversacion", c.id, auto=True)
    while trabajador.procesar_uno():
        pass
    assert conv.obtener(abogada.estudio_id, c.id).titulo == "Cuál es el plazo para reclamar"
    # Automático: si alguien ya lo renombró, no se toca.
    conv.renombrar(abogada.estudio_id, c.id, "Mi nombre")
    nombrar(trabajador.cola, abogada, "conversacion", c.id, auto=True, clave="n2")
    trabajador.procesar_uno()
    assert conv.obtener(abogada.estudio_id, c.id).titulo == "Mi nombre"
    # A pedido, sí.
    t = nombrar(trabajador.cola, abogada, "conversacion", c.id, clave="n3")
    trabajador.procesar_uno()
    assert trabajador.cola.ver(t.id, abogada.estudio_id)[0].resultado["cambiado"] is True


def test_proyecto_se_nombra_con_su_contenido(todo, abogada):
    trabajador, exp, _, archivos = todo
    e = exp.crear(abogada.estudio_id, caratula=PROYECTO_NUEVO)
    vacio = nombrar(trabajador.cola, abogada, "expediente", e.id)
    trabajador.procesar_uno()
    assert "contenido" in trabajador.cola.ver(vacio.id, abogada.estudio_id)[0].error
    archivos.importar(abogada.estudio_id, e.id, "chat.txt", CHAT.encode())
    nombrar(trabajador.cola, abogada, "expediente", e.id, auto=True, clave="n2")
    trabajador.procesar_uno()
    assert exp.obtener(abogada.estudio_id, e.id).caratula == "Caso: chat.txt 6 mensajes entre 03/03/2025 y"


def test_eliminar_chat(todo, abogada, bases, acceso):
    trabajador, _, conv, _ = todo
    c = conv.crear(abogada, expediente_id=None, titulo="Chat")
    conv.preguntar(abogada, c, texto="Una pregunta de prueba", clave="p-000001", modo="investigar", jurisdiccion="san_juan")
    trabajador.procesar_uno()
    otra = acceso.crear_usuario(usuario="otra", nombre="Otra", rol="abogada", clave=CLAVE)
    assert not conv.eliminar(otra.estudio_id, c.id)
    assert conv.eliminar(abogada.estudio_id, c.id)
    assert contar(bases, Conversacion) == contar(bases, Turno) == contar(bases, Trabajo) == 0


def test_eliminar_proyecto_borra_todo_lo_suyo(todo, abogada, bases):
    trabajador, exp, conv, archivos = todo
    e = exp.crear(abogada.estudio_id, caratula="Para borrar")
    queda = exp.crear(abogada.estudio_id, caratula="Este queda")
    archivos.importar(abogada.estudio_id, e.id, "chat.zip", zip_whatsapp())
    archivos.importar(abogada.estudio_id, queda.id, "otro.txt", CHAT.encode())
    exp.agregar_nota(abogada.estudio_id, e.id, abogada.id, "Nota")
    exp.agregar_vencimiento(abogada.estudio_id, titulo="Audiencia", fecha=date(2026, 12, 20), expediente_id=e.id)
    c = conv.crear(abogada, expediente_id=e.id, titulo="Chat del caso")
    conv.preguntar(abogada, c, texto="¿Qué pasó?", clave="p-000001", modo="investigar", jurisdiccion="san_juan")
    Cola(bases.privada).encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="investigacion", clave="otra",
                                datos={"texto": "Del otro caso", "modo": "investigar", "expediente_id": queda.id})
    assert exp.eliminar(abogada.estudio_id, e.id)
    assert exp.obtener(abogada.estudio_id, e.id) is None
    assert contar(bases, Conversacion) == contar(bases, Nota) == contar(bases, Vencimiento) == contar(bases, Grabacion) == 0
    assert contar(bases, DocumentoExpediente) == 1  # el del otro caso
    assert exp.buscar(abogada.estudio_id, e.id, "despido") == []
    assert contar(bases, BloqueExpediente) == 6
    with bases.privada.lectura() as s:
        assert [t.datos.get("expediente_id") for t in s.scalars(select(Trabajo))] == [queda.id]
