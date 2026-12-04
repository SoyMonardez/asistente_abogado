"""Voz: lectura de respuestas aprobadas y transcripción local de grabaciones."""
import json
import sys

import httpx
import pytest
from sqlalchemy import select

from app.cola import Cola
from app.expedientes import Expedientes
from app.modelos_privados import Movimiento
from app.trabajador import Trabajador
from app.voz import (ErrorTranscripcion, ErrorVoz, Lectura, TranscriptorSimulado, TranscriptorWhisper,
                     Transcripciones, VozElevenLabs, VozSimulada, formato_audio, guion)

RESULTADO = {
    "respuesta": [{"clase": "transicion", "texto": "Esto es lo que encontré:"},
                  {"clase": "conclusion", "claim_id": "a1", "texto": "ARTÍCULO 1.- El plazo es de dos (2) años."},
                  {"clase": "incertidumbre", "claim_id": "inc-1", "texto": "Ley de Prueba: no se pudo contrastar."}],
    "afirmaciones": [{"id": "a1", "texto_hablado": "El plazo es de dos años."}],
}


@pytest.fixture
def conf(router):
    return router.catalogo.voz


def wav() -> bytes:
    return VozSimulada().sintetizar("x" * 30)[0]


def test_formato_por_contenido():
    assert formato_audio(wav()) == "wav"
    assert formato_audio(b"ID3\x04rest") == "mp3" and formato_audio(b"OggS....") == "ogg"
    assert formato_audio(b"\x00\x00\x00\x20ftypM4A ") == "m4a"
    assert formato_audio(b"%PDF-1.4 no es audio") is None


def test_guion_usa_la_version_hablada_y_no_omite_nada():
    assert guion(RESULTADO) == ("Esto es lo que encontré:\nEl plazo es de dos años.\n"
                                "Ley de Prueba: no se pudo contrastar.")


def _movimientos(bases):
    with bases.privada.lectura() as s:
        return s.scalars(select(Movimiento)).all()


def test_lectura_simulada_no_gasta_y_se_guarda(bases, presupuesto, abogada, conf):
    trabajo = Cola(bases.privada).encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="investigacion",
                                          clave="k1", datos={})
    lectura = Lectura(bases.privada, presupuesto, conf, VozSimulada())
    audio, tipo = lectura.leer(abogada, trabajo.id, RESULTADO)
    assert tipo == "audio/wav" and audio.startswith(b"RIFF")
    assert lectura.leer(abogada, trabajo.id, RESULTADO) == (audio, tipo)  # la segunda vez no se sintetiza
    assert [(m.funcion, m.estado) for m in _movimientos(bases)] == [("voz_lectura", "liberado")]
    largo = {**RESULTADO, "respuesta": [{"clase": "conclusion", "texto": "x" * (conf.max_caracteres + 1)}]}
    with pytest.raises(ValueError, match="muy larga"):
        lectura.leer(abogada, trabajo.id, largo)


def test_elevenlabs(bases, presupuesto, abogada, conf):
    pedidos = []

    def servidor(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(200, content=b"ID3audio", headers={"content-type": "audio/mpeg"})

    voz = VozElevenLabs("clave", "voz123", conf.modelo_tts, httpx.Client(transport=httpx.MockTransport(servidor)))
    trabajo = Cola(bases.privada).encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="investigacion",
                                          clave="k1", datos={})
    assert Lectura(bases.privada, presupuesto, conf, voz).leer(abogada, trabajo.id, RESULTADO) == (b"ID3audio",
                                                                                                 "audio/mpeg")
    p = pedidos[0]
    assert p.url.path == "/v1/text-to-speech/voz123" and p.headers["xi-api-key"] == "clave"
    assert json.loads(p.content) == {"text": guion(RESULTADO), "model_id": conf.modelo_tts}
    m = _movimientos(bases)[0]
    assert m.estado == "liquidado" and m.real > 0
    saldo = {b["bolsa"]: b["comprometido"] for b in presupuesto.resumen(abogada.estudio_id)}
    assert saldo["voz"] == m.real and saldo["abogada"] == 0  # la voz tiene su propia bolsa


