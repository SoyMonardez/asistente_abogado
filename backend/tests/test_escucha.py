from app.escucha import puntuar, decidir


def test_signos_sin_reescribir_datos():
    assert puntuar("Hola,¿me escuchás?") == "Hola, ¿me escuchás?"
    assert puntuar("Hola.¿Qué tal?") == "Hola. ¿Qué tal?"
    assert puntuar("cuánto cuesta?") == "¿Cuánto cuesta?"
    assert puntuar("Se pagaron $1.234,50 el 3/4. ¡Gracias!") == "Se pagaron $1.234,50 el 3/4. ¡Gracias!"
    assert puntuar("no fue el martes", parcial=True) == "No fue el martes"
    assert puntuar("no fue el martes") == "No fue el martes."
    assert puntuar("hola, me escuchás.") == "Hola, ¿me escuchás?"


def test_escucha_no_asiente_a_preguntas_ni_a_texto_inseguro():
    assert decidir("¿Me podés contar qué pasó después de firmar?", "relato", .92, .33) is None
    assert decidir("Me parece que estaba en casa y me llamó.", "relato", .31, .08) is None
    assert decidir("Me parece que estaba en casa y me llamó.", "relato", .81, .01) is None
    assert decidir("En realidad, me equivoqué, fue el jueves.", "correccion", .87, .2) == "entiendo"
    assert decidir("Te cuento lo que pasó cuando llegó mi cliente.", "relato", .75, .18) == "ajá"
    assert decidir("Necesito que averigües si esto es legal.", "pedido", .9, .3) is None
