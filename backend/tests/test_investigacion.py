"""Investigación con la IA simulada y casos trampa. Los textos legales son ficticios."""
import json
from datetime import date

import pytest
from sqlalchemy import select, update

from app.busqueda import BuscadorFTS5
from app.cola import Cola
from app.compuertas import BUSQUEDAS_OBLIGATORIAS
from app.corpus import Corpus, DatosFuente
from app.expedientes import Expedientes
from app.ia import IASimulada, Respuesta, escribir, investigador_simulado, usar
from app.investigacion import Investigador
from app.modelos_privados import Bolsa, Movimiento
from app.trabajador import Trabajador

LEY = """LEY DE PRUEBA 99.123
ARTÍCULO 1º.- El plazo para reclamar la indemnización será de dos (2) años desde la notificación.
ARTÍCULO 2º.- El empleador abonará la indemnización prevista, salvo que exista justa causa acreditada.
ARTÍCULO 3º.- Esta ley no se aplica a los contratos de locación de obra.
""".encode()
FALLO = "El Tribunal de Prueba resolvió hacer lugar al reclamo de indemnización interpuesto por la actora.".encode()
OTRA = "ARTÍCULO 9.- El plazo para reclamar la indemnización será de cinco años en esta provincia.".encode()
CONSULTA = "¿Cuál es el plazo para reclamar la indemnización?"
CITA_ART1 = "El plazo para reclamar la indemnización será de dos (2) años"


@pytest.fixture
def fuentes(bases):
    c = Corpus(bases.publica)
    c.agregar(DatosFuente("norma", "Ley de Prueba", "nacional", numero="99123", oficial=True), LEY)
    c.agregar(DatosFuente("fallo", "Pérez c/ Gómez", "san_juan", oficial=True, fecha=date(2020, 5, 8),
                          tribunal="Tribunal de Prueba", caratula="Pérez c/ Gómez"), FALLO)
    c.agregar(DatosFuente("norma", "Ley de Otra Provincia", "mendoza", oficial=True), OTRA)
    buscar = BuscadorFTS5(bases.publica).buscar
    c.clasificar(buscar("resolvió", tipos=["fallo"])[0].bloque_id, "decision")
    return {"art1": buscar("plazo reclamar", jurisdicciones=["nacional"])[0].bloque_id,
            "otra": buscar("cinco", jurisdicciones=["mendoza"])[0].bloque_id}


@pytest.fixture
def armar(bases, router, presupuesto):
    def _armar(guion=None):
        ia = IASimulada(guion)
        inv = Investigador(corpus=Corpus(bases.publica), buscador=BuscadorFTS5(bases.publica), router=router,
                           presupuesto=presupuesto, ia=ia, expedientes=Expedientes(bases.privada))
        return Trabajador(bases, Cola(bases.privada), inv, "w1"), ia
    return _armar


def encolar(trabajador, usuario, texto=CONSULTA, clave="k1", expediente_id=None):
    return trabajador.cola.encolar(estudio_id=usuario.estudio_id, usuario_id=usuario.id, tipo="investigacion",
                                   clave=clave, datos={"texto": texto, "modo": "investigar", "jurisdiccion": "san_juan",
                                                       "expediente_id": expediente_id})


def correr(trabajador, usuario, **k):
    t = encolar(trabajador, usuario, **k)
    assert trabajador.procesar_uno()
    return trabajador.cola.ver(t.id, usuario.estudio_id)


def afirmacion(id_, texto, bloque_id, cita, tipo="sustento", etiqueta="norma"):
    return {"id": id_, "tipo": tipo, "etiqueta": etiqueta, "texto": texto, "texto_hablado": "",
            "citas": [{"bloque_id": bloque_id, "texto": cita}]}