def test_lectura_en_vivo_sale_en_trozos_con_el_modelo_rapido(bases, presupuesto, abogada, conf):
    pedidos = []

    def servidor(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(200, stream=httpx.ByteStream(b"ID3uno-dos-tres"), headers={"content-type": "audio/mpeg"})

    voz = VozElevenLabs("clave", "voz123", conf.modelo_tts, httpx.Client(transport=httpx.MockTransport(servidor)))
    trabajo = Cola(bases.privada).encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="investigacion",
                                          clave="k1", datos={})
    lectura = Lectura(bases.privada, presupuesto, conf, voz)
    trozos, tipo = lectura.flujo(abogada, trabajo.id, RESULTADO, vivo=True)
    assert pedidos and _movimientos(bases)[0].estado == "reservado"  # el pedido sale antes de responder
    assert tipo == "audio/mpeg" and b"".join(trozos) == b"ID3uno-dos-tres"
    p = pedidos[0]
    assert p.url.path == "/v1/text-to-speech/voz123/stream"
    assert json.loads(p.content) == {"text": guion(RESULTADO), "model_id": conf.modelo_tts_vivo}
    assert [m.estado for m in _movimientos(bases)] == ["liquidado"]
    # La segunda vez sale de lo guardado: ni otro pedido ni otro cobro.
    trozos, _ = lectura.flujo(abogada, trabajo.id, RESULTADO, vivo=True)
    assert b"".join(trozos) == b"ID3uno-dos-tres" and len(pedidos) == 1 and len(_movimientos(bases)) == 1


def test_lectura_en_vivo_con_error_no_empieza_a_responder(bases, presupuesto, abogada, conf):
    voz = VozElevenLabs("clave", "voz", conf.modelo_tts,
                        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429))))
    trabajo = Cola(bases.privada).encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="investigacion",
                                          clave="k1", datos={})
    with pytest.raises(ErrorVoz, match="saturado"):
        Lectura(bases.privada, presupuesto, conf, voz).flujo(abogada, trabajo.id, RESULTADO, vivo=True)
    assert [m.estado for m in _movimientos(bases)] == ["liberado"]


@pytest.mark.parametrize("estado, sin_cobro", [(401, True), (429, True), (500, False)])
def test_errores_de_elevenlabs(estado, sin_cobro, conf):
    voz = VozElevenLabs("clave", "voz", conf.modelo_tts,
                        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(estado))))
    with pytest.raises(ErrorVoz) as e:
        voz.sintetizar("Hola")
    assert e.value.sin_cobro is sin_cobro


def test_transcripcion_simulada_queda_como_documento(bases, abogada):
    expedientes = Expedientes(bases.privada)
    e = expedientes.crear(abogada.estudio_id, caratula="Gómez c/ Empresa Ficticia")
    transcripciones = Transcripciones(bases.privada, expedientes, TranscriptorSimulado())
    with pytest.raises(ValueError, match="Formato"):
        transcripciones.guardar(abogada.estudio_id, e.id, "nota.pdf", b"%PDF-1.4")
    g = transcripciones.guardar(abogada.estudio_id, e.id, "Entrevista", wav())
    cola = Cola(bases.privada)
    t = cola.encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id, tipo="transcripcion",
                     clave=f"transcripcion-{g.id}", datos={"grabacion_id": g.id})
    assert Trabajador(bases, cola, None, "w1", transcripciones).procesar_uno()
    t, eventos = cola.ver(t.id, abogada.estudio_id)
    assert t.estado == "completado", t.error
    assert "transcribiendo" in [ev.tipo for ev in eventos]
    docs = expedientes.detalle(abogada.estudio_id, e.id)["documentos"]
    assert [(d["nombre"], d["origen"]) for d in docs] == [("Transcripción: Entrevista", "transcripcion")]
    assert transcripciones.de(abogada.estudio_id, g.id).documento_id == docs[0]["id"]
    assert expedientes.buscar(abogada.estudio_id, e.id, "transcripción simulada")


def test_whisper_sin_instalar(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # como si no estuviera instalado
    with pytest.raises(ErrorTranscripcion, match="faster-whisper"):
        TranscriptorWhisper("small")


def test_avisos_y_saludos_reutilizan_la_voz_sin_cobrar_dos_veces(bases, presupuesto, abogada, conf):
    voz = Lectura(bases.privada, presupuesto, conf, VozSimulada())
    assert voz.aviso(abogada, "ajá") == voz.aviso(abogada, "ajá")
    for clave in ("saludo-uno", "saludo-dos"):
        t = Cola(bases.privada).encolar(estudio_id=abogada.estudio_id, usuario_id=abogada.id,
                                         tipo="investigacion", clave=clave, datos={})
        voz.leer(abogada, t.id, {"respuesta": [{"texto": "¡Hola! ¿Cómo estás?"}]})
    assert len(_movimientos(bases)) == 2
