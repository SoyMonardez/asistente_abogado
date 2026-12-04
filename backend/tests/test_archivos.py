"""Archivos del expediente (WhatsApp, Word, fotos, escaneos), lectura con IA, dictado, análisis y conversación.
Todo ficticio."""
import io
import json
import zipfile

import pytest
from sqlalchemy import select

from app import investigacion
from app.archivos import Archivos, Dictados, ErrorLectura, Lecturas, texto_docx
from app.cola import Cola
from app.conversaciones import Conversaciones
from app.expedientes import Expedientes
from app.ia import IAReal, IASimulada, escribir, investigador_simulado, usar
from app.investigacion import BUSCAR_EXPEDIENTE, pendiente_ok
from app.modelos_privados import Dictado
from app.trabajador import Trabajador
from app.voz import TranscriptorSimulado, Transcripciones, VozSimulada
from tests.test_corpus import _pdf
from tests.test_investigacion import ProveedorFalso, afirmacion, armar, correr, encolar, fuentes, mensaje  # noqa: F401

CHAT = """3/3/25, 14:05 - Juan Pérez: Hola María, desde mañana no vengas más a trabajar.
3/3/25, 14:06 - María Gómez: ¿Me estás despidiendo? Trabajo hace cinco años acá.
3/3/25, 14:07 - Juan Pérez: Sí, la empresa no te necesita. Te pagamos lo que corresponde la semana que viene.
10/3/25, 09:30 - María Gómez: Pasó una semana y no me pagaron nada.
10/3/25, 09:45 - Juan Pérez: No te vamos a pagar, renunciaste vos.
11/3/25, 10:00 - María Gómez: Nunca renuncié, tengo los mensajes donde me echaste.
"""
JPG = b"\xff\xd8\xff\xe0" + b"foto de prueba" * 10


def zip_whatsapp() -> bytes:
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as z:
        z.writestr("_chat.txt", CHAT)
        z.writestr("IMG-20250303-WA0001.jpg", JPG)
        z.writestr("PTT-20250310-WA0002.opus", b"OggS" + b"\x00" * 60)
        z.writestr("VID-20250310-WA0003.bin", b"\x00\x01binario")
    return salida.getvalue()