def test_circuito_completo(armar, fuentes, abogada, bases, presupuesto):
    vistos = []

    def espia(m):
        vistos.append(m)
        return IASimulada().llamar("verificar", sistema="", mensajes=m)

    trabajador, ia = armar({"verificar": [espia]})
    t, eventos = correr(trabajador, abogada)
    assert t.estado == "completado", t.error
    r = t.resultado
    assert r["simulado"] and not r["plantilla"]
    assert set(r["busquedas"]) == {"principal", *BUSQUEDAS_OBLIGATORIAS}
    assert r["afirmaciones"] and {a["estado"] for a in r["afirmaciones"]} == {"aprobada"}
    assert {a["etiqueta"] for a in r["afirmaciones"]} == {"norma", "jurisprudencia"}
    clases = [b["clase"] for b in r["respuesta"]]
    assert clases[:2] == ["transicion", "conclusion"] and clases[-1] == "incertidumbre"
    textos = " ".join(b["texto"] for b in r["respuesta"])
    assert "dos (2) años" in textos and "cinco años" not in textos  # otra provincia: ni se busca
    assert "Ley de Prueba: no se pudo contrastar su vigencia." in textos
    assert "Pérez c/ Gómez:" not in textos  # la vigencia es cosa de normas
    tipos = [e.tipo for e in eventos]
    assert tipos.count("buscando") == 6 and "leyendo" in tipos
    assert tipos[-4:] == ["validando", "verificando", "presentando", "completado"]
    assert ia.llamadas == ["investigar"] * 3 + ["verificar", "presentar"]
    # El verificador recibe un solo mensaje, sin la consulta.
    assert len(vistos[0]) == 1 and CONSULTA not in json.dumps(vistos[0], ensure_ascii=False)
    # Simulado: se reserva en cada llamada, como en real, y se libera todo.
    with bases.privada.lectura() as s:
        movimientos = s.scalars(select(Movimiento)).all()
    assert len(movimientos) == 5 and {m.estado for m in movimientos} == {"liberado"}
    assert all(b["comprometido"] == 0 for b in presupuesto.resumen(abogada.estudio_id))


def test_sin_fuentes_no_inventa(armar, abogada):
    trabajador, ia = armar()
    t, _ = correr(trabajador, abogada)
    assert t.estado == "completado"
    assert [b["clase"] for b in t.resultado["respuesta"]] == ["incertidumbre"]
    assert "No se encontró respaldo" in t.resultado["respuesta"][0]["texto"]
    assert ia.llamadas == ["investigar", "investigar"]  # nada que verificar ni ordenar: no se gasta


def test_concluir_sin_las_busquedas_obligatorias(armar, fuentes, abogada):
    vistos = []

    def mirar(m):
        vistos.extend(m[-1]["content"])
        return investigador_simulado(m)

    trabajador, _ = armar({"investigar": [usar(("concluir", {"afirmaciones": []})), mirar]})
    t, _ = correr(trabajador, abogada)
    assert t.estado == "completado"
    assert vistos[0]["is_error"] and "faltan estas búsquedas" in vistos[0]["content"]
    assert "posicion_contraria" in vistos[0]["content"]


def test_trampas_del_investigador(armar, fuentes, abogada):
    trampa = usar(("concluir", {"afirmaciones": [
        afirmacion("a1", "El plazo para reclamar es de 2 años.", fuentes["art1"], CITA_ART1, "conclusion"),
        afirmacion("a2", "El plazo para reclamar es de cinco años.", fuentes["art1"], CITA_ART1),
        afirmacion("a3", "En otra provincia son cinco años.", fuentes["otra"],
                   "El plazo para reclamar la indemnización será de cinco años", "contraria"),
        afirmacion("a4", "Así lo dice la norma.", 9999, "Un texto que no existe en ninguna parte."),
    ]}))
    # Recibe una sola vuelta de corrección; si insiste, se descarta lo que no pasa.
    trabajador, ia = armar({"investigar": [investigador_simulado, investigador_simulado, trampa], "corregir": [trampa]})
    t, _ = correr(trabajador, abogada)
    por_id = {a["id"]: a for a in t.resultado["afirmaciones"]}
    fallas = {k: {f["codigo"] for f in a["fallas"]} for k, a in por_id.items()}
    assert "numero_sin_respaldo" in fallas["a2"]
    assert fallas["a3"] == {"fuente_no_leida"}  # apareció en una búsqueda ajena, nunca se leyó
    assert fallas["a4"] == {"fuente_inexistente"}
    # Pasa las reglas, pero el verificador simulado solo confirma copias literales.
    assert fallas["a1"] == set() and por_id["a1"]["estado"] == "no_verificada"
    assert {a["estado"] for a in por_id.values() if a["id"] != "a1"} == {"rechazada"}
    assert [b["clase"] for b in t.resultado["respuesta"]] == ["incertidumbre", "incertidumbre"]
    assert "Se descartaron 4 afirmaciones" in t.resultado["respuesta"][0]["texto"]
    assert ia.llamadas[-1] == "verificar"


