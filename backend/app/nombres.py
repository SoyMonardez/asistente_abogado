"""Nombres que propone la IA para chats y proyectos (expedientes). Es solo una etiqueta: no afirma nada
jurídico, así que no pasa por las compuertas; igual se limpia y se acota."""
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from .db import Base
from .expedientes import Expedientes
from .gasto import Llamador
from .ia import ClienteIA, texto_de
from .investigacion import PROMPTS, _con_datos, _objeto
from .modelos_privados import Conversacion, DocumentoExpediente, Expediente, Trabajo, Turno, Usuario
from .presupuesto import Presupuesto
from .router_modelos import Router

CHAT_NUEVO = "Chat nuevo"
PROYECTO_NUEVO = "Caso nuevo"
# Los creados antes de que los proyectos pasaran a llamarse casos.
SIN_NOMBRE = {PROYECTO_NUEVO, "Proyecto nuevo"}
MAX_NOMBRE = 80
MAX_CONTEXTO = 4000
FORMATO_NOMBRE = {"type": "json_schema", "schema": _objeto({"nombre": {"type": "string"}})}


class ErrorNombre(Exception):
    pass


class _Nombre(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nombre: str = Field(min_length=1, max_length=200)


def limpiar(nombre: str) -> str:
    """Una línea, sin comillas ni punto final, y corta."""
    n = re.sub(r"\s+", " ", nombre).strip().strip("\"'«»“”.").strip()
    return n[:MAX_NOMBRE].rstrip() or ""


class Nombrador:
    def __init__(self, base: Base, expedientes: Expedientes, router: Router, presupuesto: Presupuesto, ia: ClienteIA):
        self.base, self.expedientes, self.router, self.presupuesto, self.ia = base, expedientes, router, presupuesto, ia
        self.prompt = (PROMPTS / "nombrar.md").read_text("utf-8")

    def ejecutar(self, trabajo_id: str, usuario: Usuario, datos: dict, avisar) -> dict:
        tipo, objeto_id, auto = datos["tipo"], datos["id"], datos.get("auto", False)
        contexto = self._contexto(usuario.estudio_id, tipo, objeto_id)
        if not contexto.strip():
            raise ErrorNombre("Todavía no hay contenido para ponerle nombre")
        avisar("nombrando", {"tipo": tipo})
        llamar = Llamador(self.router, self.presupuesto, self.ia, usuario, investigacion_id=trabajo_id)
        r = llamar("nombrar", self.prompt,
                   [{"role": "user", "content": _con_datos("Proponé un nombre.", {"tipo": tipo, "contenido": contexto})}],
                   formato=FORMATO_NOMBRE)
        try:
            nombre = limpiar(_Nombre.model_validate_json(texto_de(r)).nombre) if r.fin == "end_turn" else ""
        except ValidationError:
            nombre = ""
        if len(nombre) < 3:
            raise ErrorNombre("La IA no propuso un nombre válido")
        with self.base.escritura() as s:
            if tipo == "conversacion":
                o = s.scalar(select(Conversacion).where(Conversacion.id == objeto_id, Conversacion.estudio_id == usuario.estudio_id))
                campo, por_defecto = "titulo", CHAT_NUEVO
            else:
                o = s.scalar(select(Expediente).where(Expediente.id == objeto_id, Expediente.estudio_id == usuario.estudio_id))
                campo, por_defecto = "caratula", PROYECTO_NUEVO
            if o is None:
                raise ErrorNombre("Ya no existe")
            # Automático: solo si nadie le puso nombre mientras tanto.
            if auto and getattr(o, campo) not in ({por_defecto} | (SIN_NOMBRE if tipo != "conversacion" else set())):
                return {"nombre": getattr(o, campo), "cambiado": False}
            setattr(o, campo, nombre)
        return {"nombre": nombre, "cambiado": True}

    def _contexto(self, estudio_id: str, tipo: str, objeto_id: str) -> str:
        with self.base.lectura() as s:
            if tipo == "conversacion":
                preguntas = s.scalars(select(Trabajo.datos).join(Turno, Turno.trabajo_id == Trabajo.id)
                                      .where(Turno.conversacion_id == objeto_id, Trabajo.estudio_id == estudio_id)
                                      .order_by(Turno.id).limit(3)).all()
                return "\n".join(f"Pregunta: {d.get('texto', '')}" for d in preguntas)[:MAX_CONTEXTO]
            e = s.scalar(select(Expediente).where(Expediente.id == objeto_id, Expediente.estudio_id == estudio_id))
            if e is None:
                return ""
            docs = s.scalars(select(DocumentoExpediente).where(DocumentoExpediente.expediente_id == e.id)
                             .order_by(DocumentoExpediente.creado_en)).all()
        partes = [f"Documento: {d.nombre}" + (f" ({d.avisos[0]})" if d.formato == "whatsapp" and d.avisos else "") for d in docs]
        partes += [p["texto"] for p in self.expedientes.pasajes(estudio_id, objeto_id)[:40]]
        return "\n".join(partes)[:MAX_CONTEXTO]
