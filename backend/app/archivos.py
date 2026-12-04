"""Archivos que se suben a un expediente, reconocidos por su contenido (no por el nombre).

- Chat de WhatsApp (.txt o .zip): un pasaje por mensaje, con fecha y autor. Las fotos del zip quedan para leer
  con IA cuando se pida; los audios se transcriben en el servidor.
- Word (.docx), PDF y texto: se extrae el texto.
- Fotos y PDF escaneados: se guardan y se leen con IA; la lectura queda como otro documento, citable.
- Audios: van a grabaciones y se transcriben.
"""
import base64
import io
import re
import zipfile
from xml.etree import ElementTree

import pdfplumber
from sqlalchemy import delete, select

from . import whatsapp
from .db import Base
from .expedientes import Expedientes
from .extraccion import ArchivoInvalido
from .gasto import Llamador
from .ia import ClienteIA, texto_de
from .investigacion import PROMPTS
from .modelos_privados import Dictado, Usuario
from .presupuesto import Presupuesto
from .router_modelos import Router
from .voz import Transcripciones, formato_audio

IMAGENES = {"jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif"}
MAX_IMAGEN = 5 * 1024 * 1024  # límite de la API para una imagen
MAX_PDF_LECTURA = 30 * 1024 * 1024
MAX_DICTADO = 10 * 1024 * 1024


class ErrorLectura(Exception):
    pass


