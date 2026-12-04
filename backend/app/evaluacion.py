"""Evaluación de precisión jurídica: corre casos de prueba y arma un informe para que la abogada lo califique.

Sirve para decidir si un modelo más barato (investigar_intermedio) se puede habilitar: se corre el mismo
conjunto con cada modo y se comparan las calificaciones. Gasta de la bolsa interna, nunca de la de la abogada.
"""
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

import yaml
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from .compuertas import plano
from .db import Base
from .ia import ErrorIA
from .investigacion import ErrorInvestigacion, Investigador
from .modelos_privados import Movimiento, Usuario
from .presupuesto import SinSaldo


class Caso(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9-]{2,60}$")
    consulta: str = Field(min_length=10)
    jurisdiccion: str = "san_juan"
    # Textos que la respuesta aprobada debería citar, por ejemplo "Ley de Contrato de Trabajo art. 256".
    debe_citar: list[str] = []
    notas: str = ""


class Conjunto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    casos: list[Caso]


def cargar(ruta: Path) -> list[Caso]:
    return Conjunto.model_validate(yaml.safe_load(ruta.read_text("utf-8"))).casos


def _cubre(esperado: str, citadas: list[str]) -> bool:
    """Todas las palabras de lo esperado aparecen en alguna fuente citada (sin tildes ni mayúsculas)."""
    palabras = plano(esperado).replace(".", " ").split()
    return any(all(p in plano(c).replace(".", " ").split() for p in palabras) for c in citadas)


def evaluar(investigador: Investigador, base_privada: Base, usuario: Usuario, casos: list[Caso],
            modo: Literal["investigar", "investigar_profundo", "investigar_intermedio"]) -> list[dict]:
    filas = []
    for caso in casos:
        investigacion_id, inicio = uuid4().hex, time.monotonic()
        fila = {"id": caso.id, "consulta": caso.consulta, "modo": modo, "notas": caso.notas}
        try:
            r = investigador.ejecutar(investigacion_id, usuario,
                                      {"texto": caso.consulta, "modo": modo, "jurisdiccion": caso.jurisdiccion},
                                      lambda *_: None)
        except (ErrorInvestigacion, ErrorIA, SinSaldo) as e:
            fila |= {"estado": "fallida", "error": str(e)}
        else:
            aprobadas = [a for a in r["afirmaciones"] if a["estado"] == "aprobada"]
            citadas = [f"{c.get('titulo', '')} art. {c.get('articulo') or ''}" for c in _fuentes(investigador, aprobadas)]
            fila |= {
                "estado": "completa", "respuesta": [b["texto"] for b in r["respuesta"]],
                "aprobadas": len(aprobadas), "descartadas": len(r["afirmaciones"]) - len(aprobadas),
                "motivos_descarte": sorted({f["codigo"] for a in r["afirmaciones"] for f in a["fallas"]}),
                "fuentes_citadas": citadas,
                "cobertura": {e: _cubre(e, citadas) for e in caso.debe_citar},
            }
        with base_privada.lectura() as s:
            fila["costo_microdolares"] = s.scalar(select(func.coalesce(func.sum(Movimiento.real), 0)).where(
                Movimiento.investigacion_id == investigacion_id, Movimiento.estado == "liquidado"))
        fila["segundos"] = round(time.monotonic() - inicio, 1)
        filas.append(fila)
    return filas


def _fuentes(investigador: Investigador, aprobadas: list[dict]) -> list[dict]:
    salida = []
    for bloque_id in dict.fromkeys(c["bloque_id"] for a in aprobadas for c in a["citas"]):
        c = investigador.corpus.contexto(bloque_id) if bloque_id > 0 else None
        if c:
            salida.append({"titulo": c["fuente"].titulo, "articulo": c["bloque"].articulo})
    return salida


def informe(filas: list[dict], destino: Path, simulado: bool) -> Path:
    """Escribe el informe (Markdown para leer y calificar, JSON para comparar corridas)."""
    destino.mkdir(parents=True, exist_ok=True, mode=0o700)
    nombre = f"{datetime.now():%Y%m%d-%H%M%S}-{filas[0]['modo'] if filas else 'vacio'}"
    (destino / f"{nombre}.json").write_text(json.dumps(filas, ensure_ascii=False, indent=2), "utf-8")
    total = sum(f["costo_microdolares"] for f in filas) / 1_000_000
    lineas = [f"# Evaluación {nombre}", "",
              "> Respuestas simuladas: sirven para probar el circuito, no para evaluar precisión." if simulado else
              "> Calificá cada caso: correcta, parcial o incorrecta, y anotá qué faltó o sobró.", "",
              f"Casos: {len(filas)} · Costo total: US$ {total:.4f}", ""]
    for f in filas:
        lineas += [f"## {f['id']}", "", f"**Consulta:** {f['consulta']}", ""]
        if f["estado"] != "completa":
            lineas += [f"**Falló:** {f['error']}", ""]
        else:
            lineas += ["**Respuesta:**", "", *[f"- {t}" for t in f["respuesta"]], "",
                       f"Aprobadas: {f['aprobadas']} · Descartadas: {f['descartadas']}"
                       + (f" ({', '.join(f['motivos_descarte'])})" if f["motivos_descarte"] else ""), ""]
            for esperado, ok in f["cobertura"].items():
                lineas.append(f"- {'✔' if ok else '✘'} Cita esperada: {esperado}")
        lineas += ["", f"Costo: US$ {f['costo_microdolares'] / 1_000_000:.4f} · {f['segundos']} s", "",
                   "**Calificación de la abogada:** ____________________", "", "**Observaciones:**", "", "---", ""]
    ruta = destino / f"{nombre}.md"
    ruta.write_text("\n".join(lineas), "utf-8")
    return ruta
