
import pytest
from fastapi.testclient import TestClient

from app.config import RAIZ, Config
from app.fuentes import Sitios
from app.auth import Acceso
from app.main import crear_app
from app.presupuesto import Presupuesto
from app.router_modelos import Router
from tests.conftest import CLAVE

ORIGEN = {"Origin": "http://localhost:5173"}
LEY = "LEY DE PRUEBA\nARTÍCULO 1.- La indemnización se calcula según esta ley de prueba.\n".encode()


@pytest.fixture
def app(tmp_path):
    return nueva_app(tmp_path)


def nueva_app(tmp_path, **config):
    a = crear_app(Config(_env_file=None, clave_db="ab" * 32, datos=tmp_path, cookie_segura=False, **config))
    acceso = Acceso(a.state.bases.privada)
    u = acceso.crear_usuario(usuario="abogada", nombre="Abogada", rol="abogada", clave=CLAVE)
    acceso.crear_usuario(usuario="admin", nombre="Admin", rol="admin", clave=CLAVE, estudio_id=u.estudio_id)
    Presupuesto(a.state.bases.privada, Router(RAIZ / "config" / "modelos.yaml")).crear_bolsas(u.estudio_id)
    return a


def cliente(app, rol=None):
    c = TestClient(app, headers=ORIGEN)
    if rol:
        r = c.post("/api/entrar", json={"usuario": rol, "clave": CLAVE})
        assert r.status_code == 200, r.text
    return c


def subir(c, contenido=LEY, **datos):
    base = {"tipo": "norma", "titulo": "Ley de Prueba", "jurisdiccion": "nacional"}
    return c.post("/api/fuentes", data=base | datos, files={"archivo": ("ley.txt", contenido)})


def test_todo_exige_sesion(app):
    c = cliente(app)
    libres = {"/api/salud", "/api/entrar"}
    vistas = 0
    for r in app.routes:
        if r.path in libres:
            continue
        for m in r.methods - {"HEAD"}:
            ruta = r.path.replace("{bloque_id}", "1").replace("{version_id}", "x").replace("{trabajo_id}", "x")
            assert c.request(m, ruta).status_code == 401, ruta
            vistas += 1
    assert vistas >= 10


def test_cookie_y_cabeceras(app):
    c = cliente(app, "abogada")
    assert c.get("/api/yo").json() == {"nombre": "Abogada", "rol": "abogada", "entorno": "demo", "ia": "simulado",
                                       "voz": "simulado", "transcripcion": "simulado"}
    r = c.get("/api/salud")
    assert "default-src 'none'" in r.headers["content-security-policy"] and r.headers["cache-control"] == "no-store"
    c.post("/api/salir")
    assert c.get("/api/yo").status_code == 401


def test_origen_tamano_y_codigo(app):
    c = cliente(app, "abogada")
    assert c.post("/api/salir", headers={"Origin": "https://ajeno.test"}).status_code == 403
    assert TestClient(app).post("/api/entrar", json={}).status_code == 403  # sin origen
    assert subir(c, b"x" * (17 * 1024 * 1024)).status_code == 413
    r = c.post("/api/entrar", json={"usuario": "abogada", "clave": CLAVE, "codigo": "123456"})
    assert r.status_code == 422  # campos de más
    assert c.post("/api/entrar", json={"usuario": " Abogada ", "clave": CLAVE}).status_code == 200
    assert c.post("/api/entrar", json={"usuario": "abogada", "clave": "otra"}).status_code == 401


def test_consumo_solo_admin(app):
    assert cliente(app, "abogada").get("/api/admin/consumo").status_code == 403
    assert {b["bolsa"] for b in cliente(app, "admin").get("/api/admin/consumo").json()} == {"interna", "abogada", "voz"}
    assert cliente(app, "abogada").get("/api/admin/precios").status_code == 403
    p = cliente(app, "admin").get("/api/admin/precios").json()
    assert p["modelos"]["claude-opus-5-5"][0]["salida"] == 20.0 and p["funciones"]["investigar"] == "claude-opus-5-5"


