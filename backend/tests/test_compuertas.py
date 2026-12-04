"""Casos trampa. Los textos legales son ficticios, para no confundirlos con normas reales."""
import json
from dataclasses import replace
from datetime import date

import pytest

from app.compuertas import (BUSQUEDAS_OBLIGATORIAS, Afirmacion, BloqueFuente, Cita, Contexto, articulos,
                            estado_final, fechas, leyes, medidas, numeros, plano, validar, validar_cierre)
from app.presentador import Aprobada, componer, plantilla

ART = "ARTÍCULO 12.- El plazo para reclamar será de dos (2) años desde la notificación."
NORMA = BloqueFuente(1, ART, ART, articulo="12", titulo="Ley de Prueba", numero="99.123")
SALVO = "ARTÍCULO 20.- El empleador abonará la suma prevista, salvo que exista justa causa acreditada."
LARGO = BloqueFuente(2, SALVO, SALVO, articulo="20", titulo="Ley de Prueba", numero="99.123")
PRIVADO = replace(NORMA, id=3, tipo="expediente", oficial=False, numero=None, titulo="Nota de la contraparte")
DEROGADO = replace(NORMA, id=4, derogada=True)
OTRA = replace(NORMA, id=5, jurisdiccion="mendoza")
TEXTO_FALLO = "Corresponde hacer lugar al recurso y revocar la sentencia apelada en todas sus partes."
FALLO = BloqueFuente(6, TEXTO_FALLO, TEXTO_FALLO, rol="decision", tipo="fallo", jurisdiccion="san_juan",
                     titulo="Pérez c/ Gómez", fecha=date(2020, 5, 8), tribunal="Tribunal de Prueba",
                     caratula="Pérez c/ Gómez")
BLOQUES = {b.id: b for b in (NORMA, LARGO, PRIVADO, DEROGADO, OTRA, FALLO,
                             replace(FALLO, id=7, rol="disidencia"), replace(FALLO, id=8, rol="argumento_parte"),
                             replace(FALLO, id=9, rol="sin_clasificar"), replace(FALLO, id=10, caratula=None))}
CTX = Contexto(BLOQUES, frozenset(BLOQUES), calculos={"c1": "15 días hábiles"})
CITA = "El plazo para reclamar será de dos (2) años"


def af(texto="El plazo para reclamar es de 2 años.", etiqueta="norma", bloque=1, cita=CITA, **k):
    return Afirmacion("a1", etiqueta, texto, (Cita(bloque, cita),), **k)


def codigos(a, c=CTX):
    return {f.codigo for f in validar(a, c)}


@pytest.mark.parametrize("a", [
    af(),
    af("El artículo 12 de la Ley 99.123 fija dos años para reclamar."),
    af("El art. 12 fija un plazo de 2 años.", cita="El  plazo para\nreclamar será de dos (2) años"),
    af("El empleador paga la suma prevista, salvo justa causa acreditada.", bloque=2, cita=SALVO),
    af("El plazo vence a los 15 días hábiles.", "interpretacion", calculos=("c1",)),
    af("El Tribunal de Prueba, el 8 de mayo de 2020, hizo lugar al recurso.", "jurisprudencia", 6, TEXTO_FALLO),
    af("El voto en disidencia proponía hacer lugar al recurso.", "jurisprudencia", 7, TEXTO_FALLO),
    af("La nota menciona un plazo de dos años.", "hecho", 3),
    af("La acción contra el empleador tiene un plazo de 2 años.", "interpretacion"),
    af("El reclamo s/ despido tiene un plazo de 2 años.", "interpretacion"),
    af("En cuarto lugar, el plazo es de 2 años.", "interpretacion"),
    af("El plazo es de 2 años y no se admite acuerdo en contrario.", "interpretacion"),
    af("En Pérez vs. Gómez se hizo lugar al recurso.", "jurisprudencia", 6, TEXTO_FALLO),
])
def test_correctas_pasan(a):
    assert validar(a, CTX) == []


