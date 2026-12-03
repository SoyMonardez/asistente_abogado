"""Registro de acciones. No se guardan textos del caso, solo identificadores."""
from sqlalchemy.orm import Session

from .modelos_privados import Auditoria


def auditar(s: Session, accion: str, *, estudio_id: str | None = None, usuario_id: str | None = None,
            objeto: str | None = None, detalle: dict | None = None) -> None:
    s.add(Auditoria(estudio_id=estudio_id, usuario_id=usuario_id, accion=accion,
                    objeto=objeto, detalle=detalle or {}))