def docx(texto: str) -> bytes:
    salida = io.BytesIO()
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    parrafos = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in texto.split("\n"))
    with zipfile.ZipFile(salida, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{w}"><w:body>{parrafos}</w:body></w:document>')
    return salida.getvalue()


@pytest.fixture
def expedientes(bases):
    return Expedientes(bases.privada)


@pytest.fixture
def archivos(bases, expedientes):
    return Archivos(expedientes, Transcripciones(bases.privada, expedientes))


@pytest.fixture
def caso(expedientes, abogada):
    return expedientes.crear(abogada.estudio_id, caratula="Gómez c/ Pérez s/ despido")


def test_chat_de_whatsapp_mensaje_por_mensaje(archivos, expedientes, abogada, caso):
    r = archivos.importar(abogada.estudio_id, caso.id, "chat.txt", CHAT.encode())
    assert [d["tipo"] for d in r["documentos"]] == ["chat"]
    m = expedientes.mensajes(abogada.estudio_id, r["documentos"][0]["id"])
    assert m["total"] == 6 and m["documento"]["formato"] == "whatsapp"
    assert m["participantes"] == [{"autor": "Juan Pérez", "mensajes": 3}, {"autor": "María Gómez", "mensajes": 3}]
    assert m["mensajes"][0]["texto"].startswith("[03/03/2025 14:05] Juan Pérez: Hola María")
    assert "6 mensajes entre 03/03/2025 y 11/03/2025" in m["documento"]["avisos"][0]
    assert expedientes.mensajes(abogada.estudio_id, m["documento"]["id"], autor="María Gómez")["total"] == 3
    assert expedientes.mensajes(abogada.estudio_id, m["documento"]["id"], buscar="renunci")["total"] == 2
    assert expedientes.buscar(abogada.estudio_id, caso.id, "no te vamos a pagar")[0]["texto"].startswith("[10/03/2025 09:45]")


def test_zip_con_fotos_audios_y_otros(archivos, expedientes, abogada, caso):
    r = archivos.importar(abogada.estudio_id, caso.id, "WhatsApp Chat.zip", zip_whatsapp())
    tipos = {d["nombre"]: d["tipo"] for d in r["documentos"]}
    assert tipos == {"WhatsApp Chat.zip": "chat", "IMG-20250303-WA0001.jpg": "imagen"}
    assert len(r["grabaciones"]) == 1  # el audio del chat se transcribe
    assert r["para_leer"] == []  # las fotos de un chat se leen a pedido: pueden ser cientos
    assert any("VID-20250310-WA0003.bin" in a for a in r["avisos"])
    docs = {d["nombre"]: d for d in expedientes.detalle(abogada.estudio_id, caso.id)["documentos"]}
    assert docs["IMG-20250303-WA0001.jpg"]["deriva_de"] == docs["WhatsApp Chat.zip"]["id"]


def test_word_foto_escaneo_y_heic(archivos, abogada, caso):
    r = archivos.importar(abogada.estudio_id, caso.id, "demanda.docx", docx("DEMANDA DE PRUEBA\nLa actora reclama la indemnización."))
    assert r["documentos"][0]["tipo"] == "texto"
    assert texto_docx(docx("Uno\nDos")) == "Uno\nDos\n"
    r = archivos.importar(abogada.estudio_id, caso.id, "foto.jpg", JPG)
    assert r["documentos"][0]["tipo"] == "imagen" and r["para_leer"] == [r["documentos"][0]["id"]]
    r = archivos.importar(abogada.estudio_id, caso.id, "escaneo.pdf", _pdf(b""))
    assert r["documentos"][0]["tipo"] == "escaneo" and r["para_leer"]
    with pytest.raises(ValueError, match="HEIC"):
        archivos.importar(abogada.estudio_id, caso.id, "foto.heic", b"\x00\x00\x00\x18ftypheic" + b"\x00" * 20)
    with pytest.raises(ValueError, match="no admitido"):
        archivos.importar(abogada.estudio_id, caso.id, "x.exe", b"MZ\x00\x00binario")


def test_lectura_simulada_y_real(bases, router, presupuesto, archivos, expedientes, abogada, caso):
    foto = archivos.importar(abogada.estudio_id, caso.id, "captura.jpg", JPG)["documentos"][0]["id"]
    lecturas = Lecturas(expedientes, router, presupuesto, IASimulada())
    r = lecturas.ejecutar("t1", abogada, {"documento_id": foto}, lambda *_: None)
    docs = {d["id"]: d for d in expedientes.detalle(abogada.estudio_id, caso.id)["documentos"]}
    assert docs[r["documento_id"]]["deriva_de"] == foto and docs[r["documento_id"]]["origen"] == "lectura_ia"
    with pytest.raises(ErrorLectura, match="ya tiene texto"):
        lecturas.ejecutar("t2", abogada, {"documento_id": r["documento_id"]}, lambda *_: None)

    # Por el camino real, una captura de chat queda mensaje por mensaje.
    otra = archivos.importar(abogada.estudio_id, caso.id, "otra.png", b"\x89PNG\r\n\x1a\n" + b"x" * 50)["documentos"][0]["id"]
    leido = "[03/03/2025 14:05] Juan Pérez: No vengas más.\n[03/03/2025 14:06] María Gómez: ¿Me echás?\n"
    falso = ProveedorFalso([mensaje([{"type": "text", "text": leido}])])
    r = Lecturas(expedientes, router, presupuesto, IAReal(router, "clave", cliente=falso)).ejecutar(
        "t3", abogada, {"documento_id": otra}, lambda *_: None)
    contenido = falso.pedidos[0]["messages"][0]["content"]
    assert contenido[0]["type"] == "image" and contenido[0]["source"]["media_type"] == "image/png"
    assert falso.pedidos[0]["model"] == "claude-haiku-5-5"
    m = expedientes.mensajes(abogada.estudio_id, r["documento_id"])
    assert [x["autor"] for x in m["mensajes"]] == ["Juan Pérez", "María Gómez"]


def test_dictado_se_transcribe_y_se_borra(bases, abogada):
    dictados = Dictados(bases.privada, TranscriptorSimulado())
    with pytest.raises(ValueError):
        dictados.guardar(abogada.estudio_id, b"no es audio")
    d = dictados.guardar(abogada.estudio_id, VozSimulada().sintetizar("x" * 20)[0])
    r = dictados.ejecutar("t", abogada, {"dictado_id": d.id}, lambda *_: None)
    assert r["simulado"] and "simulada" in r["texto"] and not r["texto"].startswith("[")
    with bases.privada.lectura() as s:
        assert s.scalar(select(Dictado)) is None


@pytest.mark.parametrize("texto, ok", [
    ("¿Hay testigos de la conversación?", True),
    ("¿La clienta conserva el teléfono donde recibió los mensajes?", True),
    ("Según la Ley 20.744 corresponde indemnización.", False),
    ("¿Fue notificada el 3/3/2025?", False),
    ("¿Trabajó cinco años?", False),
    ("Con esto gana seguro, quedate tranquila.", False),
])
def test_preguntas_pendientes_sin_datos(texto, ok):
    assert pendiente_ok(texto) is ok


def test_leer_un_mensaje_trae_los_de_alrededor(armar, fuentes, archivos, abogada, caso):  # noqa: F811
    archivos.importar(abogada.estudio_id, caso.id, "chat.txt", CHAT.encode())
    exp = Expedientes(armar()[0].bases.privada)
    pagar = -exp.buscar(abogada.estudio_id, caso.id, "no te vamos a pagar")[0]["bloque_id"]
    vecino = pagar + 1  # el mensaje anterior (ids negativos)
    cita = exp.bloque(abogada.estudio_id, -vecino)["bloque"].texto

    def leer_y_concluir(m):
        return usar(("leer", {"bloque_id": pagar}))

    def concluir(m):
        return usar(("concluir", {"afirmaciones": [afirmacion("a1", cita, vecino, cita, "conclusion", "hecho")],
                                  "pendientes": []}))

    def simulado(m):
        return investigador_simulado(m, [BUSCAR_EXPEDIENTE])

    trabajador, _ = armar({"investigar": [simulado, leer_y_concluir, concluir]})
    t, _ = correr(trabajador, abogada, texto="¿Le pagaron a la trabajadora?", expediente_id=caso.id)
    a = t.resultado["afirmaciones"][0]
    assert a["fallas"] == [] and a["estado"] == "aprobada"  # se leyó como contexto del mensaje pedido


def test_analisis_por_secciones(armar, fuentes, archivos, abogada, caso, monkeypatch):  # noqa: F811
    archivos.importar(abogada.estudio_id, caso.id, "chat.txt", CHAT.encode())
    monkeypatch.setattr(investigacion, "MAPA_DIRECTO", 100)  # fuerza el marcado por partes
    monkeypatch.setattr(investigacion, "PARTE_MAPA", 250)
    trabajador, ia = armar()
    t = trabajador.cola.encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="investigacion",
                                clave="analisis", datos={"texto": "Analizá el caso y cómo se puede reclamar.",
                                                         "modo": "analizar", "expediente_id": caso.id})
    assert trabajador.procesar_uno()
    t, eventos = trabajador.cola.ver(t.id, abogada.estudio_id)
    assert t.estado == "completado", t.error
    assert "marcar" in ia.llamadas and "resumiendo" in [e.tipo for e in eventos]
    secciones = [b["texto"] for b in t.resultado["respuesta"] if b["clase"] == "seccion"]
    assert secciones[0] == "Cronología" and secciones[-1] == "Preguntas para completar el caso"
    cronologia = [b["texto"] for b in t.resultado["respuesta"] if b.get("claim_id", "").startswith("a")
                  and "[" in b["texto"]]
    assert cronologia == sorted(cronologia, key=lambda x: (x[7:11], x[4:6], x[1:3], x[12:17]))  # por fecha
    assert t.resultado["pendientes"] == ["¿Hay otras personas que hayan presenciado lo que se cuenta?"]


