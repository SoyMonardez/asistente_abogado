"""Normas nacionales oficiales: el catálogo de InfoLEG para encontrarlas y argentina.gob.ar para su texto.

El catálogo (fichas y modificaciones, CC BY 4.0) se importa con `importar-infoleg`. El texto de cada norma
se trae a pedido del sitio oficial (el actualizado si InfoLEG lo tiene, si no el original), respetando la
pausa de 10 segundos que pide su robots.txt, y queda guardado en la base como cualquier otra fuente.
"""
import re
import threading
import time
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select, text

from .busqueda import a_fts
from .corpus import Corpus, DatosFuente
from .db import Base
from .fuentes import Sitios
from .modelos_publicos import FichaInfoleg, Fuente, ModificacionInfoleg, VersionFuente

SITIO = "https://www.argentina.gob.ar/normativa/nacional"
PAUSA = 10.0  # Crawl-delay de argentina.gob.ar
AGENTE = "asistente-legal/0.1 (consulta puntual de normas)"
MAX_HTML = 12 * 1024 * 1024
_candado = threading.Lock()
_ultima = [0.0]


class ErrorNormativa(Exception):
    """Se le informa al investigador o a quien carga la biblioteca."""


def habilitada(config_dir: Path) -> bool:
    """El investigador solo sale a buscar normas si fuentes.yaml habilita el sitio en forma directa."""
    sitio = Sitios(config_dir / "fuentes.yaml").de(SITIO)
    return sitio is not None and sitio.acceso == "directo"


def esperar_turno(pausa: float = PAUSA) -> None:
    """Un pedido por vez y con pausa entre pedidos, aunque haya varias investigaciones a la vez."""
    espera = _ultima[0] + pausa - time.monotonic()
    if espera > 0:
        time.sleep(espera)
    _ultima[0] = time.monotonic()


def descargar(cliente: httpx.Client, url: str, *, pausa: float = PAUSA, maximo: int = MAX_HTML,
              dominios: tuple[str, ...] = ("argentina.gob.ar",)) -> bytes:
    with _candado:
        esperar_turno(pausa)
        try:
            r = cliente.get(url, headers={"User-Agent": AGENTE}, follow_redirects=True, timeout=60)
        except httpx.HTTPError as ex:
            raise ErrorNormativa("No se pudo conectar con el sitio oficial") from ex
    host = (urlsplit(str(r.url)).hostname or "").lower()
    if not any(host == d or host.endswith("." + d) for d in dominios):
        raise ErrorNormativa("El sitio oficial redirigió a otro dominio")
    if r.status_code != 200:
        raise ErrorNormativa(f"El sitio oficial respondió {r.status_code}")
    if len(r.content) > maximo:
        raise ErrorNormativa("El documento es demasiado grande")
    return r.content


class _Cuerpo(HTMLParser):
    """Copia lo que está dentro de <div class="infoleg-norma-body ...">: el texto de la norma, sin el sitio."""

    VACIAS = {"br", "img", "hr", "input", "meta", "link", "col", "wbr", "area", "base", "source"}

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.nivel = 0
        self.partes: list[str] = []
        self.listo = False

    def handle_starttag(self, tag, attrs):
        if self.listo:
            return
        if self.nivel:
            self.partes.append(self.get_starttag_text() or "")
            if tag not in self.VACIAS:
                self.nivel += 1
        elif tag == "div" and "infoleg-norma-body" in (dict(attrs).get("class") or ""):
            self.nivel = 1

    def handle_startendtag(self, tag, attrs):
        if self.nivel and not self.listo:
            self.partes.append(self.get_starttag_text() or "")

    def handle_endtag(self, tag):
        if not self.nivel or self.listo or tag in self.VACIAS:
            return
        self.nivel -= 1
        if self.nivel == 0:
            self.listo = True
        else:
            self.partes.append(f"</{tag}>")

    def handle_data(self, data):
        if self.nivel and not self.listo:
            self.partes.append(data)

    def handle_entityref(self, name):
        if self.nivel and not self.listo:
            self.partes.append(f"&{name};")

    def handle_charref(self, name):
        if self.nivel and not self.listo:
            self.partes.append(f"&#{name};")