def formato_imagen(c: bytes) -> str | None:
    if c[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if c[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if c[:4] == b"RIFF" and c[8:12] == b"WEBP":
        return "webp"
    if c[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if c[4:8] == b"ftyp" and c[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
        return "heic"
    return None


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def texto_docx(c: bytes) -> str | None:
    """Texto de un Word, párrafo por párrafo. None si no es un .docx."""
    try:
        with zipfile.ZipFile(io.BytesIO(c)) as z:
            xml = z.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError):
        return None
    parrafos = []
    for p in ElementTree.fromstring(xml).iter(f"{_W}p"):
        partes = []
        for n in p.iter():
            if n.tag == f"{_W}t":
                partes.append(n.text or "")
            elif n.tag == f"{_W}tab":
                partes.append("\t")
            elif n.tag in (f"{_W}br", f"{_W}cr"):
                partes.append("\n")
        parrafos.append("".join(partes))
    return "\n".join(parrafos).strip() + "\n"


def _decodificar(c: bytes) -> str | None:
    if b"\x00" in c[:4096]:
        return None
    for cod in ("utf-8-sig", "cp1252"):
        try:
            return c.decode(cod)
        except UnicodeDecodeError:
            continue
    return None


class Archivos:
    def __init__(self, expedientes: Expedientes, transcripciones: Transcripciones):
        self.expedientes, self.transcripciones = expedientes, transcripciones

    def importar(self, estudio_id: str, expediente_id: str, nombre: str, contenido: bytes) -> dict | None:
        """Devuelve qué se cargó y qué queda pendiente (transcribir, leer). None si el expediente no es del estudio."""
        if self.expedientes.obtener(estudio_id, expediente_id) is None:
            return None
        r = {"documentos": [], "grabaciones": [], "para_leer": [], "avisos": []}
        self._uno(estudio_id, expediente_id, nombre, contenido, r, deriva_de=None, en_zip=False)
        return r

    def _uno(self, est: str, exp: str, nombre: str, c: bytes, r: dict, *, deriva_de: str | None, en_zip: bool):
        def omitir(motivo: str):
            if not en_zip:
                raise ValueError(motivo)
            r["avisos"].append(f"{nombre}: {motivo}")

        def anotar(res, tipo: str):
            r["documentos"].append({"id": res[0], "nuevo": res[1], "nombre": nombre, "tipo": tipo})
            return res

        imagen = formato_imagen(c)
        if imagen == "heic":
            return omitir("las fotos HEIC del iPhone hay que pasarlas a JPG")
        if imagen:
            doc, nuevo = anotar(self.expedientes.agregar_sin_texto(est, exp, nombre, c, "imagen", deriva_de=deriva_de),
                                "imagen")
            # Las fotos sueltas se leen solas; las de un chat, cuando se pidan (pueden ser cientos y cuestan).
            if nuevo and not en_zip:
                r["para_leer"].append(doc)
            return
        if formato_audio(c):
            g = self.transcripciones.guardar(est, exp, nombre, c)
            r["grabaciones"].append(g.id)
            return
        if c[:2] == b"PK":
            docx = texto_docx(c)
            if docx is not None:
                anotar(self.expedientes.agregar_texto(est, exp, nombre, docx, origen="archivo", formato="docx",
                                                      contenido=c), "texto")
                return
            chat = whatsapp.abrir_zip(c)
            if chat is None:
                return omitir("el zip no es una exportación de WhatsApp")
            texto, adjuntos = chat
            doc, _ = anotar(self.expedientes.agregar_chat(est, exp, nombre, texto, texto.encode("utf-8")), "chat")
            for n, contenido in sorted(adjuntos.items()):
                self._uno(est, exp, n, contenido, r, deriva_de=doc, en_zip=True)
            return
        if c[:1024].lstrip().startswith(b"%PDF-"):
            try:
                anotar(self.expedientes.agregar_documento(est, exp, nombre, c), "texto")
            except ArchivoInvalido as e:
                if "No se encontró texto" not in str(e):
                    return omitir(str(e))
                doc, nuevo = anotar(self.expedientes.agregar_sin_texto(est, exp, nombre, c, "pdf", deriva_de=deriva_de),
                                    "escaneo")
                if nuevo and not en_zip:
                    r["para_leer"].append(doc)
            return
        texto = _decodificar(c)
        if texto is None:
            return omitir("formato no admitido (se aceptan chats, PDF, Word, texto, fotos y audios)")
        try:
            if whatsapp.es_chat(texto):
                anotar(self.expedientes.agregar_chat(est, exp, nombre, texto, c), "chat")
            else:
                anotar(self.expedientes.agregar_documento(est, exp, nombre, c), "texto")
        except ArchivoInvalido as e:
            omitir(str(e))


class Lecturas:
    """Lee con IA una foto o un escaneo y guarda la transcripción como documento citable."""

    def __init__(self, expedientes: Expedientes, router: Router, presupuesto: Presupuesto, ia: ClienteIA):
        self.expedientes, self.router, self.presupuesto, self.ia = expedientes, router, presupuesto, ia
        self.prompt = (PROMPTS / "leer_imagen.md").read_text("utf-8")

    def ejecutar(self, trabajo_id: str, usuario: Usuario, datos: dict, avisar) -> dict:
        r = self.expedientes.archivo(usuario.estudio_id, datos["documento_id"])
        if r is None:
            raise ErrorLectura("El documento no existe")
        d, contenido = r
        if d.texto:
            raise ErrorLectura("Ese documento ya tiene texto: no hace falta leerlo")
        if d.formato == "imagen":
            if len(contenido) > MAX_IMAGEN:
                raise ErrorLectura("La imagen supera los 5 MB: achicala y volvé a subirla")
            fuente = {"type": "image", "source": {"type": "base64", "media_type": IMAGENES[formato_imagen(contenido)],
                                                  "data": base64.b64encode(contenido).decode()}}
            tokens = 2500
        elif d.formato == "pdf":
            if len(contenido) > MAX_PDF_LECTURA:
                raise ErrorLectura("El PDF supera los 30 MB")
            with pdfplumber.open(io.BytesIO(contenido)) as pdf:
                tokens = 3000 * len(pdf.pages) + 500
            fuente = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                     "data": base64.b64encode(contenido).decode()}}
        else:
            raise ErrorLectura("Solo se leen fotos y PDF escaneados")
        avisar("leyendo_archivo", {"nombre": d.nombre})
        llamar = Llamador(self.router, self.presupuesto, self.ia, usuario, investigacion_id=trabajo_id)
        resp = llamar("leer_imagen", self.prompt,
                      [{"role": "user", "content": [fuente, {"type": "text", "text": "Transcribí este archivo."}]}],
                      tokens=tokens)
        texto = texto_de(resp).strip()
        if len(texto) < 40:
            raise ErrorLectura("No se pudo leer texto en el archivo")
        avisos = ["Lectura automática con IA: verificá contra el original antes de usarla."]
        if resp.fin == "max_tokens":
            avisos.append("La lectura quedó cortada: el archivo es muy largo.")
        res = self.expedientes.agregar_texto(usuario.estudio_id, d.expediente_id, f"Lectura: {d.nombre}", texto,
                                             origen="lectura_ia", deriva_de=d.id, avisos=avisos)
        return {"documento_id": res[0], "simulado": self.ia.simulado}


class Dictados:
    """Preguntas dichas en voz. Se transcriben en el servidor y el audio se borra enseguida."""

    def __init__(self, base: Base, transcriptor=None):
        self.base, self.transcriptor = base, transcriptor

    def guardar(self, estudio_id: str, contenido: bytes) -> Dictado:
        if len(contenido) > MAX_DICTADO:
            raise ValueError("El audio es muy largo para una pregunta")
        if formato_audio(contenido) is None:
            raise ValueError("Formato de audio no admitido")
        with self.base.escritura() as s:
            d = Dictado(estudio_id=estudio_id, contenido=contenido)
            s.add(d)
            s.flush()
            return d

    def ejecutar(self, trabajo_id: str, usuario: Usuario, datos: dict, avisar) -> dict:
        with self.base.lectura() as s:
            d = s.scalar(select(Dictado).where(Dictado.id == datos["dictado_id"], Dictado.estudio_id == usuario.estudio_id))
        if d is None:
            raise ErrorLectura("El audio ya no está")
        try:
            texto = self.transcriptor.transcribir(d.contenido, lambda _: None)
        finally:
            with self.base.escritura() as s:
                s.execute(delete(Dictado).where(Dictado.id == d.id))
        texto = re.sub(r"^\[\d{2}:\d{2}\]\s*", "", texto, flags=re.M).replace("\n", " ").strip()
        return {"texto": texto, "simulado": self.transcriptor.simulado}
