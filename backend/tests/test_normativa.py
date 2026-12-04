"""Catálogo de InfoLEG y texto oficial de argentina.gob.ar, sin salir a internet."""
import zipfile
from datetime import date

import httpx
import pytest

from app import infoleg
from app.busqueda import BuscadorFTS5
from app.corpus import Corpus
from app.normativa import ErrorNormativa, Normativa, _citada, cuerpo

PAGINA = """<!doctype html><html><head><title>Ley 20744</title><script>var x = 1;</script></head><body>
<nav>Menú del sitio</nav>
<div class="infoleg-norma-body infoleg-mode-actualizado">
<p><strong>LEY N° 20.744</strong></p>
<p>Artículo 1° — Fuentes de regulación. El contrato de trabajo y la relación de trabajo se rige por esta ley.</p>
<div><p>Artículo 32. — Capacidad. Las personas desde los dieciocho (18) años pueden celebrar contrato de trabajo.</p>
<p><i>Artículo sustituido por art. 2° de la Ley N° 26.390 B.O. 25/6/2008</i></p></div>
<p>Artículo 245. — Indemnización por antigüedad o despido. Texto según la Ley 27.802.</p>
</div>
<footer>Pie del sitio</footer></body></html>"""


@pytest.fixture
def catalogo(bases, tmp_path):
    cab = ("id_norma,tipo_norma,numero_norma,titulo_resumido,titulo_sumario,fecha_boletin,texto_original,"
           "texto_actualizado\n")
    fichas = tmp_path / "f.zip"
    with zipfile.ZipFile(fichas, "w") as z:
        z.writestr("f.csv", "﻿" + cab
                   + "25552,Ley,20744,REGIMEN,LEY DE CONTRATO DE TRABAJO,1974-09-27,http://x,http://y\n"
                   + "141792,Ley,26390,LEYES - MODIFICACION,PROHIBICION DEL TRABAJO INFANTIL,2008-06-25,http://x,\n"
                   + "395521,Decreto,70,ECONOMIA,BASES PARA LA RECONSTRUCCION DE LA ECONOMIA,2023-12-21,http://x,\n"
                   + "360760,Decreto,70,SERVICIO EXTERIOR,SERVICIO EXTERIOR,2022-02-11,http://x,\n")
    mods = tmp_path / "m.csv"
    mods.write_text("id_norma_modificada,id_norma_modificatoria,tipo_norma,nro_norma,fecha_boletin\n"
                    "25552,141792,Ley,26390,2008-06-25\n25552,423680,Ley,27802,2026-03-06\n"
                    "25552,999999,Ley,99999,2026-11-01\n", "utf-8")
    infoleg.importar(bases.publica, fichas, mods, date(2026, 12, 3))
    return bases


def _normativa(bases, paginas: dict[str, str], pedidos: list[str]):
    def responder(request: httpx.Request) -> httpx.Response:
        pedidos.append(str(request.url))
        cuerpo_html = paginas.get(request.url.path)
        return httpx.Response(200, text=cuerpo_html) if cuerpo_html else httpx.Response(404)

    cliente = httpx.Client(transport=httpx.MockTransport(responder))
    return Normativa(bases.publica, Corpus(bases.publica), cliente=cliente, pausa=0)


def test_buscar_por_numero_nombre_y_anio(catalogo):
    n = _normativa(catalogo, {}, [])
    assert n.buscar("ley 20.744")[0]["infoleg_id"] == 25552
    assert n.buscar("Ley N° 26390")[0]["norma"].startswith("Ley 26390: Prohibicion del trabajo infantil")
    assert len(n.buscar("ley 26390")) == 1  # "ley" sola no agrega ruido
    assert n.buscar("DNU 70/2023")[0]["infoleg_id"] == 395521
    assert n.buscar("decreto 70/22")[0]["infoleg_id"] == 360760
    r = n.buscar("contrato de trabajo")
    assert r[0]["infoleg_id"] == 25552 and r[0]["texto_disponible"] == "actualizado" and not r[0]["en_biblioteca"]


def test_traer_guarda_solo_el_texto_de_la_norma(catalogo):
    pedidos = []
    n = _normativa(catalogo, {"/normativa/nacional/25552/actualizacion": PAGINA}, pedidos)
    fuente_id, nueva = n.traer(25552)
    assert nueva and pedidos == ["https://www.argentina.gob.ar/normativa/nacional/25552/actualizacion"]
    assert n.traer(25552) == (fuente_id, False) and len(pedidos) == 1  # no la vuelve a pedir
    assert n.buscar("20744")[0]["en_biblioteca"]

    hallados = BuscadorFTS5(catalogo.publica).buscar("capacidad dieciocho", fuentes=[fuente_id])
    assert hallados and hallados[0].articulo == "32"
    c = Corpus(catalogo.publica).contexto(hallados[0].bloque_id)
    assert c["fuente"].titulo == "Ley 20744: Ley de contrato de trabajo" and c["fuente"].oficial
    texto = c["version"].texto
    assert "Menú del sitio" not in texto and "Pie del sitio" not in texto and "var x" not in texto
    # El texto menciona la Ley 27.802 (06/03/2026): está al día hasta ahí; la 99999 es posterior.
    assert c["version"].texto_al == date(2026, 3, 6)
    assert c["vigencia"].estado == "posible_cambio" and "1 norma" in c["vigencia"].texto


