"""Cola de trabajos persistente e idempotente."""
from datetime import timedelta

from sqlalchemy import delete, or_, select

from .db import Base
from .modelos_privados import Audio, EventoTrabajo, Trabajo, Turno, ahora

ARRIENDO = timedelta(minutes=5)
FINALES = {"completado", "fallido", "cancelado"}


class Cola:
    def __init__(self, base: Base):
        self.base = base

    def encolar(self, *, estudio_id: str, usuario_id: str, tipo: str, clave: str, datos: dict,
                resultado_inmediato: dict | None = None) -> Trabajo:
        """Repetir la misma clave devuelve el trabajo existente: no duplica gasto."""
        with self.base.escritura() as s:
            existente = s.scalar(
                select(Trabajo).where(
                    Trabajo.estudio_id == estudio_id, Trabajo.clave_idempotencia == clave
                )
            )
            if existente:
                return existente
            t = Trabajo(estudio_id=estudio_id, usuario_id=usuario_id, tipo=tipo,
                        clave_idempotencia=clave, datos=datos)
            if resultado_inmediato is not None:
                t.resultado, t.estado, t.terminado_en = resultado_inmediato, "completado", ahora()
            s.add(t)
            s.flush()
            if resultado_inmediato is not None:
                s.add(EventoTrabajo(trabajo_id=t.id, tipo="completado"))
                return t
            s.add(EventoTrabajo(trabajo_id=t.id, tipo="encolado"))
            return t

    def tomar(self, worker: str, tipos: list[str]) -> Trabajo | None:
        with self.base.escritura() as s:
            # Un arriendo vencido significa que el worker murió.
            for t in s.scalars(select(Trabajo).where(
                Trabajo.estado == "en_curso", Trabajo.arriendo_hasta < ahora())):
                agotado = t.intentos >= t.max_intentos
                t.estado = "fallido" if agotado else "pendiente"
                t.error = "El proceso se interrumpió" if agotado else None
                t.terminado_en = ahora() if agotado else None
                t.worker = t.arriendo_hasta = None
            s.flush()
            t = s.scalar(select(Trabajo).where(Trabajo.estado == "pendiente", Trabajo.tipo.in_(tipos))
                         .order_by(Trabajo.creado_en).limit(1))
            if t is None:
                return None
            t.estado, t.worker = "en_curso", worker
            t.intentos += 1
            t.arriendo_hasta = ahora() + ARRIENDO
            return t

    def _propio(self, s, trabajo_id: str, worker: str) -> Trabajo | None:
        return s.scalar(select(Trabajo).where(
            Trabajo.id == trabajo_id, Trabajo.worker == worker, Trabajo.estado == "en_curso"))

    def avanzar(self, trabajo_id: str, worker: str, tipo: str, datos: dict | None = None) -> bool:
        """Registra un avance y renueva el arriendo. False: hay que detenerse (cancelado o perdido)."""
        with self.base.escritura() as s:
            t = self._propio(s, trabajo_id, worker)
            if t is None:
                return False
            t.arriendo_hasta = ahora() + ARRIENDO
            s.add(EventoTrabajo(trabajo_id=trabajo_id, tipo=tipo, datos=datos or {}))
            return True

    def terminar(self, trabajo_id: str, worker: str, *, resultado: dict | None = None,
                 error: str | None = None) -> bool:
        with self.base.escritura() as s:
            t = self._propio(s, trabajo_id, worker)
            if t is None:
                return False
            t.estado = "fallido" if error else "completado"
            t.resultado, t.error = resultado, (error or None) and error[:500]
            t.terminado_en, t.arriendo_hasta = ahora(), None
            s.add(EventoTrabajo(trabajo_id=trabajo_id, tipo=t.estado))
            return True

    def cancelar(self, trabajo_id: str, estudio_id: str) -> bool:
        with self.base.escritura() as s:
            t = s.scalar(select(Trabajo).where(
                Trabajo.id == trabajo_id, Trabajo.estudio_id == estudio_id,
                or_(Trabajo.estado == "pendiente", Trabajo.estado == "en_curso")))
            if t is None:
                return False
            t.estado, t.terminado_en, t.arriendo_hasta = "cancelado", ahora(), None
            s.add(EventoTrabajo(trabajo_id=trabajo_id, tipo="cancelado"))
            return True

    def por_clave(self, estudio_id: str, clave: str) -> Trabajo | None:
        with self.base.lectura() as s:
            return s.scalar(select(Trabajo).where(Trabajo.estudio_id == estudio_id,
                                                  Trabajo.clave_idempotencia == clave))

    def listar(self, estudio_id: str, tipo: str, limite: int = 50) -> list[Trabajo]:
        with self.base.lectura() as s:
            return list(s.scalars(select(Trabajo).where(Trabajo.estudio_id == estudio_id, Trabajo.tipo == tipo)
                                  .order_by(Trabajo.creado_en.desc()).limit(limite)))

    def ver(self, trabajo_id: str, estudio_id: str, desde: int = 0) -> tuple[Trabajo, list[EventoTrabajo]] | None:
        with self.base.lectura() as s:
            t = s.scalar(select(Trabajo).where(
                Trabajo.id == trabajo_id, Trabajo.estudio_id == estudio_id))
            if t is None:
                return None
            eventos = s.scalars(select(EventoTrabajo).where(
                EventoTrabajo.trabajo_id == trabajo_id, EventoTrabajo.id > desde)
                .order_by(EventoTrabajo.id)).all()
            return t, list(eventos)


def borrar_trabajos(s, ids: list[str]) -> None:
    """Dentro de una transacción: los trabajos y lo que depende de ellos (avances, audios, turnos).
    Los movimientos de gasto quedan: son la contabilidad."""
    if not ids:
        return
    for modelo, columna in ((Audio, Audio.trabajo_id), (EventoTrabajo, EventoTrabajo.trabajo_id), (Turno, Turno.trabajo_id)):
        s.execute(delete(modelo).where(columna.in_(ids)))
    s.execute(delete(Trabajo).where(Trabajo.id.in_(ids)))