def cuerpo(html: bytes) -> str | None:
    p = _Cuerpo()
    p.feed(html.decode("utf-8", "replace"))
    p.close()
    contenido = "".join(p.partes).strip()
    return contenido if len(re.sub(r"<[^>]+>|\s+", "", contenido)) >= 40 else None


def _citada(tipo: str, numero: str, texto: str) -> bool:
    """¿El texto menciona esta norma modificatoria? Leyes: 27.802 o 27802. Decretos: 70/2023, 390/76."""
    if not numero or not numero.isdigit():
        return False
    if tipo.startswith("Ley"):
        con_punto = f"{int(numero):,}".replace(",", ".")
        return bool(re.search(rf"(?<![\d.]){re.escape(con_punto)}(?![\d])|(?<![\d.]){numero}(?![\d])", texto))
    return bool(re.search(rf"(?<![\d.]){numero}/\d{{2,4}}\b", texto))


def nombre(f: FichaInfoleg) -> str:
    """'Ley 20744: Ley de contrato de trabajo'. InfoLEG guarda el nombre en mayúsculas."""
    partes = [x.strip() for x in (f.sumario, f.titulo) if x and x.strip()]
    principal = re.sub(r"\s+", " ", partes[0]).capitalize() if partes else ""
    return f"{f.tipo} {f.numero or ''}".strip() + (f": {principal}" if principal else "")


