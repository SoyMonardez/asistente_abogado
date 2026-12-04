"""API. Todo exige sesión, salvo entrar y la comprobación de salud."""
from dataclasses import asdict
from datetime import date
from uuid import uuid4
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.formparsers import MultiPartParser

from .afinado import Afinador
from .archivos import MAX_DICTADO, IMAGENES, Archivos, Dictados, formato_imagen
from .auditoria import auditar
from .auth import Acceso, AccesoDenegado
from .busqueda import BuscadorFTS5
from .cola import Cola
from .config import Config, obtener_config
from .conversaciones import Conversaciones
from .corpus import Corpus, DatosFuente
from .db import Bases
from .expedientes import Expedientes
from .fuentes import Sitios
from .ia import ErrorIA, crear_ia
from .migraciones import migrar
from .modelos_privados import Usuario
from .nombres import CHAT_NUEVO, PROYECTO_NUEVO, SIN_NOMBRE
from .presupuesto import Presupuesto, SinSaldo
from .router_modelos import FuncionDeshabilitada, Router
from .voz import AVISOS, DictadoDirecto, ErrorTranscripcion, formato_audio, TIPOS_AUDIO, ErrorVoz, Lectura, Transcripciones, crear_voz

MAX_CUERPO = 16 * 1024 * 1024
# Los archivos de un expediente pueden ser grandes (un zip de WhatsApp con fotos y audios).
MAX_ARCHIVOS = 100 * 1024 * 1024
COOKIE = "sesion"
# Los archivos subidos se leen en memoria: nunca pasan sin cifrar por la carpeta temporal.
MultiPartParser.spool_max_size = MAX_ARCHIVOS + 1
CABECERAS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
}


class Filtro:
    """Tamaño máximo, origen permitido en pedidos que modifican y cabeceras de seguridad."""

    def __init__(self, app, origenes: list[str]):
        self.app, self.origenes = app, set(origenes)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        pedido = Request(scope)

        async def enviar(m):
            if m["type"] == "http.response.start":
                m["headers"] = [*m["headers"], *((k.lower().encode(), v.encode()) for k, v in CABECERAS.items())]
            await send(m)

        async def rechazar(codigo: int, detalle: str):
            await JSONResponse({"detail": detalle}, codigo)(scope, receive, enviar)

        if scope["method"] not in {"GET", "HEAD"}:
            if pedido.headers.get("origin") not in self.origenes:
                return await rechazar(403, "Origen no permitido")
            largo = pedido.headers.get("content-length", "")
            if pedido.headers.get("transfer-encoding") or (largo and not largo.isdigit()):
                return await rechazar(411, "Falta el tamaño del pedido")
            tope = MAX_ARCHIVOS if scope["path"].endswith("/archivos") else MAX_CUERPO
            if int(largo or 0) > tope:
                return await rechazar(413, "El archivo es demasiado grande")
        await self.app(scope, receive, enviar)


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")
    usuario: str = Field(max_length=200)
    clave: str = Field(max_length=200)