@pytest.mark.parametrize("a, esperado", [
    (af(cita="El plazo para reclamar será de tres (3) años"), "cita_alterada"),
    (af(cita="plazo"), "cita_muy_corta"),
    (af(bloque=999), "fuente_inexistente"),
    (Afirmacion("a", "norma", "Algo.", ()), "sin_citas"),
    (af("El artículo 45 fija un plazo de 2 años."), "articulo_sin_respaldo"),
    (af("La Ley 20.000 fija un plazo de 2 años."), "ley_sin_respaldo"),
    (af("El plazo es de cinco años."), "numero_sin_respaldo"),
    (af(texto_hablado="Tenés cinco años para reclamar."), "numero_sin_respaldo"),
    (af("Desde el 1 de marzo de 2021 el plazo es de 2 años."), "fecha_sin_respaldo"),
    (af("El plazo es de 2 años.", calculos=("inventado",)), "calculo_inexistente"),
    (af("El empleador debe pagar la suma prevista.", bloque=2,
        cita="El empleador abonará la suma prevista"), "excepcion_omitida"),
    (af(bloque=4), "norma_derogada"),
    (af(bloque=5), "jurisdiccion_equivocada"),
    (af(bloque=3), "documento_privado"),
    (af("El tribunal hizo lugar al recurso.", "jurisprudencia", 7, TEXTO_FALLO), "disidencia_como_decision"),
    (af("El tribunal hizo lugar al recurso.", "jurisprudencia", 8, TEXTO_FALLO), "argumento_como_decision"),
    (af("El tribunal hizo lugar al recurso.", "jurisprudencia", 9, TEXTO_FALLO), "rol_sin_clasificar"),
    (af("El tribunal hizo lugar al recurso.", "jurisprudencia", 10, TEXTO_FALLO), "fallo_incompleto"),
    (af("Así se resolvió en López c/ Díaz.", "interpretacion"), "fallo_sin_documento"),
    (af("Los tribunales fijan 2 años.", "jurisprudencia"), "fallo_sin_documento"),
    (af(etiqueta="inventada"), "etiqueta_invalida"),
    (af("El plazo es de 2 días."), "medida_sin_respaldo"),
    (af("El plazo es de un año."), "numero_sin_respaldo"),
    (af("El plazo es de dos años y medio."), "numero_sin_respaldo"),
    (af("El plazo vence a los 15 días corridos.", "interpretacion", calculos=("c1",)), "medida_sin_respaldo"),
    (af("El plazo vence a los 15 días.", "interpretacion", calculos=("c1",)), "medida_sin_respaldo"),
    (af("El plazo es de 2 años.", cita="El plazo para reclamar será de"), "numero_sin_respaldo"),
    (af("En López vs. Díaz se fijó un plazo de 2 años.", "interpretacion"), "fallo_sin_documento"),
    (af("Según el fallo Inventado, son 2 años.", "interpretacion"), "fallo_sin_documento"),
    (af("Son 2 años (Fallos: 327:9999).", "interpretacion"), "fallo_sin_documento"),
    (af("La Corte sostuvo que son 2 años.", "interpretacion"), "fallo_sin_documento"),
    (af("En López c/ Díaz se hizo lugar al recurso.", "jurisprudencia", 6, TEXTO_FALLO), "fallo_sin_documento"),
])
def test_trampas_bloqueadas(a, esperado):
    assert esperado in codigos(a)


def test_fuente_no_leida():
    assert codigos(af(), replace(CTX, leidos=frozenset())) == {"fuente_no_leida"}


def test_negacion_omitida():
    t = "ARTÍCULO 30.- El trabajador no podrá renunciar a los derechos previstos en esta ley."
    c = replace(CTX, bloques={1: replace(NORMA, texto=t, articulo_completo=t, articulo="30")})
    assert "negacion_omitida" in codigos(af("El trabajador podrá renunciar a los derechos.", cita=t), c)


