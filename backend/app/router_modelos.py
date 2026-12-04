"""Router central: traduce una función de la aplicación a proveedor, modelo, esfuerzo y precio."""
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator


class FuncionDeshabilitada(Exception):
    pass


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Tramo(_Estricto):
    hasta: int | None = None
    entrada: float
    salida: float
    cache_lectura: float
    cache_escritura: float


class Modelo(_Estricto):
    proveedor: str
    tramos: list[Tramo]


class Funcion(_Estricto):
    modelo: str
    esfuerzo: Literal["low", "medium", "high", "xhigh", "max"]
    max_salida: int
    cache: list[Literal["prompt", "fuentes_publicas"]] = []  # nunca datos del expediente
    habilitado: bool = True
    motivo: str | None = None


class Presupuesto(_Estricto):
    bolsas_usd: dict[Literal["interna", "abogada", "voz"], float]
    tope_diario_usd: dict[Literal["interna", "abogada", "voz"], float] = {}  # vacío: sin tope diario
    tope_investigacion_usd: dict[str, float]
    alertas: list[int]


class ConfigVoz(_Estricto):
    modelo_tts: str
    modelo_tts_vivo: str | None = None  # conversación por voz: el más rápido en empezar a hablar
    usd_por_mil_caracteres: float
    max_caracteres: int


class Catalogo(_Estricto):
    modelos: dict[str, Modelo]
    busqueda_web_usd: float
    funciones: dict[str, Funcion]
    voz: ConfigVoz
    respaldo_automatico: Literal[False]  # el plan lo prohíbe
    presupuesto: Presupuesto

    @model_validator(mode="after")
    def _modelos_existen(self) -> "Catalogo":
        for nombre, f in self.funciones.items():
            if f.modelo not in self.modelos:
                raise ValueError(f"La función {nombre} usa un modelo desconocido: {f.modelo}")
        return self


@dataclass(frozen=True)
class Uso:
    entrada: int = 0
    salida: int = 0  # incluye razonamiento: se cobra como salida
    razonamiento: int | None = None  # solo si el proveedor lo informa
    cache_lectura: int = 0
    cache_escritura: int = 0
    busquedas_web: int = 0


def micro(usd: float) -> int:
    """USD a microdólares, siempre hacia arriba."""
    return math.ceil(round(usd * 1_000_000, 4))


class Router:
    def __init__(self, ruta: Path):
        self.catalogo = Catalogo.model_validate(yaml.safe_load(ruta.read_text("utf-8")))

    def funcion(self, nombre: str) -> Funcion:
        f = self.catalogo.funciones[nombre]
        if not f.habilitado:
            raise FuncionDeshabilitada(f.motivo or nombre)
        return f

    def _tramo(self, modelo: str, entrada_total: int) -> Tramo:
        for t in self.catalogo.modelos[modelo].tramos:
            if t.hasta is None or entrada_total <= t.hasta:
                return t
        raise ValueError(f"Sin tramo de precio para {modelo}")

    def costo(self, modelo: str, uso: Uso) -> int:
        t = self._tramo(modelo, uso.entrada + uso.cache_lectura + uso.cache_escritura)
        tokens = (uso.entrada * t.entrada + uso.salida * t.salida
                  + uso.cache_lectura * t.cache_lectura + uso.cache_escritura * t.cache_escritura)
        return micro(tokens / 1_000_000 + uso.busquedas_web * self.catalogo.busqueda_web_usd)

    def peor_caso(self, nombre: str, tokens_entrada: int, busquedas: int = 0) -> int:
        """Toda la entrada a precio de escritura de caché y la salida completa."""
        f = self.funcion(nombre)
        return self.costo(f.modelo, Uso(salida=f.max_salida, cache_escritura=tokens_entrada,
                                        busquedas_web=busquedas))

    def parametros(self, nombre: str) -> dict[str, Any]:
        """Parámetros comunes de la llamada. El razonamiento se regula con esfuerzo."""
        f = self.funcion(nombre)
        return {"model": f.modelo, "max_tokens": f.max_salida, "output_config": {"effort": f.esfuerzo}}
