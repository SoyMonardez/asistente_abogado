"""Configuración. Las claves se leen del entorno o de .env, nunca del código."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parents[2]


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ASISTENTE_", env_file=RAIZ / ".env", extra="ignore"
    )

    entorno: Literal["demo", "real"] = "demo"
    modo_ia: Literal["simulado", "real"] = "simulado"
    datos: Path = RAIZ / "datos"
    config_dir: Path = RAIZ / "config"
    clave_db: SecretStr
    cookie_segura: bool = True
    origenes: list[str] = ["http://localhost:5173"]
    sesion_horas: int = 12

    @field_validator("clave_db")
    @classmethod
    def _clave_hex(cls, v: SecretStr) -> SecretStr:
        crudo = v.get_secret_value()
        if len(crudo) != 64 or any(c not in "0123456789abcdefABCDEF" for c in crudo):
            raise ValueError("ASISTENTE_CLAVE_DB debe tener 64 caracteres hexadecimales")
        return v

    @model_validator(mode="after")
    def _real_apagado(self) -> "Config":
        # Corte del plan: los datos reales no se habilitan en esta etapa.
        if self.entorno == "real":
            raise ValueError(
                "El entorno 'real' está deshabilitado hasta completar la revisión "
                "de proveedores, consentimientos y transferencia de datos."
            )
        return self

    @property
    def carpeta(self) -> Path:
        """Cada entorno tiene su propia carpeta, para que nunca compartan base."""
        return self.datos / self.entorno


@lru_cache
def obtener_config() -> Config:
    return Config()
