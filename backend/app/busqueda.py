"""Búsqueda detrás de una interfaz: hoy FTS5, después PostgreSQL o híbrida con embeddings."""
import re
import unicodedata
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import text

from .db import Base

VACIAS = set("a al ante como con cual cuando de del desde donde el ella en entre es esta este esto ha hay la las "
             "le les lo los mas me mi muy no o para pero por que se si sin sobre son su sus un una uno y ya".split())
# FTS5 no reduce a raíz en español: se recortan terminaciones y se busca por prefijo.
_FINALES = ("aciones", "acion", "amientos", "amiento", "imientos", "imiento", "ciones", "cion", "mente",
            "idades", "idad", "adas", "ados", "ada", "ado", "idas", "idos", "ida", "ido", "ando", "iendo",
            "es", "os", "as", "ar", "er", "ir", "s", "o", "a", "e")


@dataclass(frozen=True)
class Resultado:
    bloque_id: int
    version_id: str
    fuente_id: str
    titulo: str
    articulo: str | None
    texto: str


class Buscador(Protocol):
    def buscar(self, consulta: str, *, jurisdicciones: list[str] | None = None,
               tipos: list[str] | None = None, fuentes: list[str] | None = None,
               limite: int = 10) -> list[Resultado]: ...


def sin_tildes(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def raiz(palabra: str) -> str:
    for f in _FINALES:
        if palabra.endswith(f) and len(palabra) - len(f) >= 4:
            return palabra[: -len(f)]
    return palabra


def a_fts(consulta: str) -> str | None:
    """Solo pasan letras y números entre comillas: la consulta no puede inyectar sintaxis FTS."""
    terminos = []
    for p in re.findall(r"[a-z0-9]+", sin_tildes(consulta)):
        if p in VACIAS or (len(p) < 2 and not p.isdigit()):
            continue
        t = f'"{p}"' if p.isdigit() else f'"{raiz(p)}"*'
        if t not in terminos:
            terminos.append(t)
    return " OR ".join(terminos[:24]) or None


class BuscadorFTS5:
    def __init__(self, base: Base):
        self.base = base

    def buscar(self, consulta: str, *, jurisdicciones=None, tipos=None, fuentes=None,
               limite: int = 10) -> list[Resultado]:
        fts = a_fts(consulta)
        if fts is None:
            return []
        filtros, params = "", {"q": fts, "n": min(limite, 50)}
        for campo, valores in (("jurisdiccion", jurisdicciones), ("tipo", tipos), ("id", fuentes)):
            if valores:
                claves = [f"{campo}{i}" for i in range(len(valores))]
                filtros += f" AND f.{campo} IN ({', '.join(':' + c for c in claves)})"
                params.update(zip(claves, valores))
        # Solo la última versión de cada fuente; las anteriores quedan para citas ya hechas.
        sql = text(f"""
            SELECT b.id, b.version_id, f.id, f.titulo, b.articulo, b.texto
            FROM bloques_fts JOIN bloques b ON b.id = bloques_fts.rowid
            JOIN versiones_fuente v ON v.id = b.version_id JOIN fuentes f ON f.id = v.fuente_id
            WHERE bloques_fts MATCH :q {filtros}
              AND v.id = (SELECT v2.id FROM versiones_fuente v2 WHERE v2.fuente_id = f.id
                          ORDER BY v2.consultada_en DESC, v2.rowid DESC LIMIT 1)
            ORDER BY bm25(bloques_fts) LIMIT :n""")
        with self.base.lectura() as s:
            return [Resultado(*fila) for fila in s.execute(sql, params)]