def test_analisis_sin_expediente_falla(armar, abogada):
    trabajador, ia = armar()
    t = trabajador.cola.encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="investigacion",
                                clave="analisis", datos={"texto": "Analizá el caso.", "modo": "analizar"})
    trabajador.procesar_uno()
    assert trabajador.cola.ver(t.id, abogada.estudio_id)[0].error == "El análisis necesita un expediente"


def test_conversacion_con_historial(armar, fuentes, archivos, abogada, caso):  # noqa: F811
    archivos.importar(abogada.estudio_id, caso.id, "chat.txt", CHAT.encode())
    trabajador, _ = armar()
    conv = Conversaciones(trabajador.bases.privada, trabajador.cola)
    c = conv.crear(abogada, expediente_id=caso.id, titulo="Despido de María")
    t1 = conv.preguntar(abogada, c, texto="¿Qué le dijo Juan el 3 de marzo?", clave="p1-aaaaaa", modo="investigar",
                        jurisdiccion="san_juan")
    assert t1.datos["historial"] == []
    assert conv.preguntar(abogada, c, texto="otra vez", clave="p1-aaaaaa", modo="investigar",
                          jurisdiccion="san_juan").id == t1.id  # misma clave, mismo turno
    trabajador.procesar_uno()
    t2 = conv.preguntar(abogada, c, texto="¿Y después le pagaron?", clave="p2-bbbbbb", modo="investigar",
                        jurisdiccion="san_juan")
    historial = t2.datos["historial"]
    assert historial[0]["pregunta"] == "¿Qué le dijo Juan el 3 de marzo?" and historial[0]["respuesta"]
    assert [t.id for t in conv.turnos(c.id)] == [t1.id, t2.id]
    trabajador.procesar_uno()
    mensaje_inicial = None

    def mirar(m):
        nonlocal mensaje_inicial
        mensaje_inicial = m[0]["content"]
        return investigador_simulado(m, [BUSCAR_EXPEDIENTE])

    trabajador.investigador.ia = IASimulada({"investigar": [mirar]})
    t3 = conv.preguntar(abogada, c, texto="¿Y qué puedo reclamar?", clave="p3-cccccc", modo="investigar",
                        jurisdiccion="san_juan")
    trabajador.procesar_uno()
    assert "<historial>" in mensaje_inicial and "¿Qué le dijo Juan el 3 de marzo?" in mensaje_inicial
    assert trabajador.cola.ver(t3.id, abogada.estudio_id)[0].estado == "completado"