class Normativa:
    def __init__(self, base: Base, corpus: Corpus, *, cliente: httpx.Client | None = None, pausa: float = PAUSA):
        self.base, self.corpus, self.pausa = base, corpus, pausa
        self.cliente = cliente or httpx.Client()

    # --- catálogo ---
    def buscar(self, consulta: str, limite: int = 8) -> list[dict]:
        """Por número ("20744", "20.744", "decreto 70/2023") o por palabras del nombre o del tema."""
        con_anio = {n.replace(".", ""): int(a) + (1900 if len(a) == 2 and int(a) > 30 else 2000 if len(a) == 2 else 0)
                    for n, a in re.findall(r"(?<![\d.])(\d{1,3}(?:\.\d{3})+|\d{1,6})/(\d{4}|\d{2})(?!\d)", consulta)}
        numeros = list(dict.fromkeys([*con_anio, *(n.replace(".", "") for n in re.findall(
            r"(?<![\d/.])(\d{1,3}(?:\.\d{3})+|\d{2,6})(?![\d./])", consulta))]))
        filas: dict[int, FichaInfoleg] = {}
        with self.base.lectura() as s:
            if numeros:
                halladas = s.scalars(select(FichaInfoleg).where(FichaInfoleg.numero.in_(numeros))).all()
                # Con año ("70/2023") va primero la de ese año; si no, las leyes y las más nuevas.
                halladas = sorted(halladas, key=lambda f: (
                    not (f.fecha_boletin and con_anio.get(f.numero) == f.fecha_boletin.year),
                    f.numero in con_anio and f.tipo == "Ley", f.tipo != "Ley", -(f.fecha_boletin or date.min).toordinal()))
                filas.update((f.id, f) for f in halladas[:limite])
            # "ley", "decreto" o "DNU" solos no dicen nada del tema: con un número alcanza.
            fts = a_fts(re.sub(r"\d[\d./]*|\b(?:ley(?:es)?|decretos?|dnu|n[°º.]?|nro\.?|numero)\b", " ", consulta, flags=re.I))
            if fts and len(filas) < limite:
                # Prefiere leyes, las que tienen texto actualizado (las principales) y el nombre de la norma.
                ids = [r[0] for r in s.execute(text(
                    "SELECT rowid FROM infoleg_fichas_fts WHERE infoleg_fichas_fts MATCH :q "
                    "ORDER BY bm25(infoleg_fichas_fts, 1.0, 2.0) LIMIT 60"), {"q": fts})]
                if ids:
                    candidatas = {f.id: f for f in s.scalars(select(FichaInfoleg).where(FichaInfoleg.id.in_(ids)))}
                    ordenadas = sorted((candidatas[i] for i in ids if i in candidatas),
                                       key=lambda f: (f.tipo != "Ley", ids.index(f.id) - (4 if f.url_actualizada else 0)))
                    for f in ordenadas:
                        if len(filas) >= limite:
                            break
                        filas.setdefault(f.id, f)
            en_base = self._en_base(s, list(filas))
        return [{"infoleg_id": f.id, "norma": nombre(f), "publicada": f.fecha_boletin,
                 "texto_disponible": "actualizado" if f.url_actualizada else "original",
                 "en_biblioteca": f.id in en_base} for f in filas.values()]

    @staticmethod
    def _en_base(s, ids: list[int]) -> set[int]:
        if not ids:
            return set()
        return set(s.scalars(select(Fuente.infoleg_id).where(Fuente.infoleg_id.in_(ids),
                                                              Fuente.jurisdiccion == "nacional")))

    def nombre_de(self, infoleg_id: int) -> str | None:
        with self.base.lectura() as s:
            f = s.get(FichaInfoleg, infoleg_id)
            return nombre(f) if f else None

    def fuente_de(self, infoleg_id: int) -> str | None:
        with self.base.lectura() as s:
            return s.scalar(select(Fuente.id).where(Fuente.infoleg_id == infoleg_id, Fuente.jurisdiccion == "nacional")
                            .order_by(Fuente.creada_en.desc()).limit(1))

    # --- texto oficial ---
    def traer(self, infoleg_id: int) -> tuple[str, bool]:
        """Devuelve (fuente_id, se_descargó). Si ya está en la base no vuelve a pedirla."""
        if existente := self.fuente_de(infoleg_id):
            return existente, False
        with self.base.lectura() as s:
            ficha = s.get(FichaInfoleg, infoleg_id)
            if ficha is None:
                raise ErrorNormativa("Esa norma no está en el catálogo de InfoLEG")
            s.expunge(ficha)
        actualizado = bool(ficha.url_actualizada)
        url = f"{SITIO}/{infoleg_id}/{'actualizacion' if actualizado else 'texto'}"
        html = descargar(self.cliente, url, pausa=self.pausa)
        contenido = cuerpo(html)
        if contenido is None:
            raise ErrorNormativa("El sitio oficial no devolvió el texto de la norma")
        with self.base.lectura() as s:
            texto_al = self._texto_al(s, ficha, contenido, actualizado)
        pagina = ("<!doctype html><html><head><meta charset=\"utf-8\"></head><body>"
                  f"{contenido}</body></html>").encode("utf-8")
        datos = DatosFuente("norma", nombre(ficha)[:400], "nacional", numero=ficha.numero, oficial=True, url=url,
                            fecha=ficha.fecha_boletin, infoleg_id=ficha.id)
        version_id, _ = self.corpus.agregar(datos, pagina, metodo="descarga", consultada_en=datetime.now(timezone.utc),
                                            texto_al=texto_al)
        with self.base.lectura() as s:
            return s.get(VersionFuente, version_id).fuente_id, True

    @staticmethod
    def _texto_al(s, ficha: FichaInfoleg, contenido: str, actualizado: bool) -> date | None:
        """Hasta cuándo consta que el texto está al día.

        El original vale a su fecha de publicación. El actualizado, a la fecha de la última modificatoria que
        el propio texto menciona: si después hubo otras, la vigencia avisa que pudo cambiar."""
        if not actualizado:
            return ficha.fecha_boletin
        plano = re.sub(r"<[^>]+>", " ", contenido)
        mods = s.execute(select(ModificacionInfoleg.tipo, ModificacionInfoleg.numero, ModificacionInfoleg.fecha_boletin)
                         .where(ModificacionInfoleg.modificada_id == ficha.id,
                                ModificacionInfoleg.fecha_boletin.is_not(None))).all()
        citadas = [fecha for tipo, numero, fecha in mods if _citada(tipo or "", numero or "", plano)]
        return max(citadas, default=ficha.fecha_boletin)