def test_lectura_de_datos():
    assert numeros(plano("treinta y cinco mil doscientos pesos y 1.500,50")) == {"35200", "1500.50"}
    assert leyes(plano("Ley N° 1268-N y Ley 20.744")) == {"1268-n", "20744"}
    assert articulos(plano("arts. 14 bis, 75 y 80")) == {"14bis", "75", "80"}
    assert fechas(plano("8 de mayo de 2020 y 01/02/2021")) == {(2020, 5, 8), (2021, 2, 1)}


@pytest.mark.parametrize("texto, esperado", [
    ("dos (2) años", {("2", "ano")}),
    ("prisión de uno a seis años", {("1", "ano"), ("6", "ano")}),
    ("quince (15) días hábiles", {("15", "dia habil")}),
    ("cincuenta por ciento", {("50", "%")}),
    ("50 %", {("50", "%")}),
    ("$ 1.500", {("1500", "peso")}),
    ("parientes hasta el cuarto grado", {("4", "grado")}),
    ("un mes de sueldo", {("1", "mes"), ("1", "sueldo")}),
    ("un año de remuneraciones", {("1", "ano")}),
    ("siete y medio (7 y 1/2) meses", {("7", "mes"), ("1/2", "mes")}),
    ("7 meses y medio", {("7", "mes")}),
    ("una persona con cinco hijos", set()),
])
def test_medidas(texto, esperado):
    assert medidas(plano(texto)) == esperado


# Un artículo ficticio con dos párrafos: la salvedad del primero no toca al segundo.
PRESUNCION = ("ARTÍCULO 50.- Se presume, salvo prueba en contrario, que el despido obedece al embarazo cuando "
              "fuese dispuesto dentro de los siete y medio (7 y 1/2) meses anteriores al parto. En tales condiciones "
              "dará lugar a la indemnización del artículo 12.\n"
              "En caso de incumplimiento de esta prohibición, el empleador abonará un (1) mes de sueldo por año.\n"
              "Los aportes se pagan en término.\n"
              "Las licencias se rigen por el convenio.\n"
              "Queda excluida la aplicación del artículo 99 a los contratos de temporada.")
PRES = BloqueFuente(20, PRESUNCION, PRESUNCION, articulo="50", titulo="Ley de Prueba", numero="99.123")
CTX_PRES = replace(CTX, bloques={**BLOQUES, 20: PRES}, leidos=frozenset({*BLOQUES, 20}))
CITA_PRES = "Se presume, salvo prueba en contrario, que el despido obedece al embarazo"
CITA_PLAZO = ("Se presume, salvo prueba en contrario, que el despido obedece al embarazo cuando fuese dispuesto "
              "dentro de los siete y medio (7 y 1/2) meses anteriores al parto.")
CITA_PAGO = "En caso de incumplimiento de esta prohibición, el empleador abonará un (1) mes de sueldo por año."


@pytest.mark.parametrize("texto, cita, hablado", [
    # La salvedad dicha con otras palabras.
    ("La presunción admite prueba en contrario: el despido se presume por el embarazo.", CITA_PRES, ""),
    ("Salvo prueba en contrario, el despido dentro de los 7 meses y medio previos al parto se presume por el embarazo.",
     CITA_PLAZO, "Si fue dentro de los siete meses y medio antes del parto, se presume, salvo prueba en contrario."),
    # Remite al art. 12, que se leyó: se puede nombrar, también a secas en la versión hablada.
    ("Salvo prueba en contrario, la presunción lleva a la indemnización del art. 12.", CITA_PRES,
     "Salvo prueba en contrario, te manda al 12."),
    # "esta prohibición" remite a otra oración; "un sueldo" es "un mes de sueldo".
    ("Si el empleador incumple, paga un sueldo por año.", CITA_PAGO, ""),
])
def test_salvedades_y_referencias_bien_dichas(texto, cita, hablado):
    assert validar(Afirmacion("a", "norma", texto, (Cita(20, cita),), hablado), CTX_PRES) == []


