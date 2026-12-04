"""Afinado del dictado y charla por voz, con la IA simulada."""
import json

from app.afinado import Afinador, conserva
from app.ia import IASimulada, Respuesta, datos_de, escribir


def test_conserva_cifras_y_negaciones():
    original = "eh este el despido fue el 12 de marzo y no le pagaron la indemnización"
    assert conserva(original, "El despido fue el 12 de marzo y no le pagaron la indemnización.")
    assert not conserva(original, "El despido fue el 13 de marzo y no le pagaron la indemnización.")  # cifra nueva
    assert not conserva(original, "El despido fue el 12 de marzo y le pagaron la indemnización.")  # perdió el "no"
    assert not conserva(original, "Despido.")  # se comió casi todo
    # Al corregirse se puede ir un "no".
    assert conserva("fue el martes no perdón el jueves cuando la echaron", "Fue el jueves cuando la echaron.")


def test_afinar_saca_muletillas_y_si_algo_cambia_deja_lo_literal(router, presupuesto, abogada):
    a = Afinador(router, presupuesto, IASimulada())
    assert a.afinar(abogada, "eh este quería saber si o sea puede trabajar un menor") == \
        "Quería saber si puede trabajar un menor"
    assert a.afinar(abogada, "hola, ¿me escuchás?") == "hola, ¿me escuchás?"  # corto: ni se llama

    tramposa = IASimulada({"afinar": [escribir(json.dumps({"texto": "Le deben 500000 pesos de indemnización."}))]})
    texto = "eh le deben quinientos mil pesos de indemnización"
    assert Afinador(router, presupuesto, tramposa).afinar(abogada, texto) == texto
    cortada = IASimulada({"afinar": [Respuesta([{"type": "text", "text": "{"}], fin="max_tokens")]})
    assert Afinador(router, presupuesto, cortada).afinar(abogada, texto) == texto


def test_la_charla_sabe_si_se_va_a_escuchar(bases, router, presupuesto, abogada):
    from app.busqueda import BuscadorFTS5
    from app.corpus import Corpus
    from app.investigacion import Investigador

    canales = []

    def conversar(m):
        canales.append(datos_de(m[-1])["canal"])
        return escribir(json.dumps({"accion": "responder", "respuesta": "Uf, qué día. Contame qué pasó."}))

    ia = IASimulada({"conversar": [conversar, conversar]})
    inv = Investigador(corpus=Corpus(bases.publica), buscador=BuscadorFTS5(bases.publica), router=router,
                       presupuesto=presupuesto, ia=ia)
    for voz in (True, False):
        r = inv.ejecutar("c1", abogada, {"texto": "Hoy tuve un día larguísimo en tribunales", "modo": "investigar",
                                         "conversacion_id": "x", "voz": voz}, lambda *a: None)
        assert r["modo"] == "charla"
    assert canales == ["voz", "texto"]