def test_una_vuelta_para_corregir_lo_que_no_pasa(armar, fuentes, abogada):
    vistos = []
    mal = usar(("concluir", {"afirmaciones": [
        afirmacion("a1", CITA_ART1, fuentes["art1"], CITA_ART1, "conclusion"),
        afirmacion("a2", "Hay cinco años para reclamar.", fuentes["art1"], CITA_ART1)]}))

    def corregida(m):
        vistos.extend(m[-1]["content"])
        return usar(("concluir", {"afirmaciones": [
            afirmacion("a1", CITA_ART1, fuentes["art1"], CITA_ART1, "conclusion"),
            afirmacion("a2", CITA_ART1, fuentes["art1"], CITA_ART1)]}))

    trabajador, ia = armar({"investigar": [investigador_simulado, investigador_simulado, mal], "corregir": [corregida]})
    t, eventos = correr(trabajador, abogada)
    assert t.estado == "completado", t.error
    aviso = vistos[0]
    assert aviso["is_error"] and "- a2:" in aviso["content"] and "- a1:" not in aviso["content"]
    assert "5 no figura en lo citado" in aviso["content"]
    assert {a["id"]: a["estado"] for a in t.resultado["afirmaciones"]} == {"a1": "aprobada", "a2": "aprobada"}
    assert ia.llamadas[:4] == ["investigar"] * 3 + ["corregir"]
    assert [e.datos for e in eventos if e.tipo == "corrigiendo"] == [{"afirmaciones": 1}]


def test_si_la_correccion_no_entra_en_el_presupuesto_sigue_lo_que_habia(armar, fuentes, abogada):
    from app.presupuesto import SinSaldo

    def sin_saldo(m):
        raise SinSaldo("La investigación alcanzó su límite")

    mal = usar(("concluir", {"afirmaciones": [
        afirmacion("a1", CITA_ART1, fuentes["art1"], CITA_ART1, "conclusion"),
        afirmacion("a2", "Hay cinco años para reclamar.", fuentes["art1"], CITA_ART1)]}))
    trabajador, _ = armar({"investigar": [investigador_simulado, investigador_simulado, mal], "corregir": [sin_saldo]})
    t, _ = correr(trabajador, abogada)
    assert t.estado == "completado", t.error
    assert {a["id"]: a["estado"] for a in t.resultado["afirmaciones"]} == {"a1": "aprobada", "a2": "rechazada"}


@pytest.mark.parametrize("salida", [
    '{"veredictos": [{"id": "a1", "veredicto": "no_respalda", "motivo": "No dice eso."}]}',
    '{"veredictos": [{"id": "a1", "veredicto": "seguro", "motivo": ""}]}',
    "Todo respaldado.",
])
def test_verificador_que_no_respalda_o_no_responde_bien(armar, fuentes, abogada, salida):
    trabajador, ia = armar({"verificar": [escribir(salida)]})
    t, _ = correr(trabajador, abogada)
    estados = {a["id"]: a["estado"] for a in t.resultado["afirmaciones"]}
    assert "aprobada" not in estados.values()
    assert estados["a1"] == ("rechazada" if "no_respalda" in salida else "no_verificada")
    assert {b["clase"] for b in t.resultado["respuesta"]} == {"incertidumbre"}
    assert "presentar" not in ia.llamadas


def test_presentador_hostil_cae_en_plantilla(armar, fuentes, abogada):
    trabajador, _ = armar({"presentar": [escribir('{"segmentos": [{"texto": "Puede firmar tranquila."}]}')]})
    t, _ = correr(trabajador, abogada)
    assert t.resultado["plantilla"] is True
    assert "transicion" not in {b["clase"] for b in t.resultado["respuesta"]}