def test_texto_original_y_errores(catalogo):
    n = _normativa(catalogo, {"/normativa/nacional/141792/texto": PAGINA.replace("actualizado", "original")}, [])
    fuente_id, _ = n.traer(141792)
    c = Corpus(catalogo.publica).contexto(BuscadorFTS5(catalogo.publica).buscar("capacidad", fuentes=[fuente_id])[0].bloque_id)
    assert c["version"].texto_al == date(2008, 6, 25)  # el original vale a su publicación
    with pytest.raises(ErrorNormativa, match="catálogo"):
        n.traer(1)
    with pytest.raises(ErrorNormativa, match="404"):
        n.traer(395521)
    sin_cuerpo = _normativa(catalogo, {"/normativa/nacional/360760/texto": "<html><body>Nada</body></html>"}, [])
    with pytest.raises(ErrorNormativa, match="no devolvió el texto"):
        sin_cuerpo.traer(360760)


def test_redireccion_a_otro_sitio_se_rechaza(catalogo):
    def responder(request):
        if request.url.host == "www.argentina.gob.ar":
            return httpx.Response(302, headers={"Location": "https://otro.example.com/x"})
        return httpx.Response(200, text=PAGINA)

    n = Normativa(catalogo.publica, Corpus(catalogo.publica), cliente=httpx.Client(transport=httpx.MockTransport(responder)),
                  pausa=0)
    with pytest.raises(ErrorNormativa, match="otro dominio"):
        n.traer(25552)


def test_cuerpo_y_citas():
    assert cuerpo(PAGINA.encode()).startswith("<p><strong>LEY N° 20.744")
    assert cuerpo(b"<div class='infoleg-norma-body'>corto</div>") is None
    assert _citada("Ley", "27802", "segun Ley N° 27.802 B.O.") and _citada("Ley", "27802", "ley 27802.")
    assert not _citada("Ley", "2780", "Ley 27.802")
    assert _citada("Decreto", "70", "DNU 70/2023") and not _citada("Decreto", "70", "artículo 70 bis")


def test_el_investigador_ubica_trae_y_cita_una_ley(catalogo, router, presupuesto, abogada):
    import json

    from app.compuertas import BUSQUEDAS_OBLIGATORIAS
    from app.ia import IASimulada, usar
    from app.investigacion import Investigador

    resultados = lambda m: [json.loads(b["content"]) for b in m[-1]["content"] if not b.get("is_error")]  # noqa: E731
    cita = "Las personas desde los dieciocho (18) años pueden celebrar contrato de trabajo."

    def traer(m):
        assert resultados(m)[0][0]["infoleg_id"] == 25552
        return usar(("traer_norma", {"infoleg_id": 25552, "texto": "capacidad dieciocho"}))

    def leer(m):
        bloque = resultados(m)[0][0]["bloque_id"]
        return usar(("leer", {"bloque_id": bloque}),
                    *[("buscar", {"texto": f"capacidad {b}", "motivo": b}) for b in BUSQUEDAS_OBLIGATORIAS])

    def concluir(m):
        lectura = resultados(m)[0]
        assert lectura["fuente"]["titulo"].startswith("Ley 20744") and lectura["vigencia"]["estado"] == "posible_cambio"
        return usar(("concluir", {"afirmaciones": [{
            "id": "a1", "tipo": "conclusion", "etiqueta": "norma", "seccion": "general",
            "texto": cita, "texto_hablado": "",  # el verificador simulado solo confirma copias literales
            "citas": [{"bloque_id": lectura["bloques"][0]["id"], "texto": cita}]}], "pendientes": []}))

    ia = IASimulada({"investigar": [usar(("buscar_norma", {"texto": "ley de contrato de trabajo"})), traer, leer, concluir]})
    pedidos, eventos = [], []
    n = _normativa(catalogo, {"/normativa/nacional/25552/actualizacion": PAGINA}, pedidos)
    corpus = Corpus(catalogo.publica)
    inv = Investigador(corpus=corpus, buscador=BuscadorFTS5(catalogo.publica), router=router, presupuesto=presupuesto,
                       ia=ia, normativa=n)
    r = inv.ejecutar("i1", abogada, {"texto": "¿Desde qué edad se puede trabajar?", "modo": "investigar"},
                     lambda tipo, datos: eventos.append((tipo, datos)))
    assert len(pedidos) == 1
    assert ("trayendo", {"infoleg_id": 25552, "norma": "Ley 20744: Ley de contrato de trabajo"}) in eventos
    assert [a["estado"] for a in r["afirmaciones"]] == ["aprobada"], r["afirmaciones"]


def test_sin_normativa_no_se_ofrecen_las_herramientas(catalogo, router, presupuesto, abogada):
    from app.ia import IASimulada, investigador_simulado
    from app.investigacion import Investigador

    vistas = []

    def mirar(m, herramientas=None):
        return investigador_simulado(m)

    ia = IASimulada()
    original = ia.llamar

    def llamar(funcion, **k):
        vistas.append([h["name"] for h in k.get("herramientas") or []])
        return original(funcion, **k)

    ia.llamar = llamar
    inv = Investigador(corpus=Corpus(catalogo.publica), buscador=BuscadorFTS5(catalogo.publica), router=router,
                       presupuesto=presupuesto, ia=ia)
    inv.ejecutar("i2", abogada, {"texto": "¿Desde qué edad se puede trabajar?", "modo": "investigar"}, lambda *a: None)
    assert vistas[0] == ["buscar", "leer", "concluir"]
