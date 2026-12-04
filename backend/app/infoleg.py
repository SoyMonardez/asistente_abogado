"""Importa la base abierta de InfoLEG (CC BY 4.0). Trae fichas y modificaciones, no textos."""
import csv
import io
import zipfile
from collections.abc import Iterator
from datetime import date
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.dialects.sqlite import insert

from .db import Base
from .modelos_publicos import EstadoInfoleg, FichaInfoleg, ModificacionInfoleg

TIPOS = {"Ley", "Decreto", "Decreto/Ley", "Decreto Ley", "Código", "Constitución"}


def _filas(ruta: Path) -> Iterator[dict]:
    """Lee CSV o ZIP sin cargarlo entero: esta computadora tiene poca memoria."""
    if ruta.suffix == ".zip":
        with zipfile.ZipFile(ruta) as z:
            nombre = next(n for n in z.namelist() if n.lower().endswith(".csv"))
            with z.open(nombre) as f:
                yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig", errors="replace", newline=""))
    else:
        with ruta.open(encoding="utf-8-sig", errors="replace", newline="") as f:
            yield from csv.DictReader(f)


def _fecha(v: str | None) -> date | None:
    try:
        return date.fromisoformat((v or "")[:10])
    except ValueError:
        return None


def _guardar(base: Base, tabla, filas: Iterator[dict], lote: int = 1000) -> int:
    total, grupo = 0, []

    def volcar():
        with base.escritura() as s:
            s.execute(insert(tabla).prefix_with("OR REPLACE"), grupo)

    for f in filas:
        grupo.append(f)
        if len(grupo) >= lote:
            volcar()
            total += len(grupo)
            grupo = []
    if grupo:
        volcar()
        total += len(grupo)
    return total


def importar(base: Base, fichas: Path, modificadas: Path, datos_al: date,
             tipos: set[str] | None = TIPOS) -> tuple[int, int]:
    n = _guardar(base, FichaInfoleg, (
        {"id": int(f["id_norma"]), "tipo": f["tipo_norma"], "numero": f["numero_norma"] or None,
         "titulo": f["titulo_resumido"], "sumario": f["titulo_sumario"],
         "fecha_boletin": _fecha(f["fecha_boletin"]), "url_original": f["texto_original"] or None,
         "url_actualizada": f["texto_actualizado"] or None}
        for f in _filas(fichas) if tipos is None or f["tipo_norma"] in tipos))
    m = _guardar(base, ModificacionInfoleg, (
        {"modificada_id": int(f["id_norma_modificada"]), "modificatoria_id": int(f["id_norma_modificatoria"]),
         "tipo": f["tipo_norma"], "numero": f["nro_norma"] or None, "fecha_boletin": _fecha(f["fecha_boletin"])}
        for f in _filas(modificadas)))
    with base.escritura() as s:
        s.merge(EstadoInfoleg(id=1, datos_al=datos_al))
        s.execute(text("INSERT INTO infoleg_fichas_fts(infoleg_fichas_fts) VALUES ('rebuild')"))
    return n, m