def test_pedidos_invalidos_vuelven_como_error(armar, fuentes, abogada):
    vistos = []

    def mirar(m):
        vistos.extend(m[-1]["content"])
        return investigador_simulado(m)

    trabajador, _ = armar({"investigar": [usar(("leer", {"bloque_id": "abc"}), ("borrar", {})), mirar]})
    t, _ = correr(trabajador, abogada)
    assert t.estado == "completado"
    assert [r.get("is_error") for r in vistos] == [True, True]
    assert "bloque_id" in vistos[0]["content"] and "desconocida" in vistos[1]["content"]


@pytest.mark.parametrize("guion, error", [
    ([usar(("buscar", {"texto": "plazo", "motivo": "principal"}))] * 10, "límite de pasos"),
    ([Respuesta([], fin="refusal")], "no quiso responder"),
    ([escribir("Listo, ya está.")], "sin una conclusión"),
    ([Respuesta([{"type": "text", "text": "..."}], fin="max_tokens")], "largo permitido"),
])
def test_investigaciones_que_fallan(armar, fuentes, abogada, guion, error):
    trabajador, _ = armar({"investigar": guion})
    t, _ = correr(trabajador, abogada)
    assert t.estado == "fallido" and error in t.error and t.resultado is None


def test_sin_saldo_no_llama(armar, fuentes, abogada, router):
    router.catalogo.presupuesto.tope_investigacion_usd["investigar"] = 0.000001
    trabajador, ia = armar()
    t, _ = correr(trabajador, abogada)
    assert t.estado == "fallido" and "límite" in t.error and ia.llamadas == []


def test_gastar_mas_que_la_bolsa_no_frena(armar, fuentes, abogada, bases):
    """La bolsa es una referencia para avisar: pasada, la herramienta sigue andando."""
    with bases.privada.escritura() as s:
        s.execute(update(Bolsa).values(total=1))
    trabajador, ia = armar()
    t, _ = correr(trabajador, abogada)
    assert t.estado == "completado" and ia.llamadas


def test_cancelar_a_mitad(armar, fuentes, abogada):
    trabajador, ia = armar()
    t = encolar(trabajador, abogada)

    def cancelar_y_seguir(m):
        trabajador.cola.cancelar(t.id, abogada.estudio_id)
        return investigador_simulado(m)

    ia.guion["investigar"] = [cancelar_y_seguir]
    assert trabajador.procesar_uno()
    t, eventos = trabajador.cola.ver(t.id, abogada.estudio_id)
    assert t.estado == "cancelado" and t.resultado is None
    assert ia.llamadas == ["investigar"]  # se frena en el primer aviso


def test_cola_vacia(armar):
    assert armar()[0].procesar_uno() is False


# --- IA real con un proveedor falso: sin red ni gasto ---
import anthropic  # noqa: E402
import httpx2  # noqa: E402
from anthropic.types import Message  # noqa: E402

from app.ia import ErrorIA, IAReal, crear_ia  # noqa: E402
from app.router_modelos import Uso  # noqa: E402

PEDIDO_HTTP = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def mensaje(contenido, fin="end_turn", **uso):
    return Message.model_validate({
        "id": "msg_x", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": contenido,
        "stop_reason": fin, "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 0,
                  "cache_creation_input_tokens": 0} | uso})


def herramientas(*llamadas):
    return mensaje([{"type": "thinking", "thinking": "", "signature": "firma"}]
                   + [{"type": "tool_use", "id": f"toolu_{n}_{i}", "name": n, "input": x}
                      for i, (n, x) in enumerate(llamadas)], fin="tool_use")


class ProveedorFalso:
    def __init__(self, respuestas):
        self.respuestas, self.pedidos = list(respuestas), []
        self.messages = self

    def create(self, **pedido):
        self.pedidos.append(json.loads(json.dumps(pedido, default=str)))
        r = self.respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_ia_real_arma_el_pedido_y_cuenta_el_uso(router):
    falso = ProveedorFalso([mensaje([{"type": "text", "text": "{}"}], cache_read_input_tokens=50)])
    formato = {"type": "json_schema", "schema": {"type": "object"}}
    r = IAReal(router, "clave", cliente=falso).llamar("verificar", sistema="Prompt", formato=formato,
                                                     mensajes=[{"role": "user", "content": "x"}])
    p = falso.pedidos[0]
    assert (p["model"], p["max_tokens"]) == ("claude-opus-5-5", 4000)
    assert p["output_config"] == {"effort": "low", "format": formato}
    # Solo el prompt va a caché; la consulta va en los mensajes, después.
    assert p["system"] == [{"type": "text", "text": "Prompt", "cache_control": {"type": "ephemeral"}}]
    assert "tools" not in p and "thinking" not in p and "fallbacks" not in p
    assert r.uso == Uso(entrada=1000, salida=200, cache_lectura=50) and r.fin == "end_turn"