class Rol(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rol: Literal["decision", "disidencia", "argumento_parte", "sin_clasificar"]


def crear_app(config: Config | None = None) -> FastAPI:
    config = config or obtener_config()
    bases = Bases(config.carpeta, config.clave_db.get_secret_value())
    migrar(bases)
    acceso = Acceso(bases.privada, config.sesion_horas)
    corpus, buscador, cola = Corpus(bases.publica), BuscadorFTS5(bases.publica), Cola(bases.privada)
    router = Router(config.config_dir / "modelos.yaml")
    presupuesto = Presupuesto(bases.privada, router)
    sitios = Sitios(config.config_dir / "fuentes.yaml")
    expedientes = Expedientes(bases.privada)
    transcripciones = Transcripciones(bases.privada, expedientes)
    archivos = Archivos(expedientes, transcripciones)
    dictados = Dictados(bases.privada)
    directo = DictadoDirecto(config.modo_transcripcion, config.modelo_conversacion)
    conversaciones = Conversaciones(bases.privada, cola)
    try:
        voz = crear_voz(config.modo_voz, config.clave("elevenlabs_api_key"), config.voz_id, router.catalogo.voz)
        lectura = Lectura(bases.privada, presupuesto, router.catalogo.voz, voz)
    except ErrorVoz:
        lectura = None  # hasta que se carguen las claves, la lectura responde 503
    try:
        afinador = Afinador(router, presupuesto, crear_ia(config.modo_ia, router, config.clave("anthropic_api_key")))
    except ErrorIA:
        afinador = None  # sin clave de la IA el dictado queda literal

    app = FastAPI(title="Asistente legal", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bases = bases
    app.add_middleware(Filtro, origenes=config.origenes)

    def usuario(request: Request) -> Usuario:
        u = acceso.usuario_de(request.cookies.get(COOKIE))
        if u is None:
            raise HTTPException(401, "Hay que iniciar sesión")
        return u

    def solo_admin(u: Annotated[Usuario, Depends(usuario)]) -> Usuario:
        if u.rol != "admin":
            raise HTTPException(403, "Sin permiso")
        return u

    Quien = Annotated[Usuario, Depends(usuario)]

    @app.get("/api/salud")
    def salud():
        return {"ok": True}

    @app.post("/api/entrar")
    def entrar(datos: Entrada, respuesta: Response):
        try:
            token = acceso.entrar(datos.usuario, datos.clave)
        except AccesoDenegado as e:
            raise HTTPException(401, str(e)) from None
        respuesta.set_cookie(COOKIE, token, max_age=config.sesion_horas * 3600, httponly=True,
                             secure=config.cookie_segura, samesite="strict", path="/api")
        return {"ok": True}

    @app.post("/api/salir")
    def salir(request: Request, respuesta: Response, _: Quien):
        acceso.salir(request.cookies[COOKIE])
        respuesta.delete_cookie(COOKIE, path="/api")
        return {"ok": True}

    @app.get("/api/yo")
    def yo(u: Quien):
        return {"nombre": u.nombre, "rol": u.rol, "entorno": config.entorno, "ia": config.modo_ia,
                "voz": config.modo_voz, "transcripcion": config.modo_transcripcion}

    # POST y no GET: lo que busca la abogada no debe quedar en direcciones ni registros.
    class Consulta(BaseModel):
        model_config = ConfigDict(extra="forbid")
        texto: str = Field(min_length=2, max_length=500)
        jurisdicciones: list[str] = Field(default=["nacional", "san_juan"], max_length=10)
        tipos: list[str] = Field(default=[], max_length=5)

    @app.get("/api/fuentes")
    def biblioteca(_: Quien):
        """Qué normas, fallos y doctrina tiene cargados la biblioteca (lo que el asistente puede leer y citar)."""
        return corpus.listar()

    @app.post("/api/fuentes/buscar")
    def buscar(c: Consulta, _: Quien):
        return [asdict(r) for r in buscador.buscar(c.texto, jurisdicciones=c.jurisdicciones, tipos=c.tipos)]

    @app.get("/api/fuentes/bloques/{bloque_id}")
    def bloque(bloque_id: int, _: Quien):
        c = corpus.contexto(bloque_id)
        if c is None:
            raise HTTPException(404, "No existe ese pasaje")
        f, v, b = c["fuente"], c["version"], c["bloque"]
        sitio = sitios.de(f.url)
        partes = lambda bs: [{"id": x.id, "articulo": x.articulo, "pagina": x.pagina, "texto": x.texto} for x in bs]  # noqa: E731
        return {
            "pasaje": {"id": b.id, "articulo": b.articulo, "pagina": b.pagina, "texto": b.texto, "rol": b.rol},
            "articulo": partes(c["articulo"]), "antes": partes(c["antes"]), "despues": partes(c["despues"]),
            "fuente": {"titulo": f.titulo, "numero": f.numero, "tipo": f.tipo, "jurisdiccion": f.jurisdiccion,
                       "primaria": f.primaria, "oficial": f.oficial, "sitio": sitio.nombre if sitio else None,
                       "url": f.url, "fecha": f.fecha, "tribunal": f.tribunal, "caratula": f.caratula},
            "copia": {"id": v.id, "formato": v.formato, "consultada_en": v.consultada_en, "texto_al": v.texto_al,
                      "metodo": v.metodo, "avisos": v.avisos},
            "vigencia": asdict(c["vigencia"]),
        }

    @app.get("/api/fuentes/copias/{version_id}/archivo")
    def archivo(version_id: str, _: Quien):
        a = corpus.archivo(version_id)
        if a is None:
            raise HTTPException(404, "No existe esa copia")
        # Un HTML ajeno jamás se entrega como página: se descarga como texto.
        tipo = "application/pdf" if a[0] == "pdf" else "text/plain; charset=utf-8"
        return Response(a[1], media_type=tipo, headers={"Content-Disposition": "attachment"})

    @app.post("/api/fuentes/bloques/{bloque_id}/rol")
    def clasificar(bloque_id: int, datos: Rol, u: Quien):
        if not corpus.clasificar(bloque_id, datos.rol):
            raise HTTPException(404, "No existe ese pasaje de un fallo")
        with bases.privada.escritura() as s:
            auditar(s, "fallo_clasificado", estudio_id=u.estudio_id, usuario_id=u.id, objeto=str(bloque_id),
                    detalle={"rol": datos.rol})
        return {"ok": True}

    @app.post("/api/fuentes", status_code=201)
    def agregar(u: Quien, archivo: Annotated[UploadFile, File()],
                tipo: Annotated[Literal["norma", "fallo", "doctrina"], Form()],
                titulo: Annotated[str, Form(min_length=3, max_length=400)],
                jurisdiccion: Annotated[str, Form(pattern=r"^[a-z_]{3,40}$")],
                url: Annotated[str | None, Form(max_length=800)] = None,
                numero: Annotated[str | None, Form(max_length=40)] = None,
                fecha: Annotated[date | None, Form()] = None,
                texto_al: Annotated[date | None, Form()] = None,
                tribunal: Annotated[str | None, Form(max_length=200)] = None,
                caratula: Annotated[str | None, Form(max_length=400)] = None,
                infoleg_id: Annotated[int | None, Form()] = None,
                fuente_id: Annotated[str | None, Form(max_length=32)] = None):
        sitio = sitios.de(url)
        if url and not url.startswith(("https://", "http://")):
            raise HTTPException(422, "El enlace no es válido")
        datos = DatosFuente(tipo, titulo, jurisdiccion, numero=numero, url=url, fecha=fecha, tribunal=tribunal,
                            caratula=caratula, infoleg_id=infoleg_id, oficial=sitio is not None and tipo != "doctrina")
        try:
            version, nueva = corpus.agregar(datos, archivo.file.read(), fuente_id=fuente_id, texto_al=texto_al)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        with bases.privada.escritura() as s:
            auditar(s, "fuente_cargada", estudio_id=u.estudio_id, usuario_id=u.id, objeto=version,
                    detalle={"nueva": nueva, "oficial": datos.oficial})
        return {"copia": version, "nueva": nueva, "oficial": datos.oficial}

    class Pedido(BaseModel):
        model_config = ConfigDict(extra="forbid")
        texto: str = Field(min_length=10, max_length=4000)
        modo: Literal["investigar", "investigar_profundo", "analizar"] = "investigar"
        jurisdiccion: str = Field(default="san_juan", pattern=r"^[a-z_]{3,40}$")
        # La genera la pantalla por pedido: reenviar el mismo no duplica el trabajo ni el gasto.
        clave: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
        expediente_id: str | None = Field(default=None, max_length=32)

    @app.post("/api/investigaciones", status_code=202)
    def investigar(p: Pedido, u: Quien):
        if config.modo_ia == "real" and not config.anthropic_api_key:
            raise HTTPException(503, "Falta configurar la clave de la IA")
        try:
            router.funcion(p.modo)
        except FuncionDeshabilitada as e:
            raise HTTPException(409, str(e)) from None
        if p.expediente_id and expedientes.obtener(u.estudio_id, p.expediente_id) is None:
            raise HTTPException(404, "No existe ese expediente")
        if p.modo == "analizar" and not p.expediente_id:
            raise HTTPException(422, "El análisis necesita un expediente")
        t = cola.encolar(estudio_id=u.estudio_id, usuario_id=u.id, tipo="investigacion", clave=p.clave,
                         datos={"texto": p.texto, "modo": p.modo, "jurisdiccion": p.jurisdiccion,
                                "expediente_id": p.expediente_id})
        with bases.privada.escritura() as s:
            auditar(s, "investigacion_pedida", estudio_id=u.estudio_id, usuario_id=u.id, objeto=t.id,
                    detalle={"modo": p.modo})
        return {"id": t.id, "estado": t.estado}

    @app.get("/api/investigaciones")
    def investigaciones(u: Quien):
        return [{"id": t.id, "estado": t.estado, "modo": t.datos.get("modo"), "texto": t.datos.get("texto", "")[:200],
                 "expediente_id": t.datos.get("expediente_id"), "creado_en": t.creado_en,
                 "terminado_en": t.terminado_en} for t in cola.listar(u.estudio_id, "investigacion")]

    # --- expedientes (solo casos ficticios hasta la revisión de privacidad) ---
    def ficha(e) -> dict:
        return {"id": e.id, "caratula": e.caratula, "numero": e.numero, "fuero": e.fuero,
                "jurisdiccion": e.jurisdiccion, "estado": e.estado, "creado_en": e.creado_en}

    def evento(v, caratula: str | None = None) -> dict:
        return {"id": v.id, "titulo": v.titulo, "fecha": v.fecha, "tipo": v.tipo, "hecho": v.hecho,
                "expediente_id": v.expediente_id, "caratula": caratula}

    class NuevoExpediente(BaseModel):
        model_config = ConfigDict(extra="forbid")
        # Sin carátula, el proyecto arranca como "Proyecto nuevo" y la IA lo nombra cuando tenga contenido.
        caratula: str = Field(default=PROYECTO_NUEVO, min_length=3, max_length=400)
        numero: str | None = Field(default=None, max_length=60)
        fuero: str | None = Field(default=None, max_length=60)
        jurisdiccion: str = Field(default="san_juan", pattern=r"^[a-z_]{3,40}$")

    class CambioExpediente(BaseModel):
        model_config = ConfigDict(extra="forbid")
        estado: Literal["abierto", "archivado"] | None = None
        caratula: str | None = Field(default=None, min_length=3, max_length=400)

    class CambioConversacion(BaseModel):
        model_config = ConfigDict(extra="forbid")
        titulo: str | None = Field(default=None, min_length=1, max_length=200)
        # Pasar el chat a un caso (o sacarlo, con null). Desde ahí también busca en los archivos de ese caso.
        expediente_id: str | None = Field(default=None, max_length=32)

    def nombrar(u: Usuario, tipo: str, objeto_id: str, auto: bool = False):
        """La IA propone el nombre en el trabajador (pasa por el control de gasto). Devuelve el trabajo."""
        return cola.encolar(estudio_id=u.estudio_id, usuario_id=u.id, tipo="nombrar",
                            clave=f"nombrar-{objeto_id}-{uuid4().hex[:8]}", datos={"tipo": tipo, "id": objeto_id, "auto": auto})

    def ia_lista():
        if config.modo_ia == "real" and not config.anthropic_api_key:
            raise HTTPException(503, "Falta configurar la clave de la IA")

    class NuevaNota(BaseModel):
        model_config = ConfigDict(extra="forbid")
        texto: str = Field(min_length=1, max_length=5000)

    class NuevoVencimiento(BaseModel):
        model_config = ConfigDict(extra="forbid")
        titulo: str = Field(min_length=3, max_length=300)
        fecha: date
        tipo: Literal["vencimiento", "audiencia", "recordatorio"] = "vencimiento"
        expediente_id: str | None = Field(default=None, max_length=32)

    class Hecho(BaseModel):
        model_config = ConfigDict(extra="forbid")
        hecho: bool

    @app.get("/api/expedientes")
    def listar_expedientes(u: Quien):
        return [ficha(e) for e in expedientes.listar(u.estudio_id)]

    @app.post("/api/expedientes", status_code=201)
    def crear_expediente(d: NuevoExpediente, u: Quien):
        e = expedientes.crear(u.estudio_id, caratula=d.caratula, numero=d.numero, fuero=d.fuero,
                              jurisdiccion=d.jurisdiccion)
        with bases.privada.escritura() as s:
            auditar(s, "expediente_creado", estudio_id=u.estudio_id, usuario_id=u.id, objeto=e.id)
        return ficha(e)

    @app.get("/api/expedientes/{expediente_id}")
    def ver_expediente(expediente_id: str, u: Quien):
        d = expedientes.detalle(u.estudio_id, expediente_id)
        if d is None:
            raise HTTPException(404, "No existe ese expediente")
        for doc in d["documentos"]:
            # Fotos y escaneos sin texto: estado de su lectura con IA, si se pidió.
            t = cola.por_clave(u.estudio_id, f"lectura-{doc['id']}") if doc["bloques"] == 0 else None
            doc["lectura"] = t and {"id": t.id, "estado": t.estado, "error": t.error}
        grabaciones = []
        for g in transcripciones.listar(expediente_id):
            t = cola.por_clave(u.estudio_id, f"transcripcion-{g.id}")
            grabaciones.append({"id": g.id, "nombre": g.nombre, "formato": g.formato, "creada_en": g.creada_en,
                                "documento_id": g.documento_id,
                                "trabajo": t and {"id": t.id, "estado": t.estado, "error": t.error}})
        return {"expediente": ficha(d["expediente"]), "documentos": d["documentos"],
                "notas": [{"id": n.id, "texto": n.texto, "creada_en": n.creada_en} for n in d["notas"]],
                "agenda": [evento(v) for v in d["agenda"]], "grabaciones": grabaciones}

    @app.patch("/api/expedientes/{expediente_id}")
    def cambiar_expediente(expediente_id: str, d: CambioExpediente, u: Quien):
        if expedientes.obtener(u.estudio_id, expediente_id) is None:
            raise HTTPException(404, "No existe ese expediente")
        if d.estado:
            expedientes.cambiar_estado(u.estudio_id, expediente_id, d.estado)
        if d.caratula:
            expedientes.renombrar(u.estudio_id, expediente_id, d.caratula)
        return {"ok": True}

    @app.delete("/api/expedientes/{expediente_id}")
    def eliminar_expediente(expediente_id: str, u: Quien):
        if not expedientes.eliminar(u.estudio_id, expediente_id):
            raise HTTPException(404, "No existe ese expediente")
        with bases.privada.escritura() as s:
            auditar(s, "expediente_eliminado", estudio_id=u.estudio_id, usuario_id=u.id, objeto=expediente_id)
        return {"ok": True}

    @app.post("/api/expedientes/{expediente_id}/nombrar", status_code=202)
    def nombrar_expediente(expediente_id: str, u: Quien):
        ia_lista()
        if expedientes.obtener(u.estudio_id, expediente_id) is None:
            raise HTTPException(404, "No existe ese expediente")
        return {"trabajo": nombrar(u, "expediente", expediente_id).id}

    @app.post("/api/expedientes/{expediente_id}/documentos", status_code=201)
    def subir_documento(expediente_id: str, u: Quien, archivo: Annotated[UploadFile, File()],
                        nombre: Annotated[str | None, Form(max_length=200)] = None):
        try:
            r = expedientes.agregar_documento(u.estudio_id, expediente_id, nombre or archivo.filename or "Documento",
                                              archivo.file.read())
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        if r is None:
            raise HTTPException(404, "No existe ese expediente")
        with bases.privada.escritura() as s:
            auditar(s, "documento_cargado", estudio_id=u.estudio_id, usuario_id=u.id, objeto=r[0],
                    detalle={"nuevo": r[1]})
        return {"documento": r[0], "nuevo": r[1]}

    @app.get("/api/expedientes/documentos/{documento_id}/archivo")
    def archivo_documento(documento_id: str, u: Quien):
        r = expedientes.archivo(u.estudio_id, documento_id)
        if r is None:
            raise HTTPException(404, "No existe ese documento")
        tipo = {"pdf": "application/pdf", "imagen": IMAGENES.get(formato_imagen(r[1]) or "", "application/octet-stream"),
                "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}.get(
            r[0].formato, "text/plain; charset=utf-8")
        return Response(r[1], media_type=tipo, headers={"Content-Disposition": "attachment"})

    def encolar_pendientes(u: Usuario, r: dict) -> None:
        for g in r["grabaciones"]:
            cola.encolar(estudio_id=u.estudio_id, usuario_id=u.id, tipo="transcripcion", clave=f"transcripcion-{g}",
                         datos={"grabacion_id": g})
        for doc in r["para_leer"]:
            cola.encolar(estudio_id=u.estudio_id, usuario_id=u.id, tipo="lectura", clave=f"lectura-{doc}",
                         datos={"documento_id": doc})

    @app.post("/api/expedientes/{expediente_id}/archivos", status_code=201)
    def subir_archivos(expediente_id: str, u: Quien, archivos_: Annotated[list[UploadFile], File(alias="archivos")]):
        """Varios archivos a la vez: chats de WhatsApp (.txt o .zip), PDF, Word, texto, fotos y audios."""
        total = {"documentos": [], "grabaciones": [], "para_leer": [], "avisos": []}
        for a in archivos_[:50]:
            try:
                r = archivos.importar(u.estudio_id, expediente_id, a.filename or "Archivo", a.file.read())
            except ValueError as e:
                total["avisos"].append(f"{a.filename}: {e}")
                continue
            if r is None:
                raise HTTPException(404, "No existe ese expediente")
            for k in total:
                total[k] += r[k]
        encolar_pendientes(u, total)
        e = expedientes.obtener(u.estudio_id, expediente_id)
        if e and e.caratula in SIN_NOMBRE and any(x["nuevo"] for x in total["documentos"]):
            nombrar(u, "expediente", expediente_id, auto=True)
        with bases.privada.escritura() as s:
            auditar(s, "archivos_cargados", estudio_id=u.estudio_id, usuario_id=u.id, objeto=expediente_id,
                    detalle={"documentos": len(total["documentos"]), "grabaciones": len(total["grabaciones"])})
        return total

    @app.post("/api/expedientes/documentos/{documento_id}/leer", status_code=202)
    def leer_documento(documento_id: str, u: Quien):
        """Lectura con IA de una foto o un escaneo (las fotos de un chat se leen a pedido: cuestan)."""
        if config.modo_ia == "real" and not config.anthropic_api_key:
            raise HTTPException(503, "Falta configurar la clave de la IA")
        r = expedientes.archivo(u.estudio_id, documento_id)
        if r is None:
            raise HTTPException(404, "No existe ese documento")
        if r[0].formato not in {"imagen", "pdf"} or r[0].texto:
            raise HTTPException(422, "Solo se leen fotos y PDF escaneados")
        t = cola.encolar(estudio_id=u.estudio_id, usuario_id=u.id, tipo="lectura", clave=f"lectura-{documento_id}",
                         datos={"documento_id": documento_id})
        return {"trabajo": t.id, "estado": t.estado}

    @app.get("/api/expedientes/documentos/{documento_id}/mensajes")
    def mensajes(documento_id: str, u: Quien, buscar: str = "", autor: str = "", desde: int = 0, limite: int = 300):
        r = expedientes.mensajes(u.estudio_id, documento_id, buscar=buscar[:200], autor=autor[:120],
                                 desde=max(desde, 0), limite=limite)
        if r is None:
            raise HTTPException(404, "No existe ese documento")
        return r

    # --- conversación con el asistente ---
    class NuevaConversacion(BaseModel):
        model_config = ConfigDict(extra="forbid")
        expediente_id: str | None = Field(default=None, max_length=32)
        titulo: str = Field(default=CHAT_NUEVO, max_length=200)

    class Pregunta(BaseModel):
        model_config = ConfigDict(extra="forbid")
        texto: str = Field(min_length=1, max_length=4000, pattern=r"\S")  # alcanza con un "hola"
        clave: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
        # automatico: el asistente decide si charla, investiga o investiga a fondo. Normal y profunda fijan la
        # profundidad cuando investiga (un saludo igual se charla). analizar: el caso completo, solo con caso.
        modo: Literal["automatico", "investigar", "investigar_profundo", "analizar"] = "automatico"
        voz: bool = False  # dicha en la conversación por voz: la charla responde como se habla

    def ficha_conversacion(c) -> dict:
        return {"id": c.id, "titulo": c.titulo, "expediente_id": c.expediente_id, "creada_en": c.creada_en}

    @app.post("/api/conversaciones", status_code=201)
    def nueva_conversacion(d: NuevaConversacion, u: Quien):
        if d.expediente_id and expedientes.obtener(u.estudio_id, d.expediente_id) is None:
            raise HTTPException(404, "No existe ese expediente")
        return ficha_conversacion(conversaciones.crear(u, expediente_id=d.expediente_id, titulo=d.titulo))

    @app.get("/api/conversaciones")
    def listar_conversaciones(u: Quien, expediente_id: str | None = None):
        return [ficha_conversacion(c) for c in conversaciones.listar(u.estudio_id, expediente_id)]

    @app.get("/api/conversaciones/{conversacion_id}")
    def ver_conversacion(conversacion_id: str, u: Quien):
        c = conversaciones.obtener(u.estudio_id, conversacion_id)
        if c is None:
            raise HTTPException(404, "No existe esa conversación")
        return {"conversacion": ficha_conversacion(c),
                "turnos": [{"trabajo_id": t.id, "pregunta": t.datos["texto"], "estado": t.estado, "error": t.error,
                            "resultado": t.resultado, "creado_en": t.creado_en} for t in conversaciones.turnos(c.id)]}

    @app.patch("/api/conversaciones/{conversacion_id}")
    def renombrar_conversacion(conversacion_id: str, d: CambioConversacion, u: Quien):
        if conversaciones.obtener(u.estudio_id, conversacion_id) is None:
            raise HTTPException(404, "No existe esa conversación")
        if "expediente_id" in d.model_fields_set:
            if d.expediente_id and expedientes.obtener(u.estudio_id, d.expediente_id) is None:
                raise HTTPException(404, "No existe ese caso")
            conversaciones.mover(u.estudio_id, conversacion_id, d.expediente_id)
        if d.titulo:
            conversaciones.renombrar(u.estudio_id, conversacion_id, d.titulo)
        return {"ok": True}

    @app.delete("/api/conversaciones/{conversacion_id}")
    def eliminar_conversacion(conversacion_id: str, u: Quien):
        if not conversaciones.eliminar(u.estudio_id, conversacion_id):
            raise HTTPException(404, "No existe esa conversación")
        with bases.privada.escritura() as s:
            auditar(s, "conversacion_eliminada", estudio_id=u.estudio_id, usuario_id=u.id, objeto=conversacion_id)
        return {"ok": True}

    @app.post("/api/conversaciones/{conversacion_id}/nombrar", status_code=202)
    def nombrar_conversacion(conversacion_id: str, u: Quien):
        ia_lista()
        if conversaciones.obtener(u.estudio_id, conversacion_id) is None:
            raise HTTPException(404, "No existe esa conversación")
        return {"trabajo": nombrar(u, "conversacion", conversacion_id).id}

    @app.post("/api/conversaciones/{conversacion_id}/preguntas", status_code=202)
    def preguntar(conversacion_id: str, p: Pregunta, u: Quien):
        if config.modo_ia == "real" and not config.anthropic_api_key:
            raise HTTPException(503, "Falta configurar la clave de la IA")
        c = conversaciones.obtener(u.estudio_id, conversacion_id)
        if c is None:
            raise HTTPException(404, "No existe esa conversación")
        expediente = c.expediente_id and expedientes.obtener(u.estudio_id, c.expediente_id)
        if p.modo == "analizar" and not expediente:
            raise HTTPException(422, "Para analizar, elegí primero el caso del chat")
        primera = c.titulo == CHAT_NUEVO and not any(
            (t.resultado or {}).get("modo") != "charla" for t in conversaciones.turnos(c.id))
        t = conversaciones.preguntar(u, c, texto=p.texto, clave=p.clave, modo=p.modo, voz=p.voz,
                                     jurisdiccion=expediente.jurisdiccion if expediente else "san_juan")
        if primera and t.estado == "pendiente":
            nombrar(u, "conversacion", c.id, auto=True)
        with bases.privada.escritura() as s:
            auditar(s, "pregunta", estudio_id=u.estudio_id, usuario_id=u.id, objeto=t.id, detalle={"modo": p.modo})
        return {"trabajo_id": t.id, "estado": t.estado}

    @app.post("/api/voz/preparar")
    def preparar_voz(u: Quien):
        try:
            directo.preparar()
        except ErrorTranscripcion as e:
            raise HTTPException(503, str(e)) from None
        # Con Parakeet el texto se ve mientras se habla; con Whisper sería muy lento.
        parciales = config.modo_transcripcion == "simulado" or config.modelo_conversacion == "parakeet"
        return {"ok": True, "motor": config.modelo_conversacion, "parciales": parciales}

    @app.post("/api/voz/turno")
    def turno_voz(u: Quien, archivo: Annotated[UploadFile, File()], parcial: bool = False):
        audio = archivo.file.read(MAX_DICTADO + 1)
        if len(audio) > MAX_DICTADO or not formato_audio(audio):
            raise HTTPException(422, "Audio demasiado largo o formato no admitido.")
        try:
            r = directo.transcribir(audio, parcial=parcial)
        except ErrorTranscripcion as e:
            raise HTTPException(503, str(e)) from None
        # Al terminar de hablar, el texto literal se afina: sin muletillas ni palabras mal oídas.
        if not parcial and r["texto"] and afinador and not r["simulado"]:
            r = {**r, "literal": r["texto"], "texto": afinador.afinar(u, r["texto"])}
        return r

    @app.post("/api/voz/aviso/{clave}")
    def aviso_voz(clave: str, u: Quien):
        if clave not in AVISOS:
            raise HTTPException(404, "Aviso desconocido")
        if lectura is None:
            raise HTTPException(503, "Falta configurar la voz")
        try:
            audio, tipo = lectura.aviso(u, clave)
        except (SinSaldo, ErrorVoz) as e:
            raise HTTPException(409, str(e)) from None
        return Response(audio, media_type=tipo)

    @app.post("/api/voz/dictado", status_code=202)
    def dictado(u: Quien, archivo: Annotated[UploadFile, File()]):
        """Pregunta dicha en voz: se transcribe en el servidor (Whisper) y el audio se borra."""
        try:
            d = dictados.guardar(u.estudio_id, archivo.file.read())
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        t = cola.encolar(estudio_id=u.estudio_id, usuario_id=u.id, tipo="dictado", clave=f"dictado-{d.id}",
                         datos={"dictado_id": d.id})
        return {"trabajo": t.id}

    @app.get("/api/expedientes/bloques/{bloque_id}")
    def bloque_expediente(bloque_id: int, u: Quien):
        c = expedientes.bloque(u.estudio_id, bloque_id)
        if c is None:
            raise HTTPException(404, "No existe ese pasaje")
        b, d, e = c["bloque"], c["documento"], c["expediente"]
        return {"pasaje": {"id": b.id, "pagina": b.pagina, "texto": b.texto, "fecha": b.fecha, "autor": b.autor},
                "documento": {"id": d.id, "nombre": d.nombre, "origen": d.origen, "formato": d.formato},
                "expediente": {"id": e.id, "caratula": e.caratula}}

    @app.post("/api/expedientes/{expediente_id}/grabaciones", status_code=201)
    def subir_grabacion(expediente_id: str, u: Quien, archivo: Annotated[UploadFile, File()],
                        nombre: Annotated[str | None, Form(max_length=200)] = None):
        try:
            g = transcripciones.guardar(u.estudio_id, expediente_id, nombre or archivo.filename or "Grabación",
                                        archivo.file.read())
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        if g is None:
            raise HTTPException(404, "No existe ese expediente")
        t = cola.encolar(estudio_id=u.estudio_id, usuario_id=u.id, tipo="transcripcion", clave=f"transcripcion-{g.id}",
                         datos={"grabacion_id": g.id})
        with bases.privada.escritura() as s:
            auditar(s, "grabacion_cargada", estudio_id=u.estudio_id, usuario_id=u.id, objeto=g.id)
        return {"grabacion": g.id, "trabajo": t.id}

    @app.get("/api/expedientes/grabaciones/{grabacion_id}/audio")
    def audio_grabacion(grabacion_id: str, u: Quien):
        g = transcripciones.de(u.estudio_id, grabacion_id)
        if g is None:
            raise HTTPException(404, "No existe esa grabación")
        return Response(g.contenido, media_type=TIPOS_AUDIO[g.formato], headers={"Content-Disposition": "attachment"})

    def _respuesta_para_leer(trabajo_id: str, u: Usuario) -> dict:
        if lectura is None:
            raise HTTPException(503, "Falta configurar el servicio de voz")
        r = cola.ver(trabajo_id, u.estudio_id)
        if r is None or r[0].tipo != "investigacion":
            raise HTTPException(404, "No existe esa investigación")
        if r[0].estado != "completado":
            raise HTTPException(409, "La investigación todavía no terminó")
        return r[0].resultado

    @app.get("/api/investigaciones/{trabajo_id}/voz")
    def escuchar_en_vivo(trabajo_id: str, u: Quien, vivo: bool = False):
        """La misma lectura, en streaming: el reproductor empieza a sonar con el primer trozo de audio."""
        resultado = _respuesta_para_leer(trabajo_id, u)
        try:
            trozos, tipo = lectura.flujo(u, trabajo_id, resultado, vivo=vivo)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except SinSaldo as e:
            raise HTTPException(409, str(e)) from None
        except ErrorVoz as e:
            raise HTTPException(502, str(e)) from None
        with bases.privada.escritura() as s:
            auditar(s, "lectura_en_voz", estudio_id=u.estudio_id, usuario_id=u.id, objeto=trabajo_id)
        return StreamingResponse(trozos, media_type=tipo, headers={"Cache-Control": "no-store"})

    @app.post("/api/investigaciones/{trabajo_id}/voz")
    def leer_en_voz(trabajo_id: str, u: Quien):
        resultado = _respuesta_para_leer(trabajo_id, u)
        try:
            audio, tipo = lectura.leer(u, trabajo_id, resultado)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except SinSaldo as e:
            raise HTTPException(409, str(e)) from None
        except ErrorVoz as e:
            raise HTTPException(502, str(e)) from None
        with bases.privada.escritura() as s:
            auditar(s, "lectura_en_voz", estudio_id=u.estudio_id, usuario_id=u.id, objeto=trabajo_id)
        return Response(audio, media_type=tipo)

    @app.post("/api/expedientes/{expediente_id}/notas", status_code=201)
    def nueva_nota(expediente_id: str, d: NuevaNota, u: Quien):
        n = expedientes.agregar_nota(u.estudio_id, expediente_id, u.id, d.texto)
        if n is None:
            raise HTTPException(404, "No existe ese expediente")
        return {"id": n.id, "texto": n.texto, "creada_en": n.creada_en}

    @app.get("/api/agenda")
    def agenda(u: Quien, desde: date | None = None, hasta: date | None = None, todos: bool = False):
        return [evento(v, c) for v, c in expedientes.agenda(u.estudio_id, desde=desde, hasta=hasta,
                                                             incluir_hechos=todos)]

    @app.post("/api/agenda", status_code=201)
    def nuevo_vencimiento(d: NuevoVencimiento, u: Quien):
        v = expedientes.agregar_vencimiento(u.estudio_id, titulo=d.titulo, fecha=d.fecha, tipo=d.tipo,
                                            expediente_id=d.expediente_id)
        if v is None:
            raise HTTPException(404, "No existe ese expediente")
        return evento(v)

    @app.post("/api/agenda/{vencimiento_id}/hecho")
    def marcar(vencimiento_id: str, d: Hecho, u: Quien):
        if not expedientes.marcar(u.estudio_id, vencimiento_id, d.hecho):
            raise HTTPException(404, "No existe ese vencimiento")
        return {"ok": True}

    @app.get("/api/trabajos/{trabajo_id}")
    def trabajo(trabajo_id: str, u: Quien, desde: int = 0):
        r = cola.ver(trabajo_id, u.estudio_id, desde)
        if r is None:
            raise HTTPException(404, "No existe ese trabajo")
        t, eventos = r
        return {"id": t.id, "tipo": t.tipo, "estado": t.estado, "resultado": t.resultado, "error": t.error,
                "pregunta": t.datos.get("texto") if t.tipo == "investigacion" else None,
                "eventos": [{"id": e.id, "tipo": e.tipo, "datos": e.datos} for e in eventos]}

    @app.post("/api/trabajos/{trabajo_id}/cancelar")
    def cancelar(trabajo_id: str, u: Quien):
        return {"cancelado": cola.cancelar(trabajo_id, u.estudio_id)}

    @app.get("/api/admin/consumo")
    def consumo(u: Annotated[Usuario, Depends(solo_admin)]):
        return presupuesto.resumen(u.estudio_id)

    @app.get("/api/admin/precios")
    def precios(_: Annotated[Usuario, Depends(solo_admin)]):
        """Los precios con los que se calcula el consumo: los mismos de config/modelos.yaml."""
        cat = router.catalogo
        return {"modelos": {n: [t.model_dump() for t in m.tramos] for n, m in cat.modelos.items()},
                "funciones": {n: f.modelo for n, f in cat.funciones.items() if f.habilitado},
                "voz_usd_por_mil_caracteres": cat.voz.usd_por_mil_caracteres}

    return app
