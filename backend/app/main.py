"""API. Todo exige sesión, salvo entrar y la comprobación de salud."""
from dataclasses import asdict
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.formparsers import MultiPartParser

from .auditoria import auditar
from .auth import Acceso, AccesoDenegado
from .busqueda import BuscadorFTS5
from .cola import Cola
from .config import Config, obtener_config
from .corpus import Corpus, DatosFuente
from .db import Bases
from .fuentes import Sitios
from .migraciones import migrar
from .modelos_privados import Usuario
from .presupuesto import Presupuesto
from .router_modelos import Router

MAX_CUERPO = 16 * 1024 * 1024
COOKIE = "sesion"
# Los archivos subidos se leen en memoria: nunca pasan sin cifrar por la carpeta temporal.
MultiPartParser.spool_max_size = MAX_CUERPO + 1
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
            if int(largo or 0) > MAX_CUERPO:
                return await rechazar(413, "El archivo es demasiado grande")
        await self.app(scope, receive, enviar)


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")
    correo: str = Field(max_length=200)
    clave: str = Field(max_length=200)
    codigo: str = Field(pattern=r"^[0-9]{6}$")


class Rol(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rol: Literal["decision", "disidencia", "argumento_parte", "sin_clasificar"]


def crear_app(config: Config | None = None) -> FastAPI:
    config = config or obtener_config()
    bases = Bases(config.carpeta, config.clave_db.get_secret_value())
    migrar(bases)
    acceso = Acceso(bases.privada, config.sesion_horas)
    corpus, buscador, cola = Corpus(bases.publica), BuscadorFTS5(bases.publica), Cola(bases.privada)
    presupuesto = Presupuesto(bases.privada, Router(config.config_dir / "modelos.yaml"))
    sitios = Sitios(config.config_dir / "fuentes.yaml")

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
            token = acceso.entrar(datos.correo, datos.clave, datos.codigo)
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
        return {"nombre": u.nombre, "rol": u.rol, "entorno": config.entorno, "ia": config.modo_ia}

    # POST y no GET: lo que busca la abogada no debe quedar en direcciones ni registros.
    class Consulta(BaseModel):
        model_config = ConfigDict(extra="forbid")
        texto: str = Field(min_length=2, max_length=500)
        jurisdicciones: list[str] = Field(default=["nacional", "san_juan"], max_length=10)
        tipos: list[str] = Field(default=[], max_length=5)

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

    @app.get("/api/trabajos/{trabajo_id}")
    def trabajo(trabajo_id: str, u: Quien, desde: int = 0):
        r = cola.ver(trabajo_id, u.estudio_id, desde)
        if r is None:
            raise HTTPException(404, "No existe ese trabajo")
        t, eventos = r
        return {"id": t.id, "tipo": t.tipo, "estado": t.estado, "resultado": t.resultado,
                "eventos": [{"id": e.id, "tipo": e.tipo, "datos": e.datos} for e in eventos]}

    @app.post("/api/trabajos/{trabajo_id}/cancelar")
    def cancelar(trabajo_id: str, u: Quien):
        return {"cancelado": cola.cancelar(trabajo_id, u.estudio_id)}

    @app.get("/api/admin/consumo")
    def consumo(u: Annotated[Usuario, Depends(solo_admin)]):
        return presupuesto.resumen(u.estudio_id)

    return app