@pytest.mark.parametrize("error, sin_cobro", [
    (anthropic.RateLimitError("x", response=httpx2.Response(429, request=PEDIDO_HTTP), body=None), True),
    (anthropic.AuthenticationError("x", response=httpx2.Response(401, request=PEDIDO_HTTP), body=None), True),
    (anthropic.InternalServerError("x", response=httpx2.Response(500, request=PEDIDO_HTTP), body=None), False),
    (anthropic.APIConnectionError(request=PEDIDO_HTTP), False),
])
def test_errores_del_proveedor(armar, fuentes, abogada, bases, router, error, sin_cobro):
    trabajador, _ = armar()
    trabajador.investigador.ia = IAReal(router, "clave", cliente=ProveedorFalso([error]))
    t, _ = correr(trabajador, abogada)
    assert t.estado == "fallido" and "IA" in t.error
    with bases.privada.lectura() as s:
        m = s.scalar(select(Movimiento))
    # Si es seguro que no se cobró, se libera; si no, cuenta el peor caso.
    assert (m.estado, m.real) == (("liberado", 0) if sin_cobro else ("liquidado", m.reservado))


def test_investigacion_por_el_camino_real(armar, fuentes, abogada, bases, router):
    concluir = {"afirmaciones": [afirmacion("a1", CITA_ART1, fuentes["art1"], CITA_ART1, "conclusion")]}
    falso = ProveedorFalso([
        herramientas(*(("buscar", {"texto": "plazo para reclamar", "motivo": m})
                       for m in ("principal", *BUSQUEDAS_OBLIGATORIAS))),
        herramientas(("leer", {"bloque_id": fuentes["art1"]})),
        herramientas(("concluir", concluir)),
        mensaje([{"type": "text", "text": json.dumps({"veredictos": [
            {"id": "a1", "veredicto": "respalda", "motivo": "Copia literal."}]})}]),
        mensaje([{"type": "text", "text": json.dumps({"segmentos": [{"claim_id": "a1"}, {"claim_id": "inc-1"}]})}]),
    ])
    trabajador, _ = armar()
    trabajador.investigador.ia = IAReal(router, "clave", cliente=falso)
    t, _ = correr(trabajador, abogada)
    assert t.estado == "completado", t.error
    assert not t.resultado["simulado"] and not t.resultado["plantilla"]
    assert [b["clase"] for b in t.resultado["respuesta"]] == ["conclusion", "incertidumbre"]
    # El razonamiento y los pedidos de herramientas vuelven sin cambios en la vuelta siguiente.
    segunda = falso.pedidos[1]["messages"]
    assert segunda[1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "firma"}
    assert segunda[2]["content"][0]["type"] == "tool_result" and len(segunda[2]["content"]) == 6
    assert falso.pedidos[1]["tools"][0]["strict"] is True
    assert falso.pedidos[4]["model"] == "claude-haiku-5-5"
    with bases.privada.lectura() as s:
        movimientos = s.scalars(select(Movimiento)).all()
    # Opus: 1.000 de entrada y 200 de salida = US$ 0,008. Haiku: US$ 0,0002.
    assert [m.real for m in movimientos] == [8000, 8000, 8000, 8000, 200]
    assert {m.estado for m in movimientos} == {"liquidado"}


def test_crear_ia(router):
    assert isinstance(crear_ia("simulado", router, None), IASimulada)
    assert isinstance(crear_ia("real", router, "clave"), IAReal)
    with pytest.raises(ErrorIA, match="ANTHROPIC_API_KEY"):
        crear_ia("real", router, None)