def test_cargar_buscar_y_abrir(app):
    c = cliente(app, "abogada")
    r = subir(c, url="https://servicios.infoleg.gob.ar/x", texto_al="2026-01-01")
    assert r.status_code == 201 and r.json()["oficial"] is True
    h = c.post("/api/fuentes/buscar", json={"texto": "indemnización"}).json()
    d = c.get(f"/api/fuentes/bloques/{h[0]['bloque_id']}").json()
    assert d["pasaje"]["texto"].startswith("ARTÍCULO 1.-") and d["copia"]["texto_al"] == "2026-01-01"
    assert d["vigencia"]["estado"] == "no_verificable" and d["fuente"]["sitio"] == "InfoLEG"
    a = c.get(f"/api/fuentes/copias/{d['copia']['id']}/archivo")
    assert a.content == LEY and a.headers["content-type"].startswith("text/plain")
    b = c.get("/api/fuentes").json()
    f = b["fuentes"][0]
    assert len(b["fuentes"]) == 1 and f["oficial"] and f["texto_al"] == "2026-01-01" and f["pasajes"] >= 1
    assert c.get(f"/api/fuentes/bloques/{f['primer_bloque']}").status_code == 200


def test_rechazos_de_carga(app):
    c = cliente(app, "abogada")
    assert subir(c, tipo="expediente").status_code == 422
    assert subir(c, tipo="fallo").status_code == 422  # falta tribunal, fecha y carátula
    assert subir(c, url="javascript:alert(1)").status_code == 422
    assert subir(c).json()["oficial"] is False
    assert subir(c, LEY + b"otra doctrina", tipo="doctrina", url="https://saij.gob.ar/x").json()["oficial"] is False


def test_clasificar_fallo(app):
    c = cliente(app, "abogada")
    r = subir(c, "Fallo de prueba. Se hace lugar al recurso interpuesto por la parte actora.".encode(), tipo="fallo",
              fecha="2020-05-08", tribunal="Tribunal de Prueba", caratula="Pérez c/ Gómez")
    assert r.status_code == 201
    b = c.post("/api/fuentes/buscar", json={"texto": "recurso"}).json()[0]["bloque_id"]
    assert c.post(f"/api/fuentes/bloques/{b}/rol", json={"rol": "decision"}).status_code == 200
    assert c.get(f"/api/fuentes/bloques/{b}").json()["pasaje"]["rol"] == "decision"
    assert c.post(f"/api/fuentes/bloques/{b}/rol", json={"rol": "inventado"}).status_code == 422
    assert c.post("/api/fuentes/bloques/999/rol", json={"rol": "decision"}).status_code == 404


@pytest.mark.parametrize("url, ok", [
    ("https://servicios.infoleg.gob.ar/a", True), ("https://infoleg.gob.ar", True),
    ("https://infoleg.gob.ar.ajeno.com/a", False), ("https://falsoinfoleg.gob.ar/a", False),
    ("https://infoleg.gob.ar@ajeno.com/", False), ("ftp://infoleg.gob.ar", False), (None, False), ("http://[", False),
])
def test_dominio_oficial(url, ok):
    assert (Sitios(RAIZ / "config" / "fuentes.yaml").de(url) is not None) is ok


def test_investigacion_de_punta_a_punta(app):
    from app.busqueda import BuscadorFTS5
    from app.cola import Cola
    from app.corpus import Corpus
    from app.ia import IASimulada
    from app.investigacion import Investigador
    from app.trabajador import Trabajador

    c = cliente(app, "abogada")
    subir(c, url="https://servicios.infoleg.gob.ar/x")
    pedido = {"texto": "¿Cómo se calcula la indemnización?", "clave": "pedido-0001"}
    r = c.post("/api/investigaciones", json=pedido)
    assert r.status_code == 202
    id_ = r.json()["id"]
    assert c.post("/api/investigaciones", json=pedido).json()["id"] == id_  # reenviar no duplica
    assert c.post("/api/investigaciones", json=pedido | {"modo": "investigar_intermedio"}).status_code == 422
    assert c.post("/api/investigaciones", json=pedido | {"clave": "x"}).status_code == 422
    lista = c.get("/api/investigaciones").json()
    assert [(x["id"], x["estado"]) for x in lista] == [(id_, "pendiente")]

    bases = app.state.bases
    router = Router(RAIZ / "config" / "modelos.yaml")
    investigador = Investigador(corpus=Corpus(bases.publica), buscador=BuscadorFTS5(bases.publica), router=router,
                                presupuesto=Presupuesto(bases.privada, router), ia=IASimulada())
    assert Trabajador(bases, Cola(bases.privada), investigador, "w1").procesar_uno()
    d = c.get(f"/api/trabajos/{id_}").json()
    assert d["estado"] == "completado" and d["error"] is None
    assert any(b["clase"] == "conclusion" for b in d["resultado"]["respuesta"])
    assert cliente(app, "admin").get(f"/api/trabajos/{id_}").status_code == 200  # mismo estudio


