"""Chat con el asistente, suelto o dentro de un expediente. Saludos y dudas de uso se charlan; lo jurídico es
una investigación completa y pasa por las mismas compuertas. Lo ya respondido viaja como contexto, nunca como fuente."""
from sqlalchemy import delete, select

from .cola import Cola, borrar_trabajos
from .db import Base
from .investigacion import charla_breve, resultado_charla
from .modelos_privados import Conversacion, Trabajo, Turno, Usuario

MAX_RESPUESTA_HISTORIAL = 1500
CLASES_AFIRMADAS = {"conclusion", "sustento", "contraria"}


class Conversaciones:
    def __init__(self, base: Base, cola: Cola):
        self.base, self.cola = base, cola

    def crear(self, usuario: Usuario, *, expediente_id: str | None, titulo: str) -> Conversacion:
        with self.base.escritura() as s:
            c = Conversacion(estudio_id=usuario.estudio_id, usuario_id=usuario.id, expediente_id=expediente_id,
                             titulo=titulo.strip()[:200] or "Conversación")
            s.add(c)
            s.flush()
            return c

    def obtener(self, estudio_id: str, conversacion_id: str) -> Conversacion | None:
        with self.base.lectura() as s:
            return s.scalar(select(Conversacion).where(Conversacion.id == conversacion_id,
                                                       Conversacion.estudio_id == estudio_id))

    def listar(self, estudio_id: str, expediente_id: str | None = None) -> list[Conversacion]:
        q = select(Conversacion).where(Conversacion.estudio_id == estudio_id).order_by(Conversacion.creada_en.desc())
        if expediente_id:
            q = q.where(Conversacion.expediente_id == expediente_id)
        with self.base.lectura() as s:
            return list(s.scalars(q))

    def turnos(self, conversacion_id: str) -> list[Trabajo]:
        with self.base.lectura() as s:
            return list(s.scalars(select(Trabajo).join(Turno, Turno.trabajo_id == Trabajo.id)
                                  .where(Turno.conversacion_id == conversacion_id).order_by(Turno.id)))

    def historial(self, conversacion_id: str) -> list[dict]:
        """Lo preguntado y lo que se respondió ya verificado (sin transiciones, avisos ni preguntas pendientes)."""
        salida = []
        for t in self.turnos(conversacion_id):
            if t.estado != "completado" or not t.resultado:
                continue
            if t.resultado.get("modo") == "charla":
                salida.append({"pregunta": t.datos["texto"], "charla": True,
                               "respuesta": " ".join(b["texto"] for b in t.resultado["respuesta"])[:MAX_RESPUESTA_HISTORIAL]})
                continue
            respuesta = " ".join(b["texto"] for b in t.resultado["respuesta"] if b["clase"] in CLASES_AFIRMADAS)
            salida.append({"pregunta": t.datos["texto"],
                           "respuesta": respuesta[:MAX_RESPUESTA_HISTORIAL] or "No se encontró respaldo para responder."})
        return salida

    def preguntar(self, usuario: Usuario, c: Conversacion, *, texto: str, clave: str, modo: str,
                  jurisdiccion: str, voz: bool = False) -> Trabajo:
        saludo = charla_breve(texto)
        t = self.cola.encolar(estudio_id=usuario.estudio_id, usuario_id=usuario.id, tipo="investigacion", clave=clave,
                              datos={"texto": texto, "modo": modo, "jurisdiccion": jurisdiccion, "voz": voz,
                                     "expediente_id": c.expediente_id, "conversacion_id": c.id,
                                     "historial": [] if saludo else self.historial(c.id)},
                              resultado_inmediato=resultado_charla(saludo) if saludo else None)
        with self.base.escritura() as s:
            if s.scalar(select(Turno).where(Turno.trabajo_id == t.id)) is None:
                s.add(Turno(conversacion_id=c.id, trabajo_id=t.id))
        return t

    def renombrar(self, estudio_id: str, conversacion_id: str, titulo: str) -> bool:
        with self.base.escritura() as s:
            c = s.scalar(select(Conversacion).where(Conversacion.id == conversacion_id, Conversacion.estudio_id == estudio_id))
            if c is None:
                return False
            c.titulo = titulo.strip()[:200]
            return True

    def mover(self, estudio_id: str, conversacion_id: str, expediente_id: str | None) -> bool:
        with self.base.escritura() as s:
            c = s.scalar(select(Conversacion).where(Conversacion.id == conversacion_id, Conversacion.estudio_id == estudio_id))
            if c is None:
                return False
            c.expediente_id = expediente_id
            return True

    def eliminar(self, estudio_id: str, conversacion_id: str) -> bool:
        """El chat y sus preguntas con sus respuestas. No se puede deshacer."""
        with self.base.escritura() as s:
            c = s.scalar(select(Conversacion).where(Conversacion.id == conversacion_id, Conversacion.estudio_id == estudio_id))
            if c is None:
                return False
            ids = list(s.scalars(select(Turno.trabajo_id).where(Turno.conversacion_id == c.id)))
            s.execute(delete(Turno).where(Turno.conversacion_id == c.id))
            borrar_trabajos(s, ids)
            s.delete(c)
            return True
