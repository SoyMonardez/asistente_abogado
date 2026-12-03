"""Arma la respuesta final. Haiku solo ordena y une; el backend inserta lo aprobado."""
import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, ValidationError

from .compuertas import articulos, fechas, leyes, numeros, plano

MAX_TRANSICION = 160
# Palabras que convierten una transición en opinión jurídica, recomendación o garantía.
_PROHIBIDO = re.compile(
    r"\b(ley|leyes|codigo|articul\w*|art|decreto|fallo|jurisprudencia|tribunal|corte|corresponde\w*|procede\w*|"
    r"debe\w*|puede\w*|podes|podria\w*|tiene\w* derecho|derecho a|oblig\w+|gan\w+|demand\w+|firm\w+|segur\w+|"
    r"garantiz\w+|tranquil\w+|recomiend\w+|conviene|prescri\w+|plazo\w*|indemniz\w+|delito\w*|nul[oa]s?|valid[oa]s?|"
    r"legal\w*|ilegal\w*|siempre|nunca|sin duda\w*|definitiv\w+|vigente\w*|no)\b|https?:|www\.")


@dataclass(frozen=True)
class Aprobada:
    id: str
    tipo: str  # conclusion | sustento | contraria | incertidumbre
    texto: str
    citas: tuple[int, ...] = ()


class _Segmento(BaseModel):
    model_config = ConfigDict(extra="forbid")
    texto: str | None = None
    claim_id: str | None = None


class _Salida(BaseModel):
    model_config = ConfigDict(extra="forbid")
    segmentos: list[_Segmento]


def _transicion_ok(t: str) -> bool:
    p = plano(t)
    return (0 < len(t) <= MAX_TRANSICION and not _PROHIBIDO.search(p)
            and not (leyes(p) or articulos(p) or fechas(p) or numeros(p)))


def _bloque(a: Aprobada) -> dict:
    return {"clase": a.tipo, "claim_id": a.id, "texto": a.texto, "citas": list(a.citas)}


def plantilla(aprobadas: list[Aprobada]) -> list[dict]:
    orden = {"conclusion": 0, "sustento": 1, "contraria": 2, "incertidumbre": 3}
    return [_bloque(a) for a in sorted(aprobadas, key=lambda a: orden[a.tipo])]


def componer(json_haiku: str, aprobadas: list[Aprobada]) -> tuple[list[dict], bool]:
    """Devuelve (bloques, usó_plantilla). Ante cualquier desvío se descarta todo lo de Haiku."""
    por_id = {a.id: a for a in aprobadas}
    try:
        segmentos = _Salida.model_validate_json(json_haiku).segmentos
    except ValidationError:
        return plantilla(aprobadas), True
    salida, usados = [], []
    for s in segmentos:
        if (s.texto is None) == (s.claim_id is None):
            return plantilla(aprobadas), True
        if s.claim_id is not None:
            if s.claim_id not in por_id:
                return plantilla(aprobadas), True
            usados.append(s.claim_id)
            salida.append(_bloque(por_id[s.claim_id]))
        elif _transicion_ok(s.texto.strip()):
            salida.append({"clase": "transicion", "texto": s.texto.strip(), "citas": []})
        else:
            return plantilla(aprobadas), True
    # Cada afirmación aparece exactamente una vez: nada de omitir salvedades ni posiciones contrarias.
    if sorted(usados) != sorted(por_id):
        return plantilla(aprobadas), True
    return salida, False