def test_ia_real_sin_clave(tmp_path):
    pedido = {"texto": "Una consulta cualquiera", "clave": "pedido-0001"}
    c = cliente(nueva_app(tmp_path / "a", modo_ia="real"), "abogada")
    assert c.post("/api/investigaciones", json=pedido).status_code == 503
    c = cliente(nueva_app(tmp_path / "b", modo_ia="real", ANTHROPIC_API_KEY="clave-de-prueba"), "abogada")
    assert c.post("/api/investigaciones", json=pedido).status_code == 202


def test_expedientes_por_api(app):
    c = cliente(app, "abogada")
    e = c.post("/api/expedientes", json={"caratula": "Gómez c/ Empresa Ficticia s/ despido"}).json()
    carta = "Carta documento de prueba: la trabajadora fue notificada del despido.".encode()
    r = c.post(f"/api/expedientes/{e['id']}/documentos", files={"archivo": ("carta.txt", carta)})
    assert r.status_code == 201 and r.json()["nuevo"]
    assert c.post(f"/api/expedientes/{e['id']}/notas", json={"texto": "Llamar a la clienta."}).status_code == 201
    v = c.post("/api/agenda", json={"titulo": "Audiencia de conciliación", "fecha": "2026-12-15",
                                    "tipo": "audiencia", "expediente_id": e["id"]}).json()
    d = c.get(f"/api/expedientes/{e['id']}").json()
    assert d["documentos"][0]["nombre"] == "carta.txt" and d["notas"][0]["texto"] == "Llamar a la clienta."
    assert c.get("/api/agenda").json()[0]["caratula"] == e["caratula"]
    assert c.post(f"/api/agenda/{v['id']}/hecho", json={"hecho": True}).status_code == 200
    assert c.get("/api/agenda").json() == []
    archivo = c.get(f"/api/expedientes/documentos/{d['documentos'][0]['id']}/archivo")
    assert archivo.content == carta and archivo.headers["content-disposition"] == "attachment"
    assert c.patch(f"/api/expedientes/{e['id']}", json={"estado": "archivado"}).status_code == 200

    # Otro estudio no ve nada ni puede investigar sobre ese expediente.
    from app.auth import Acceso as _Acceso
    _Acceso(app.state.bases.privada).crear_usuario(usuario="otro", nombre="Otro", rol="admin", clave=CLAVE)
    otro = TestClient(app, headers=ORIGEN)
    assert otro.post("/api/entrar", json={"usuario": "otro", "clave": CLAVE}).status_code == 200
    assert otro.get(f"/api/expedientes/{e['id']}").status_code == 404
    assert otro.get("/api/expedientes").json() == []
    assert otro.post("/api/investigaciones", json={"texto": "Una consulta cualquiera", "clave": "pedido-0002",
                                                   "expediente_id": e["id"]}).status_code == 404


def test_voz_por_api(app):
    from app.cola import Cola
    from app.voz import TranscriptorSimulado, Transcripciones, VozSimulada
    from app.expedientes import Expedientes
    from app.trabajador import Trabajador

    c = cliente(app, "abogada")
    bases = app.state.bases
    cola = Cola(bases.privada)
    with bases.privada.lectura() as s:
        from sqlalchemy import select as _select
        from app.modelos_privados import Usuario as _Usuario
        u = s.scalar(_select(_Usuario).where(_Usuario.rol == "abogada"))
    t = cola.encolar(estudio_id=u.estudio_id, usuario_id=u.id, tipo="investigacion", clave="k-voz", datos={})
    assert c.post(f"/api/investigaciones/{t.id}/voz").status_code == 409  # todavía no terminó
    cola.tomar("w1", ["investigacion"])
    cola.terminar(t.id, "w1", resultado={"respuesta": [{"clase": "conclusion", "texto": "Una respuesta aprobada."}],
                                         "afirmaciones": []})
    r = c.post(f"/api/investigaciones/{t.id}/voz")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"

    e = c.post("/api/expedientes", json={"caratula": "Gómez c/ Empresa Ficticia"}).json()
    audio = VozSimulada().sintetizar("x" * 30)[0]
    assert c.post(f"/api/expedientes/{e['id']}/grabaciones", files={"archivo": ("x.txt", b"no es audio")}).status_code == 422
    g = c.post(f"/api/expedientes/{e['id']}/grabaciones", files={"archivo": ("entrevista.wav", audio)}).json()
    assert c.get(f"/api/expedientes/{e['id']}").json()["grabaciones"][0]["trabajo"]["estado"] == "pendiente"
    transcripciones = Transcripciones(bases.privada, Expedientes(bases.privada), TranscriptorSimulado())
    assert Trabajador(bases, cola, None, "w2", transcripciones).procesar_uno()
    d = c.get(f"/api/expedientes/{e['id']}").json()
    assert d["grabaciones"][0]["documento_id"] == d["documentos"][0]["id"]
    assert c.get(f"/api/expedientes/grabaciones/{g['grabacion']}/audio").content == audio


