"""Configuración. Las claves se leen del entorno o de .env, nunca del código."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parents[2]


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ASISTENTE_", env_file=RAIZ / ".env", extra="ignore"
    )

    entorno: Literal["demo", "real"] = "demo"
    modo_ia: Literal["simulado", "real"] = "simulado"
    datos: Path = RAIZ / "datos"
    copias: Path = RAIZ / "copias"  # guardar la clave en otro lugar, nunca junto a las copias
    config_dir: Path = RAIZ / "config"
    clave_db: SecretStr
    cookie_segura: bool = True
    origenes: list[str] = ["http://localhost:5173"]
    sesion_horas: int = 12
    # Claves de proveedores: llevan su nombre de siempre, sin el prefijo ASISTENTE_.
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    elevenlabs_api_key: SecretStr | None = Field(default=None, validation_alias="ELEVENLABS_API_KEY")
    # simulado = audio de prueba armado por código, sin gastar. real = ElevenLabs.
    modo_voz: Literal["simulado", "real"] = "simulado"
    voz_id: str = ""  # voz de ElevenLabs elegida para la demo
    # simulado = transcripción de prueba. real = Whisper en el propio servidor (el audio no sale).
    modo_transcripcion: Literal["simulado", "real"] = "simulado"
    modelo_whisper: str = "small"
    modelo_conversacion: str = "parakeet"

    @field_validator("anthropic_api_key", "elevenlabs_api_key", mode="before")
    @classmethod
    def _vacia_es_nada(cls, v):
        return v or None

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

    def clave(self, nombre: str) -> str | None:
        valor = getattr(self, nombre)
        return valor.get_secret_value() if valor else None

    @property
    def carpeta(self) -> Path:
        """Cada entorno tiene su propia carpeta, para que nunca compartan base."""
        return self.datos / self.entorno


@lru_cache
def obtener_config() -> Config:
    return Config()
