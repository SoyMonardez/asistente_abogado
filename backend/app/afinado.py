"""Afinado del dictado: de la transcripción literal al mensaje que la abogada quiso escribir.

Un modelo barato saca muletillas y arranques en falso y corrige palabras mal reconocidas. Si el resultado
cambia cifras o negaciones, o se aleja demasiado del original, se usa la transcripción tal cual.
"""
import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .compuertas import plano
from .gasto import Llamador
from .ia import ClienteIA, ErrorIA, texto_de
from .modelos_privados import Usuario
from .presupuesto import Presupuesto, SinSaldo
from .router_modelos import FuncionDeshabilitada, Router

PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "afinar.md"
FORMATO = {"type": "json_schema", "schema": {"type": "object", "additionalProperties": False,
                                             "properties": {"texto": {"type": "string"}}, "required": ["texto"]}}
MIN_PALABRAS = 5  # "hola, ¿me escuchás?" no tiene nada que afinar
_NEGACIONES = re.compile(r"\b(?:no|nunca|jamas|ni|tampoco|sin|nada|nadie|ningun\w*)\b")
_CORRECCIONES = re.compile(r"\b(?:perdon|me equivoque|quise decir|mejor dicho|digo)\b")


class _Salida(BaseModel):
    model_config = ConfigDict(extra="forbid")
    texto: str = Field(min_length=1, max_length=4000)


def conserva(original: str, afinado: str) -> bool:
    """Las cifras del afinado tienen que estar en el original y no se pueden perder negaciones."""
    o, a = plano(original), plano(afinado)
    if not (0.35 <= len(a) / max(len(o), 1) <= 1.25):
        return False
    cifras = re.compile(r"\d+")
    if not set(cifras.findall(a)) <= set(cifras.findall(o)):
        return False
    # Al corregirse ("no, perdón, el jueves") se puede ir un "no"; nunca más de uno por corrección.
    perdidas = len(_NEGACIONES.findall(o)) - len(_NEGACIONES.findall(a))
    return perdidas <= len(_CORRECCIONES.findall(o))


class Afinador:
    def __init__(self, router: Router, presupuesto: Presupuesto, ia: ClienteIA):
        self.router, self.presupuesto, self.ia = router, presupuesto, ia
        self.prompt = PROMPT.read_text("utf-8")

    def afinar(self, usuario: Usuario, texto: str) -> str:
        """Nunca falla: ante cualquier problema devuelve la transcripción literal."""
        if len(texto.split()) < MIN_PALABRAS:
            return texto
        llamar = Llamador(self.router, self.presupuesto, self.ia, usuario)
        try:
            r = llamar("afinar", self.prompt, [{"role": "user", "content": "Transcripción:\n<dictado>\n"
                                                + texto + "\n</dictado>"}], formato=FORMATO)
            afinado = _Salida.model_validate_json(texto_de(r)).texto.strip() if r.fin == "end_turn" else ""
        except (ErrorIA, SinSaldo, FuncionDeshabilitada, ValidationError, json.JSONDecodeError):
            return texto
        return afinado if afinado and conserva(texto, afinado) else texto