def test_voz_real_sin_claves(tmp_path):
    c = cliente(nueva_app(tmp_path, modo_voz="real"), "abogada")
    assert c.post("/api/investigaciones/x/voz").status_code == 503


def test_archivos_conversacion_y_dictado_por_api(app):
    from tests.test_archivos import JPG, zip_whatsapp
    from app.voz import VozSimulada

    c = cliente(app, "abogada")
    e = c.post("/api/expedientes", json={"caratula": "Gómez c/ Pérez s/ despido"}).json()
    r = c.post(f"/api/expedientes/{e['id']}/archivos",
               files=[("archivos", ("chat.zip", zip_whatsapp())), ("archivos", ("foto.jpg", JPG + b"otra")),
                      ("archivos", ("raro.exe", b"MZ\x00\x00"))])
    assert r.status_code == 201, r.text
    r = r.json()
    assert len(r["grabaciones"]) == 1 and len(r["para_leer"]) == 1 and any("raro.exe" in a for a in r["avisos"])
    d = c.get(f"/api/expedientes/{e['id']}").json()
    chat = next(x for x in d["documentos"] if x["formato"] == "whatsapp")
    foto_chat = next(x for x in d["documentos"] if x["nombre"].startswith("IMG-"))
    foto = next(x for x in d["documentos"] if x["nombre"] == "foto.jpg")
    assert foto["lectura"]["estado"] == "pendiente" and foto_chat["lectura"] is None
    assert c.post(f"/api/expedientes/documentos/{foto_chat['id']}/leer").status_code == 202
    assert c.post(f"/api/expedientes/documentos/{chat['id']}/leer").status_code == 422
    imagen = c.get(f"/api/expedientes/documentos/{foto['id']}/archivo")
    assert imagen.headers["content-type"] == "image/jpeg"
    m = c.get(f"/api/expedientes/documentos/{chat['id']}/mensajes?autor=María Gómez").json()
    assert m["total"] == 3 and len(m["participantes"]) == 2

    conv = c.post("/api/conversaciones", json={"expediente_id": e["id"], "titulo": "Despido"}).json()
    p = c.post(f"/api/conversaciones/{conv['id']}/preguntas", json={"texto": "¿Qué le dijeron?", "clave": "pregunta-1"})
    assert p.status_code == 202
    v = c.get(f"/api/conversaciones/{conv['id']}").json()
    assert v["turnos"][0]["pregunta"] == "¿Qué le dijeron?" and v["turnos"][0]["estado"] == "pendiente"
    assert [x["id"] for x in c.get(f"/api/conversaciones?expediente_id={e['id']}").json()] == [conv["id"]]
    assert c.post("/api/investigaciones", json={"texto": "Analizá el caso completo", "clave": "analisis-1",
                                               "modo": "analizar"}).status_code == 422  # sin expediente

    # Un chat sin caso se puede pasar a un caso (y sacar); analizar solo se puede con caso.
    suelto = c.post("/api/conversaciones", json={}).json()
    sin = c.post(f"/api/conversaciones/{suelto['id']}/preguntas",
                 json={"texto": "Analizá el caso completo", "clave": "analisis-2", "modo": "analizar"})
    assert sin.status_code == 422 and "caso" in sin.json()["detail"]
    assert c.patch(f"/api/conversaciones/{suelto['id']}", json={"expediente_id": "no-existe"}).status_code == 404
    assert c.patch(f"/api/conversaciones/{suelto['id']}", json={"expediente_id": e["id"]}).status_code == 200
    assert c.get(f"/api/conversaciones/{suelto['id']}").json()["conversacion"]["expediente_id"] == e["id"]
    con = c.post(f"/api/conversaciones/{suelto['id']}/preguntas",
                 json={"texto": "Analizá el caso completo", "clave": "analisis-3", "modo": "analizar"})
    assert con.status_code == 202
    assert c.post(f"/api/conversaciones/{suelto['id']}/preguntas",
                  json={"texto": "hola", "clave": "modo-raro-1", "modo": "otro"}).status_code == 422
    assert c.patch(f"/api/conversaciones/{suelto['id']}", json={"expediente_id": None}).status_code == 200
    assert c.get(f"/api/conversaciones/{suelto['id']}").json()["conversacion"]["expediente_id"] is None

    audio = VozSimulada().sintetizar("x" * 20)[0]
    assert c.post("/api/voz/dictado", files={"archivo": ("pregunta.wav", audio)}).status_code == 202
    assert c.post("/api/voz/dictado", files={"archivo": ("x.txt", b"no es audio")}).status_code == 422
    # Un admin del mismo estudio ve la conversación; otro estudio no (ver test_expedientes_por_api).
    assert cliente(app, "admin").get(f"/api/conversaciones/{conv['id']}").status_code == 200


