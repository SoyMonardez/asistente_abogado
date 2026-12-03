"""Archivo -> texto y bloques. Cada bloque es un recorte exacto del texto extraído."""
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser

import pdfplumber

MAX_BYTES = 15 * 1024 * 1024
MAX_PAGINAS = 800
MAX_BLOQUE = 2500


class ArchivoInvalido(ValueError):
    pass


@dataclass
class Extraido:
    formato: str
    texto: str
    paginas: list[int] = field(default_factory=list)  # posición donde empieza cada página
    avisos: list[str] = field(default_factory=list)


@dataclass
class Recorte:
    inicio: int
    fin: int
    articulo: str | None
    pagina: int | None


def extraer(contenido: bytes) -> Extraido:
    if len(contenido) > MAX_BYTES:
        raise ArchivoInvalido("El archivo supera los 15 MB")
    if contenido[:1024].lstrip().startswith(b"%PDF-"):
        e = _pdf(contenido)
    elif re.search(rb"<(html|body|!doctype html|p|div)\b", contenido[:4096], re.I):
        e = _html(_decodificar(contenido))
    elif b"\x00" in contenido[:4096]:
        raise ArchivoInvalido("Formato no admitido: usá PDF, HTML o texto")
    else:
        e = Extraido("txt", _decodificar(contenido))
    if len(e.texto.strip()) < 40:
        raise ArchivoInvalido("No se encontró texto. Si es un escaneo, todavía no se puede leer")
    return e


def _decodificar(b: bytes) -> str:
    # InfoLEG publica en Latin-1 y otros sitios en UTF-8.
    for cod in ("utf-8-sig", "cp1252"):
        try:
            return b.decode(cod).replace("\r\n", "\n").replace("\x00", "")
        except UnicodeDecodeError:
            continue
    return b.decode("latin-1").replace("\r\n", "\n")


def _color_blanco(color) -> bool:
    if color is None:
        return False
    v = list(color) if isinstance(color, (list, tuple)) else [color]
    if not v or not all(isinstance(x, (int, float)) for x in v):
        return False
    return sum(v) == 0 if len(v) == 4 else min(v) >= 0.98  # CMYK: blanco es cero tinta


def _pdf(contenido: bytes) -> Extraido:
    hojas, ocultos = [], 0
    try:
        with pdfplumber.open(io.BytesIO(contenido)) as pdf:
            if len(pdf.pages) > MAX_PAGINAS:
                raise ArchivoInvalido(f"El PDF supera las {MAX_PAGINAS} páginas")
            for pag in pdf.pages:
                x0, arriba, x1, abajo = pag.bbox

                def visible(o):
                    if o.get("object_type") != "char":
                        return True
                    return (o["size"] >= 3 and not _color_blanco(o.get("non_stroking_color"))
                            and x0 <= o["x0"] < x1 and arriba <= o["top"] < abajo)

                ocultos += sum(1 for c in pag.chars if c["text"].strip() and not visible(c))
                hojas.append((pag.filter(visible).extract_text() or "").split("\n"))
                pag.close()
    except ArchivoInvalido:
        raise
    except Exception as e:
        raise ArchivoInvalido("No se pudo leer el PDF") from e
    avisos = [f"Se descartaron {ocultos} caracteres no visibles"] if ocultos else []
    hojas, quitadas = _sin_encabezados(hojas)
    if quitadas:
        avisos.append("Se quitaron encabezados y pies de página repetidos")
    partes, paginas, largo = [], [], 0
    for lineas in hojas:
        texto = "\n".join(lineas) + "\n"
        paginas.append(largo)
        partes.append(texto)
        largo += len(texto)
    return Extraido("pdf", "".join(partes), paginas, avisos)


def _sin_encabezados(hojas: list[list[str]]) -> tuple[list[list[str]], int]:
    """Un encabezado en medio de un artículo impediría citarlo literalmente."""
    if len(hojas) < 4:
        return hojas, 0

    def clave(linea: str) -> str:
        return re.sub(r"\d+", "#", linea.strip()) if re.fullmatch(r"\W*\d{1,4}\W*", linea) else linea.strip()

    cuenta = Counter(c for h in hojas for c in {clave(x) for x in h[:4] + h[-3:]} if c)
    repetidas = {c for c, n in cuenta.items() if n > len(hojas) / 2}
    total, limpias = 0, []
    for h in hojas:
        a, z = 0, len(h)
        while a < min(4, z) and (not h[a].strip() or clave(h[a]) in repetidas):
            a += 1
        while z > max(a, len(h) - 3) and (not h[z - 1].strip() or clave(h[z - 1]) in repetidas):
            z -= 1
        total += a + len(h) - z
        limpias.append(h[a:z])
    return limpias, total


