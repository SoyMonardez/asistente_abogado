"""Lista de sitios reconocidos (config/fuentes.yaml)."""
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict


class Sitio(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dominio: str
    nombre: str
    jurisdiccion: str
    acceso: Literal["manual", "directo"]
    motivo: str = ""


class Sitios:
    def __init__(self, ruta: Path):
        self.lista = [Sitio(**x) for x in yaml.safe_load(ruta.read_text("utf-8"))["fuentes"]]

    def de(self, url: str | None) -> Sitio | None:
        """Compara el dominio entero: 'infoleg.gob.ar.otro.com' no es InfoLEG."""
        try:
            p = urlsplit(url or "")
            host = (p.hostname or "").lower().rstrip(".")
        except ValueError:
            return None
        if p.scheme not in {"http", "https"} or p.username or p.password:
            return None
        return next((s for s in self.lista if host == s.dominio or host.endswith("." + s.dominio)), None)
