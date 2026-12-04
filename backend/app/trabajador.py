"""Procesos que atienden la cola.

    python -m app.trabajador                          investigaciones y lecturas de imágenes (usan la IA)
    python -m app.trabajador --tipos transcripcion    grabaciones y dictados (Whisper local en modo real)
"""
import argparse
import logging
import os
import signal
import socket
import sys
import time
import traceback

from .archivos import Dictados, ErrorLectura, Lecturas
from .auditoria import auditar
from .busqueda import BuscadorFTS5
from .cola import Cola
from .config import obtener_config
from .corpus import Corpus
from .db import Bases
from .expedientes import Expedientes
from .ia import ErrorIA, crear_ia
from .investigacion import Cancelada, ErrorInvestigacion, Investigador
from .migraciones import migrar
from .modelos_privados import Usuario
from .nombres import ErrorNombre, Nombrador
from .normativa import Normativa, habilitada as normativa_habilitada
from .presupuesto import Presupuesto, SinSaldo
from .router_modelos import FuncionDeshabilitada, Router
from .voz import ErrorTranscripcion, Transcripciones, crear_transcriptor

log = logging.getLogger("trabajador")
# Errores que se le muestran a la abogada tal cual. Cualquier otro se registra y se informa genérico.
INFORMABLES = (ErrorInvestigacion, ErrorIA, ErrorTranscripcion, ErrorLectura, ErrorNombre, SinSaldo, FuncionDeshabilitada)


class Trabajador:
    def __init__(self, bases: Bases, cola: Cola, investigador: Investigador | None, nombre: str,
                 transcripciones: Transcripciones | None = None, lecturas: Lecturas | None = None,
                 dictados: Dictados | None = None, nombrador: Nombrador | None = None):
        self.bases, self.cola, self.investigador, self.nombre = bases, cola, investigador, nombre
        self.transcripciones, self.lecturas, self.dictados = transcripciones, lecturas, dictados
        self.nombrador = nombrador

    @property
    def tipos(self) -> dict:
        manejadores = {"investigacion": self.investigador, "transcripcion": self.transcripciones,
                       "lectura": self.lecturas, "dictado": self.dictados, "nombrar": self.nombrador}
        return {tipo: m.ejecutar for tipo, m in manejadores.items() if m is not None}

    def procesar_uno(self) -> bool:
        """False si no había nada para hacer."""
        manejadores = self.tipos
        t = self.cola.tomar(self.nombre, list(manejadores))
        if t is None:
            return False
        with self.bases.privada.lectura() as s:
            usuario = s.get(Usuario, t.usuario_id)

        def avisar(tipo: str, datos: dict | None = None) -> None:
            # También renueva el arriendo. Si se canceló o lo tomó otro proceso, hay que frenar.
            if not self.cola.avanzar(t.id, self.nombre, tipo, datos):
                raise Cancelada

        resultado = error = None
        try:
            resultado = manejadores[t.tipo](t.id, usuario, t.datos, avisar)
        except Cancelada:
            return True
        except INFORMABLES as e:
            error = str(e)
        except Exception as e:  # noqa: BLE001
            # Solo el tipo y la traza: el mensaje podría traer texto de la consulta.
            log.error("Falló el trabajo %s (%s)\n%s", t.id, type(e).__name__,
                      "".join(traceback.format_tb(e.__traceback__)))
            error = "Falló el trabajo. Se puede volver a intentar."
        if self.cola.terminar(t.id, self.nombre, resultado=resultado, error=error):
            with self.bases.privada.escritura() as s:
                auditar(s, f"{t.tipo}_terminada", estudio_id=t.estudio_id, usuario_id=t.usuario_id,
                        objeto=t.id, detalle={"estado": "fallido" if error else "completado"})
        return True


def main(argv: list[str] | None = None) -> None:
    a = argparse.ArgumentParser(prog="python -m app.trabajador")
    a.add_argument("--tipos", default="investigacion", help="investigacion, transcripcion o ambos separados por coma")
    tipos = set(a.parse_args(argv).tipos.split(","))
    if not tipos <= {"investigacion", "transcripcion"}:
        sys.exit("Tipos válidos: investigacion, transcripcion")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = obtener_config()
    router = Router(config.config_dir / "modelos.yaml")
    try:
        ia = crear_ia(config.modo_ia, router, config.clave("anthropic_api_key")) if "investigacion" in tipos else None
        transcriptor = (crear_transcriptor(config.modo_transcripcion, config.modelo_whisper)
                        if "transcripcion" in tipos else None)
    except (ErrorIA, ErrorTranscripcion) as e:
        sys.exit(str(e))
    bases = Bases(config.carpeta, config.clave_db.get_secret_value())
    migrar(bases)
    presupuesto = Presupuesto(bases.privada, router)
    if n := presupuesto.recuperar_colgados():
        log.info("%d reservas de un proceso anterior pasaron a gasto", n)
    expedientes = Expedientes(bases.privada)
    corpus = Corpus(bases.publica)
    # Con la IA simulada no se sale a internet: las pruebas no dependen del sitio oficial.
    normativa = (Normativa(bases.publica, corpus)
                 if ia and not ia.simulado and normativa_habilitada(config.config_dir) else None)
    investigador = Investigador(corpus=corpus, buscador=BuscadorFTS5(bases.publica), router=router,
                                presupuesto=presupuesto, ia=ia, expedientes=expedientes,
                                normativa=normativa) if ia else None
    transcripciones = Transcripciones(bases.privada, expedientes, transcriptor) if transcriptor else None
    lecturas = Lecturas(expedientes, router, presupuesto, ia) if ia else None
    dictados = Dictados(bases.privada, transcriptor) if transcriptor else None
    nombrador = Nombrador(bases.privada, expedientes, router, presupuesto, ia) if ia else None
    trabajador = Trabajador(bases, Cola(bases.privada), investigador, f"{socket.gethostname()}-{os.getpid()}",
                            transcripciones, lecturas, dictados, nombrador)
    seguir = True

    def parar(*_):
        nonlocal seguir
        seguir = False

    signal.signal(signal.SIGTERM, parar)
    signal.signal(signal.SIGINT, parar)
    log.info("Atendiendo %s (IA %s, transcripción %s)", ", ".join(sorted(tipos)), config.modo_ia,
             config.modo_transcripcion)
    while seguir:
        if not trabajador.procesar_uno():
            time.sleep(1)


if __name__ == "__main__":
    main()
