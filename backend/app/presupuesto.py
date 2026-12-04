"""Gasto: se reserva el peor caso antes de llamar y se ajusta con el uso informado."""
from dataclasses import asdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .db import Base
from .modelos_privados import AlertaGasto, Bolsa, Movimiento, Usuario, ahora
from .router_modelos import Router, Uso, micro

ZONA = ZoneInfo("America/Argentina/San_Juan")
INVESTIGACIONES = ("investigar", "investigar_profundo", "investigar_intermedio", "analizar")


class SinSaldo(Exception):
    """Frena solo lo pago (una consulta que se pasa de su tope): notas, agenda, fuentes y grabaciones siguen."""


def inicio_del_dia() -> datetime:
    """Medianoche de San Juan, en UTC sin zona como el resto de las fechas."""
    local = datetime.combine(datetime.now(ZONA).date(), time.min, ZONA)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


# Reservado cuenta como gastado hasta que se conoce el uso real.
_COMPROMETIDO = func.coalesce(func.sum(case(
    (Movimiento.estado == "liquidado", Movimiento.real),
    (Movimiento.estado == "reservado", Movimiento.reservado), else_=0)), 0)


class Presupuesto:
    def __init__(self, base: Base, router: Router):
        self.base, self.router, self.reglas = base, router, router.catalogo.presupuesto

    def crear_bolsas(self, estudio_id: str) -> None:
        with self.base.escritura() as s:
            for nombre, usd in self.reglas.bolsas_usd.items():
                if not s.scalar(select(Bolsa).where(Bolsa.estudio_id == estudio_id, Bolsa.nombre == nombre)):
                    tope = self.reglas.tope_diario_usd.get(nombre)
                    s.add(Bolsa(estudio_id=estudio_id, nombre=nombre, total=micro(usd),
                                tope_diario=None if tope is None else micro(tope)))

    @staticmethod
    def bolsa_de(usuario: Usuario) -> str:
        """La bolsa la decide el servidor por el rol: una prueba interna no gasta lo de la abogada."""
        return "abogada" if usuario.rol == "abogada" else "interna"

    def reservar(self, usuario: Usuario, funcion: str, peor_caso: int, *,
                 investigacion_id: str | None = None, modo: str | None = None,
                 voz: bool = False) -> str:
        if peor_caso <= 0:
            raise ValueError("La reserva debe ser positiva")
        nombre = "voz" if voz else self.bolsa_de(usuario)
        with self.base.escritura() as s:
            bolsa = s.scalar(select(Bolsa).where(
                Bolsa.estudio_id == usuario.estudio_id, Bolsa.nombre == nombre))
            if bolsa is None:
                raise SinSaldo("No hay presupuesto configurado")
            # El total de la bolsa es una referencia para avisar (50, 80 y 100 %), no un freno: quien usa la
            # herramienta no se queda sin ella a mitad del día. El único freno es el de cada consulta, para que una
            # falla no gaste de más. Un tope diario solo se aplica si se configura (por defecto no hay).
            tope_diario = self.reglas.tope_diario_usd.get(nombre)
            if tope_diario is not None and (s.scalar(select(_COMPROMETIDO).where(
                    Movimiento.bolsa_id == bolsa.id, Movimiento.en >= inicio_del_dia())) + peor_caso > micro(tope_diario)):
                raise SinSaldo("Se alcanzó el límite de hoy")
            if investigacion_id and modo in self.reglas.tope_investigacion_usd:
                usado = s.scalar(select(_COMPROMETIDO).where(Movimiento.investigacion_id == investigacion_id))
                if usado + peor_caso > micro(self.reglas.tope_investigacion_usd[modo]):
                    raise SinSaldo("La investigación alcanzó su límite")
            m = Movimiento(bolsa_id=bolsa.id, funcion=funcion, investigacion_id=investigacion_id,
                           estado="reservado", reservado=peor_caso)
            s.add(m)
            s.flush()
            return m.id

    def liquidar(self, movimiento_id: str, modelo: str, uso: Uso) -> int:
        return self._cerrar(movimiento_id, self.router.costo(modelo, uso), modelo, asdict(uso))

    def liquidar_monto(self, movimiento_id: str, microdolares: int, uso: dict) -> int:
        """Para voz, que se cobra por minuto."""
        return self._cerrar(movimiento_id, microdolares, None, uso)

    def liquidar_incierto(self, movimiento_id: str) -> int:
        """Corte sin respuesta: pudo cobrarse, así que se asume el peor caso."""
        return self._cerrar(movimiento_id, None, None, {"incierto": True})

    def liberar(self, movimiento_id: str) -> None:
        """Solo si es seguro que la llamada no se hizo."""
        with self.base.escritura() as s:
            m = s.get(Movimiento, movimiento_id)
            if m is not None and m.estado == "reservado":
                m.estado, m.real = "liberado", 0

    def _cerrar(self, movimiento_id: str, real: int | None, modelo: str | None, uso: dict) -> int:
        with self.base.escritura() as s:
            m = s.get(Movimiento, movimiento_id)
            if m is None or m.estado != "reservado":
                raise ValueError("El movimiento no está reservado")
            m.real = m.reservado if real is None else real
            m.estado, m.modelo, m.uso = "liquidado", modelo, uso
            s.flush()
            self._alertar(s, m.bolsa_id)
            return m.real

    def _alertar(self, s: Session, bolsa_id: str) -> None:
        bolsa = s.get(Bolsa, bolsa_id)
        gastado = s.scalar(select(func.coalesce(func.sum(Movimiento.real), 0)).where(
            Movimiento.bolsa_id == bolsa_id, Movimiento.estado == "liquidado"))
        ya = set(s.scalars(select(AlertaGasto.umbral).where(AlertaGasto.bolsa_id == bolsa_id)))
        for umbral in self.reglas.alertas:
            if umbral not in ya and gastado * 100 >= bolsa.total * umbral:
                s.add(AlertaGasto(bolsa_id=bolsa_id, umbral=umbral))

    def recuperar_colgados(self, antiguedad: timedelta = timedelta(minutes=30)) -> int:
        """Al arrancar: reservas viejas de un proceso caído pasan a gasto, no a saldo libre."""
        with self.base.lectura() as s:
            ids = s.scalars(select(Movimiento.id).where(
                Movimiento.estado == "reservado", Movimiento.en < ahora() - antiguedad)).all()
        for i in ids:
            self.liquidar_incierto(i)
        return len(ids)

    def resumen(self, estudio_id: str) -> list[dict]:
        with self.base.lectura() as s:
            salida = []
            for b in s.scalars(select(Bolsa).where(Bolsa.estudio_id == estudio_id).order_by(Bolsa.nombre)):
                por_funcion = s.execute(select(
                    Movimiento.funcion, func.count(), func.sum(Movimiento.real)
                ).where(Movimiento.bolsa_id == b.id, Movimiento.estado == "liquidado")
                 .group_by(Movimiento.funcion)).all()
                # Costo por investigación: todas las llamadas de cada consulta que llegó a investigar (la charla
                # previa, la verificación y la redacción incluidas). Las charlas solas cuestan centavos y van aparte.
                investigadas = select(Movimiento.investigacion_id).where(
                    Movimiento.bolsa_id == b.id, Movimiento.funcion.in_(INVESTIGACIONES)).distinct()
                consultas = s.execute(select(func.count(func.distinct(Movimiento.investigacion_id)),
                                             func.coalesce(func.sum(Movimiento.real), 0))
                                      .where(Movimiento.bolsa_id == b.id, Movimiento.estado == "liquidado",
                                             Movimiento.investigacion_id.in_(investigadas))).one()
                salida.append({
                    "bolsa": b.nombre, "total": b.total,
                    "comprometido": s.scalar(select(_COMPROMETIDO).where(Movimiento.bolsa_id == b.id)),
                    "hoy": s.scalar(select(_COMPROMETIDO).where(Movimiento.bolsa_id == b.id,
                                                                Movimiento.en >= inicio_del_dia())),
                    "investigaciones": {"cantidad": consultas[0], "costo": consultas[1]},
                    "por_funcion": {f: {"llamadas": n, "costo": c} for f, n, c in por_funcion},
                    "alertas": list(s.scalars(select(AlertaGasto.umbral).where(
                        AlertaGasto.bolsa_id == b.id).order_by(AlertaGasto.umbral))),
                })
            return salida