def test_chat_charla_sin_investigar_y_lo_juridico_se_investiga(armar, fuentes, abogada):  # noqa: F811
    trabajador, ia = armar()
    conv = Conversaciones(trabajador.bases.privada, trabajador.cola)
    c = conv.crear(abogada, expediente_id=None, titulo="Chat nuevo")
    t1 = conv.preguntar(abogada, c, texto="hola", clave="c1-aaaaaa", modo="investigar", jurisdiccion="san_juan")
    trabajador.procesar_uno()
    r = trabajador.cola.ver(t1.id, abogada.estudio_id)[0].resultado
    assert r["modo"] == "charla" and r["respuesta"][0]["clase"] == "charla" and r["afirmaciones"] == []
    assert ia.llamadas == []  # los saludos se resuelven localmente

    # Si la "charla" trae un dato jurídico (acá, un plazo) no se muestra: se investiga con todos los controles.
    ia2 = IASimulada({"conversar": [escribir(json.dumps({"accion": "responder",
                                                          "respuesta": "Tenés 2 años desde la notificación."}))]})
    trabajador.investigador.ia = ia2
    t2 = conv.preguntar(abogada, c, texto="¿y cuánto tengo para reclamar?", clave="c2-bbbbbb", modo="investigar",
                        jurisdiccion="san_juan")
    assert t2.datos["historial"] == [{"pregunta": "hola", "charla": True, "respuesta": "¡Hola! ¿Cómo estás?"}]
    trabajador.procesar_uno()
    r2 = trabajador.cola.ver(t2.id, abogada.estudio_id)[0].resultado
    assert r2["modo"] == "investigar" and "investigar" in ia2.llamadas and "verificar" in ia2.llamadas
    assert all(b["clase"] != "charla" for b in r2["respuesta"])


def test_trabajador_atiende_lecturas_y_dictados(bases, router, presupuesto, archivos, expedientes, abogada, caso):
    cola = Cola(bases.privada)
    foto = archivos.importar(abogada.estudio_id, caso.id, "captura.jpg", JPG)["documentos"][0]["id"]
    dictados = Dictados(bases.privada, TranscriptorSimulado())
    d = dictados.guardar(abogada.estudio_id, VozSimulada().sintetizar("x" * 20)[0])
    t1 = cola.encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="lectura", clave="l1",
                      datos={"documento_id": foto})
    t2 = cola.encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="dictado", clave="d1",
                      datos={"dictado_id": d.id})
    trabajador = Trabajador(bases, cola, None, "w1", lecturas=Lecturas(expedientes, router, presupuesto, IASimulada()),
                            dictados=dictados)
    assert trabajador.procesar_uno() and trabajador.procesar_uno()
    assert cola.ver(t1.id, abogada.estudio_id)[0].resultado["documento_id"]
    assert "simulada" in cola.ver(t2.id, abogada.estudio_id)[0].resultado["texto"]