def test_renombrar_nombrar_y_eliminar_por_api(app):
    c = cliente(app, "abogada")
    e = c.post("/api/expedientes", json={}).json()
    assert e["caratula"] == "Caso nuevo"
    assert c.patch(f"/api/expedientes/{e['id']}", json={"caratula": "Méndez c/ Ficticia"}).status_code == 200
    assert c.get(f"/api/expedientes/{e['id']}").json()["expediente"]["caratula"] == "Méndez c/ Ficticia"
    assert c.post(f"/api/expedientes/{e['id']}/nombrar").status_code == 202
    chat = c.post("/api/conversaciones", json={}).json()
    assert chat["titulo"] == "Chat nuevo" and chat["expediente_id"] is None
    c.post(f"/api/conversaciones/{chat['id']}/preguntas", json={"texto": "¿Cuál es el plazo?", "clave": "pregunta-1"})
    assert c.post(f"/api/conversaciones/{chat['id']}/preguntas", json={"texto": "hola", "clave": "pregunta-2"}).status_code == 202
    assert c.post(f"/api/conversaciones/{chat['id']}/preguntas", json={"texto": "   ", "clave": "pregunta-3"}).status_code == 422
    trabajos = c.get("/api/conversaciones").json()
    assert [x["id"] for x in trabajos] == [chat["id"]]
    assert c.patch(f"/api/conversaciones/{chat['id']}", json={"titulo": "Plazos"}).status_code == 200
    assert c.post(f"/api/conversaciones/{chat['id']}/nombrar").status_code == 202
    assert c.delete(f"/api/conversaciones/{chat['id']}").status_code == 200
    assert c.get(f"/api/conversaciones/{chat['id']}").status_code == 404
    assert c.delete(f"/api/expedientes/{e['id']}").status_code == 200
    assert c.get(f"/api/expedientes/{e['id']}").status_code == 404
    assert c.delete(f"/api/expedientes/{e['id']}").status_code == 404


def test_voz_directa_sin_cola_y_avisos_acotados(app):
    from app.voz import VozSimulada
    from app.cola import Cola
    c = cliente(app, "abogada")
    assert c.post("/api/voz/preparar").status_code == 200
    ruta = "/api/voz/turno"
    assert c.post(ruta, files={"archivo": ("invalido", b"x")}).status_code == 422
    audio = VozSimulada().sintetizar("hola")[0]
    r = c.post(ruta, files={"archivo": ("hola.wav", audio)})
    assert r.status_code == 200 and r.json()["simulado"] and "[00:" not in r.json()["texto"]
    assert c.post("/api/voz/aviso/ajá").content.startswith(b"RIFF")
    assert c.post("/api/voz/aviso/inventado").status_code == 404
    chat = c.post("/api/conversaciones", json={}).json()
    url = f"/api/conversaciones/{chat['id']}/preguntas"
    datos = {"texto": "Hola, ¿me escuchás?", "clave": "saludo-rapido"}
    resp = c.post(url, json=datos).json()
    assert resp["estado"] == "completado"
    assert c.post(url, json=datos).json() == resp
    turnos = c.get(f"/api/conversaciones/{chat['id']}").json()["turnos"]
    assert len(turnos) == 1 and turnos[0]["resultado"]["modo"] == "charla"
    assert "te escucho" in turnos[0]["resultado"]["respuesta"][0]["texto"]
    assert Cola(app.state.bases.privada).tomar("prueba", ["dictado", "investigacion", "nombrar"]) is None
