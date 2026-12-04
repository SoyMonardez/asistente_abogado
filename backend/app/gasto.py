"""Toda llamada a la IA pasa por acá: se reserva el peor caso, se llama y se liquida con el uso real."""
import json

from .ia import ClienteIA, ErrorIA, Respuesta
from .modelos_privados import Usuario
from .presupuesto import Presupuesto
from .router_modelos import Router


class Llamador:
    def __init__(self, router: Router, presupuesto: Presupuesto, ia: ClienteIA, usuario: Usuario, *,
                 investigacion_id: str | None = None, modo: str | None = None):
        self.router, self.presupuesto, self.ia, self.usuario = router, presupuesto, ia, usuario
        self.investigacion_id, self.modo = investigacion_id, modo

    def __call__(self, funcion: str, sistema: str, mensajes: list[dict], *, herramientas=None, formato=None,
                 tokens: int | None = None) -> Respuesta:
        f = self.router.funcion(funcion)
        if tokens is None:
            # Conservador: ~2 caracteres por token, todo a precio de escritura de caché.
            tokens = len(json.dumps([sistema, mensajes, herramientas, formato], ensure_ascii=False, default=str)) // 2 + 500
        mov = self.presupuesto.reservar(self.usuario, funcion, self.router.peor_caso(funcion, tokens),
                                        investigacion_id=self.investigacion_id, modo=self.modo)
        try:
            r = self.ia.llamar(funcion, sistema=sistema, mensajes=mensajes, herramientas=herramientas, formato=formato)
        except Exception as ex:
            # Simulado o rechazo seguro: no hubo cobro. Lo demás pudo cobrarse aunque no haya respuesta.
            seguro = self.ia.simulado or getattr(ex, "sin_cobro", False)
            (self.presupuesto.liberar if seguro else self.presupuesto.liquidar_incierto)(mov)
            raise
        if self.ia.simulado:
            self.presupuesto.liberar(mov)
        else:
            self.presupuesto.liquidar(mov, f.modelo, r.uso)
        if r.fin == "refusal":
            raise ErrorIA("El modelo no quiso responder esta consulta")
        return r