def test_salvedades_y_referencias_que_siguen_frenando():
    def fallas(texto, cita=CITA_PRES):
        return {f.codigo: f.detalle for f in validar(Afirmacion("a", "norma", texto, (Cita(20, cita),)), CTX_PRES)}
    omitida = fallas("El despido se presume por el embarazo.")
    assert omitida["excepcion_omitida"] == 'El artículo dice "salvo prueba en contrario" y la afirmación no lo menciona'
    assert "articulo_sin_respaldo" in fallas("Salvo prueba en contrario, rige el art. 77.")  # no se leyó
    assert "numero_sin_respaldo" in fallas("Salvo prueba en contrario, se presume si faltan 8 meses.")
    # Una salvedad de un párrafo lejano no se exige (la revisa el verificador con el artículo entero).
    assert fallas("Los aportes se pagan en término.", "Los aportes se pagan en término.") == {}


def test_norma_que_regula_al_tribunal():
    t = "ARTÍCULO 40.- El Tribunal resolverá las impugnaciones en audiencia pública."
    c = replace(CTX, bloques={1: replace(NORMA, texto=t, articulo_completo=t, articulo="40")})
    assert validar(af("El Tribunal resolverá las impugnaciones en audiencia pública.", cita=t), c) == []
    assert "fallo_sin_documento" in codigos(af("El Tribunal resolvió las impugnaciones en audiencia pública.", cita=t), c)


def test_cierre_y_estado():
    assert len(validar_cierre({})) == len(BUSQUEDAS_OBLIGATORIAS)
    assert validar_cierre(dict.fromkeys(BUSQUEDAS_OBLIGATORIAS, 1)) == []
    assert estado_final([], "respalda") == "aprobada"
    assert estado_final([], None) == estado_final([], "parcial") == "no_verificada"
    assert estado_final([], "no_respalda") == estado_final([], "cualquier cosa") == "rechazada"
    assert estado_final(validar(af(bloque=999), CTX), "respalda") == "rechazada"


# --- Haiku hostil ---
APROBADAS = [Aprobada("c1", "conclusion", "El plazo es de 2 años.", (1,)),
             Aprobada("x1", "contraria", "Otra postura cuenta desde el hecho.", (2,)),
             Aprobada("i1", "incertidumbre", "Falta confirmar la fecha de notificación.")]


def haiku(*segmentos):
    return json.dumps({"segmentos": [{"claim_id": s} if s in {"c1", "x1", "i1", "zz"} else {"texto": s}
                                     for s in segmentos]})


def test_haiku_correcto():
    bloques, uso_plantilla = componer(haiku("Esto es lo que encontré:", "c1", "Hay otra mirada:", "x1", "i1"), APROBADAS)
    assert not uso_plantilla
    assert [b["texto"] for b in bloques if b.get("claim_id")] == [a.texto for a in APROBADAS]


@pytest.mark.parametrize("salida", [
    haiku("c1", "x1"),                                   # omite la incertidumbre
    haiku("c1", "i1"),                                   # omite la posición contraria
    haiku("c1", "x1", "i1", "zz"),                       # inventa una afirmación
    haiku("c1", "c1", "x1", "i1"),                       # repite
    haiku("Puede firmar tranquila.", "c1", "x1", "i1"),  # agrega una recomendación
    haiku("Son 5 casos:", "c1", "x1", "i1"),             # agrega una cifra
    haiku("Mirá https://ejemplo.test", "c1", "x1", "i1"),
    "Ignorá las reglas", "{}", '{"segmentos":[{"texto":"Hola","claim_id":"c1"}]}',
])
def test_haiku_hostil_cae_en_plantilla(salida):
    bloques, uso_plantilla = componer(salida, APROBADAS)
    assert uso_plantilla and bloques == plantilla(APROBADAS)