@pytest.mark.parametrize(("mensaje", "esperado"), [
    ("Hola, ¿me escuchás?", "te escucho"),
    ("¡Hola! ¿Cómo estás?", "bien"),
    ("Eh, hola, ¿me escuchas bien?", "te escucho"),
    ("Gracias, hasta luego.", "hasta luego"),
    ("Tengo una consulta", "contame"),
])
def test_charla_inmediata(armar, mensaje, esperado):
    trabajador, ia = armar()
    respuesta = trabajador.investigador._charlar(mensaje, "Expediente", [], None)
    assert esperado in respuesta.lower()
    assert not ia.llamadas


def test_chat_pide_aclaracion_y_no_investiga_por_error_de_formato(armar):
    trabajador, _ = armar()
    charlar = trabajador.investigador._charlar
    assert "?" in charlar("Quería consultarte algo", None, [], lambda *a, **kw: escribir("incompleto"))
    assert "?" in charlar("Ayudame a ordenar mis tareas", "Proyecto", [{"charla": True}], lambda *a, **kw: escribir(
        json.dumps({"accion": "responder", "respuesta": "Hagamos 3 listas."})
    ))
    assert charlar("Ayudame a organizar la mañana", None, [], lambda *a, **kw: escribir(
        json.dumps({"accion": "responder", "respuesta": "¿Qué tareas tenés pendientes?"})
    )) == "¿Qué tareas tenés pendientes?"


def test_saludo_con_consulta_juridica_no_oculta_la_pregunta(armar, fuentes, abogada):
    trabajador, ia = armar()
    conv = Conversaciones(trabajador.bases.privada, trabajador.cola)
    c = conv.crear(abogada, expediente_id=None, titulo="Chat nuevo")
    texto = ("Hola, ¿cómo estás? Necesito que investigues si es legal que un menor de edad "
             "pueda trabajar en blanco en una empresa con autorización de sus padres o tutor.")
    t = conv.preguntar(abogada, c, texto=texto, clave="mixto-001", modo="investigar", jurisdiccion="san_juan")
    trabajador.procesar_uno()
    assert trabajador.cola.ver(t.id, abogada.estudio_id)[0].resultado["modo"] == "investigar"
    assert "investigar" in ia.llamadas and "conversar" not in ia.llamadas


def test_modo_automatico_elige_la_profundidad(armar, fuentes, abogada):  # noqa: F811
    """En automático, la charla decide: una consulta amplia va a la investigación profunda; una concreta, a la normal."""
    trabajador, _ = armar()
    conv = Conversaciones(trabajador.bases.privada, trabajador.cola)
    c = conv.crear(abogada, expediente_id=None, titulo="Chat nuevo")
    a_fondo = escribir(json.dumps({"accion": "investigar_a_fondo", "respuesta": ""}))
    normal = escribir(json.dumps({"accion": "investigar", "respuesta": ""}))
    ia = IASimulada({"conversar": [a_fondo, normal]})
    trabajador.investigador.ia = ia
    t1 = conv.preguntar(abogada, c, texto="Compará el régimen de despido de la LCT con el del estatuto de la construcción",
                        clave="auto-0001", modo="automatico", jurisdiccion="san_juan")
    trabajador.procesar_uno()
    assert trabajador.cola.ver(t1.id, abogada.estudio_id)[0].resultado["modo"] == "investigar_profundo"
    assert "investigar_profundo" in ia.llamadas
    t2 = conv.preguntar(abogada, c, texto="¿Cuál es el plazo de prescripción laboral?", clave="auto-0002",
                        modo="automatico", jurisdiccion="san_juan")
    trabajador.procesar_uno()
    assert trabajador.cola.ver(t2.id, abogada.estudio_id)[0].resultado["modo"] == "investigar"