class _Texto(HTMLParser):
    BLOQUE = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "article"}
    IGNORAR = {"script", "style", "noscript", "template", "head", "title", "svg", "iframe"}
    VACIAS = {"br", "img", "hr", "input", "meta", "link", "col", "wbr", "area", "base", "source"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self.pila: list[tuple[str, bool]] = []
        self.ocultos = 0

    @property
    def oculto(self) -> bool:
        return bool(self.pila) and self.pila[-1][1]

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOQUE:
            self.partes.append("\n")
        if tag in self.VACIAS:
            return
        a = {k: (v or "").lower() for k, v in attrs}
        estilo = a.get("style", "").replace(" ", "")
        oculta = (tag in self.IGNORAR or "hidden" in a or a.get("aria-hidden") == "true"
                  or bool(re.search(r"display:none|visibility:hidden|opacity:0(;|$)|font-size:0|color:(#fff(fff)?\b|white)", estilo)))
        self.pila.append((tag, self.oculto or oculta))

    def handle_endtag(self, tag):
        for i in range(len(self.pila) - 1, -1, -1):
            if self.pila[i][0] == tag:
                del self.pila[i:]
                break
        if tag in self.BLOQUE:
            self.partes.append("\n")

    def handle_data(self, data):
        if not self.oculto:
            self.partes.append(re.sub(r"\s+", " ", data))
        elif not any(t in self.IGNORAR for t, _ in self.pila):
            self.ocultos += len(data.strip())


def _html(html: str) -> Extraido:
    p = _Texto()
    p.feed(html)
    p.close()
    texto = re.sub(r"[ \t\xa0]*\n[ \t\xa0]*", "\n", "".join(p.partes))
    texto = re.sub(r"\n{3,}", "\n\n", texto).strip() + "\n"
    avisos = [f"Se descartaron {p.ocultos} caracteres no visibles"] if p.ocultos else []
    return Extraido("html", texto, [], avisos)


# "ARTÍCULO 12.-", "Art. 14 bis —", "ARTICULO 1º". Una comilla inicial indica texto que otra
# norma sustituye: ese artículo no pertenece a la norma que se está leyendo.
_ARTICULO = re.compile(
    r"^[ \t]*(?P<comilla>[\"“”«])?[ \t]*art(?:[íi]culo|\.)[ \t]*(?:n[°ºo.]*[ \t]*)?(?P<num>\d{1,4})[ \t]*[°ºo]?"
    r"(?P<suf>[ \t]*(?:bis|ter|qu[aá]ter|quinquies|sexies|septies))?[ \t]*[°º]?[ \t]*(?:[.:\-–—]|$)",
    re.I | re.M)


def dividir(e: Extraido) -> list[Recorte]:
    texto, recortes = e.texto, []
    marcas = [(m.start(), None if m["comilla"] else (m["num"] + (m["suf"] or "").lower().rstrip()))
              for m in _ARTICULO.finditer(texto)]
    limites = [(0, None), *marcas, (len(texto), None)]
    for (a, articulo), (b, _) in zip(limites, limites[1:]):
        for ini, fin in _trozos(texto, a, b):
            recortes.append(Recorte(ini, fin, articulo, _pagina(e.paginas, ini)))
    return recortes


def _trozos(texto: str, a: int, b: int):
    """Un artículo queda entero salvo que sea muy largo; ahí se corta en un fin de oración."""
    while a < b:
        fin = b
        if b - a > MAX_BLOQUE:
            cortes = [m.end() for m in re.finditer(r"[.;:]\s*\n|\n\s*\n", texto[a:a + MAX_BLOQUE])]
            fin = a + (cortes[-1] if cortes and cortes[-1] > MAX_BLOQUE // 4 else MAX_BLOQUE)
        ini, ult = a, fin
        while ini < ult and texto[ini].isspace():
            ini += 1
        while ult > ini and texto[ult - 1].isspace():
            ult -= 1
        if ult > ini:
            yield ini, ult
        a = fin


def _pagina(paginas: list[int], pos: int) -> int | None:
    return sum(1 for p in paginas if p <= pos) or None
