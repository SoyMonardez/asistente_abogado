"""Voz: lectura de respuestas aprobadas y transcripción de grabaciones del expediente.

La lectura solo usa lo que ya pasó los controles. La transcripción corre en el propio servidor
(Whisper): el audio de una entrevista no sale a ningún proveedor.
"""
import hashlib
import io
import wave
import re
from threading import Event, Lock
from collections.abc import Callable, Iterator

import httpx
from sqlalchemy import select

from .db import Base
from .expedientes import Expedientes
from .modelos_privados import Audio, Expediente, Grabacion, Usuario
from .presupuesto import Presupuesto
from .router_modelos import ConfigVoz, micro


class ErrorVoz(Exception):
    def __init__(self, mensaje: str, *, sin_cobro: bool = False):
        super().__init__(mensaje)
        self.sin_cobro = sin_cobro


class ErrorTranscripcion(Exception):
    pass


# --- lectura -----------------------------------------------------------------
class VozSimulada:
    """Silencio de duración proporcional al texto: prueba el circuito sin gastar."""

    simulado = True

    def sintetizar(self, texto: str) -> tuple[bytes, str]:
        segundos = min(30, max(1, len(texto) // 15))
        salida = io.BytesIO()
        with wave.open(salida, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(1)
            w.setframerate(8000)
            w.writeframes(b"\x80" * 8000 * segundos)
        return salida.getvalue(), "audio/wav"


class VozElevenLabs:
    simulado = False
    URL = "https://api.elevenlabs.io/v1/text-to-speech/{voz}"

    def __init__(self, api_key: str, voz_id: str, modelo: str, cliente: httpx.Client | None = None):
        self.api_key, self.voz_id, self.modelo = api_key, voz_id, modelo
        self.cliente = cliente or httpx.Client(timeout=120)

    def sintetizar(self, texto: str, modelo: str | None = None) -> tuple[bytes, str]:
        try:
            r = self.cliente.post(self.URL.format(voz=self.voz_id),
                                  json={"text": texto, "model_id": modelo or self.modelo},
                                  headers={"xi-api-key": self.api_key, "accept": "audio/mpeg"})
        except httpx.HTTPError:
            raise ErrorVoz("No se pudo conectar con el servicio de voz. Se puede volver a intentar.") from None
        _revisar(r.status_code)
        return r.content, r.headers.get("content-type", "audio/mpeg").split(";")[0]

    def transmitir(self, texto: str, modelo: str | None = None) -> Iterator[bytes]:
        """El audio en trozos a medida que se genera: empieza a sonar antes de que esté entero."""
        try:
            with self.cliente.stream("POST", self.URL.format(voz=self.voz_id) + "/stream",
                                     params={"output_format": "mp3_44100_128"},
                                     json={"text": texto, "model_id": modelo or self.modelo},
                                     headers={"xi-api-key": self.api_key, "accept": "audio/mpeg"}) as r:
                _revisar(r.status_code)
                yield from (trozo for trozo in r.iter_bytes() if trozo)
        except httpx.HTTPError:
            raise ErrorVoz("Se cortó la conexión con el servicio de voz. Se puede volver a intentar.") from None


def _revisar(estado: int) -> None:
    if estado in (401, 403):
        raise ErrorVoz("La clave del servicio de voz no es válida.", sin_cobro=True)
    if estado == 429:
        raise ErrorVoz("El servicio de voz está saturado. Probá en unos minutos.", sin_cobro=True)
    if estado >= 400:
        raise ErrorVoz("El servicio de voz no respondió bien.", sin_cobro=estado < 500)


def crear_voz(modo: str, api_key: str | None, voz_id: str, conf: ConfigVoz):
    if modo == "simulado":
        return VozSimulada()
    if not (api_key and voz_id):
        raise ErrorVoz("Faltan ELEVENLABS_API_KEY o ASISTENTE_VOZ_ID para usar la voz real.", sin_cobro=True)
    return VozElevenLabs(api_key, voz_id, conf.modelo_tts)


def guion(resultado: dict) -> str:
    """Lo que se lee: la respuesta tal como se muestra, con la versión hablada de cada afirmación."""
    hablado = {a["id"]: a.get("texto_hablado") for a in resultado.get("afirmaciones", [])}
    return "\n".join((hablado.get(b.get("claim_id")) or b["texto"]).strip() for b in resultado["respuesta"])


AVISOS = {
    "ajá": "Ajá.", "mmm": "Mmm.", "escucho": "Te escucho.", "entiendo": "Entiendo.",
    "claro": "Claro, te escucho.", "hola": "¡Hola! ¿Cómo estás?",
    "bien": "¡Todo bien! ¿Y vos, cómo estás?", "audio": "Sí, te escucho. Contame.",
    "busco": "Ya lo busco.", "buscando": "Estoy buscando, ya te digo.",
    "analizando": "Lo estoy analizando.", "viendo": "Lo estoy viendo.",
    # Variantes para que la espera no suene repetida, como en una charla.
    "aver": "A ver…", "dejame": "Dejame ver.", "segundo": "Dame un segundito.", "reviso": "Dale, lo reviso.",
    "leyendo": "Lo estoy leyendo, ya te cuento.", "casi": "Ya casi lo tengo.",
}


class Lectura:
    def __init__(self, base: Base, presupuesto: Presupuesto, conf: ConfigVoz, voz):
        self.base, self.presupuesto, self.conf, self.voz = base, presupuesto, conf, voz

        self._avisos = {}
        self._bloqueos = {clave: Lock() for clave in AVISOS}
        self._lecturas: dict[str, Lock] = {}
        self._en_curso: dict[str, Event] = {}
        self._candado = Lock()

    def aviso(self, usuario: Usuario, clave: str) -> tuple[bytes, str]:
        # Solo frases fijas, nunca contenido del caso. Una síntesis por frase y proceso.
        with self._bloqueos[clave]:
            if clave not in self._avisos:
                self._avisos[clave] = self._sintetizar(usuario, AVISOS[clave])
            return self._avisos[clave]

    def leer(self, usuario: Usuario, trabajo_id: str, resultado: dict) -> tuple[bytes, str]:
        texto = guion(resultado)
        if len(texto) > self.conf.max_caracteres:
            # Cortarla podría dejar afuera una salvedad: mejor no leerla.
            raise ValueError("La respuesta es muy larga para leerla en voz: leela en pantalla.")
        huella = hashlib.sha256(f"{getattr(self.voz, 'voz_id', '')}|{self.conf.modelo_tts}|{texto}".encode()).hexdigest()
        # Dos pedidos a la vez de la misma respuesta (la pantalla y la voz) se sintetizan y se cobran una vez.
        with self._candado:
            candado = self._lecturas.setdefault(trabajo_id, Lock())
        with candado:
            return self._leer(usuario, trabajo_id, texto, huella)

    def flujo(self, usuario: Usuario, trabajo_id: str, resultado: dict, *,
              vivo: bool = False) -> tuple[Iterator[bytes], str]:
        """Como leer, pero el audio sale a medida que se genera (lo que ya estaba guardado sale entero).

        Con `vivo` (la conversación por voz) usa el modelo que más rápido empieza a hablar."""
        texto = guion(resultado)
        if len(texto) > self.conf.max_caracteres:
            raise ValueError("La respuesta es muy larga para leerla en voz: leela en pantalla.")
        modelo = (vivo and self.conf.modelo_tts_vivo) or self.conf.modelo_tts
        huella = hashlib.sha256(f"{getattr(self.voz, 'voz_id', '')}|{modelo}|{texto}".encode()).hexdigest()
        clave = f"{trabajo_id}|{huella}"
        with self._candado:
            otro = self._en_curso.get(clave)
        if otro:  # el navegador a veces pide dos veces el mismo audio: se espera al primero y no se paga dos veces
            otro.wait(90)
        with self.base.lectura() as s:
            guardado = s.scalar(select(Audio).where(Audio.trabajo_id == trabajo_id, Audio.hash == huella))
        if guardado:
            return iter([guardado.contenido]), guardado.tipo
        if not hasattr(self.voz, "transmitir") or any(frase == texto for frase in AVISOS.values()):
            audio, tipo = self.leer(usuario, trabajo_id, resultado)
            return iter([audio]), tipo
        costo = max(1, micro(len(texto) / 1000 * self.conf.usd_por_mil_caracteres))
        mov = self.presupuesto.reservar(usuario, "voz_lectura", costo, voz=True)
        trozos = self.voz.transmitir(texto, modelo)
        try:
            primero = next(trozos, b"")  # las fallas del servicio salen acá, antes de empezar a responder
        except Exception as ex:
            (self.presupuesto.liberar if getattr(ex, "sin_cobro", False) else self.presupuesto.liquidar_incierto)(mov)
            raise
        listo = Event()
        with self._candado:
            self._en_curso[clave] = listo
        return self._seguir(trabajo_id, huella, clave, texto, costo, mov, primero, trozos, listo), "audio/mpeg"

    def _seguir(self, trabajo_id: str, huella: str, clave: str, texto: str, costo: int, mov: str,
                primero: bytes, trozos: Iterator[bytes], listo: Event) -> Iterator[bytes]:
        partes, completo = [primero], False
        try:
            yield primero
            for trozo in trozos:
                partes.append(trozo)
                yield trozo
            completo = True
        finally:
            trozos.close()
            # Se cobra por caracteres pedidos, se escuche entero o no.
            self.presupuesto.liquidar_monto(mov, costo, {"caracteres": len(texto), "flujo": True})
            if completo:
                with self.base.escritura() as s:
                    s.add(Audio(trabajo_id=trabajo_id, hash=huella, tipo="audio/mpeg", contenido=b"".join(partes)))
            with self._candado:
                self._en_curso.pop(clave, None)
            listo.set()

    def _leer(self, usuario: Usuario, trabajo_id: str, texto: str, huella: str) -> tuple[bytes, str]:
        with self.base.lectura() as s:
            guardado = s.scalar(select(Audio).where(Audio.trabajo_id == trabajo_id, Audio.hash == huella))
        if guardado:
            return guardado.contenido, guardado.tipo
        # Reutilizar únicamente saludos públicos idénticos. El audio del caso queda ligado a su trabajo.
        fija = next((k for k, frase in AVISOS.items() if frase == texto), None)
        audio, tipo = self.aviso(usuario, fija) if fija else self._sintetizar(usuario, texto)
        with self.base.escritura() as s:
            s.add(Audio(trabajo_id=trabajo_id, hash=huella, tipo=tipo, contenido=audio))
        return audio, tipo

    def _sintetizar(self, usuario: Usuario, texto: str) -> tuple[bytes, str]:
        costo = max(1, micro(len(texto) / 1000 * self.conf.usd_por_mil_caracteres))
        mov = self.presupuesto.reservar(usuario, "voz_lectura", costo, voz=True)
        try:
            audio, tipo = self.voz.sintetizar(texto)
        except Exception as ex:
            seguro = self.voz.simulado or getattr(ex, "sin_cobro", False)
            (self.presupuesto.liberar if seguro else self.presupuesto.liquidar_incierto)(mov)
            raise
        if self.voz.simulado:
            self.presupuesto.liberar(mov)
        else:
            self.presupuesto.liquidar_monto(mov, costo, {"caracteres": len(texto)})
        return audio, tipo


# --- transcripción -------------------------------------------------------------
TIPOS_AUDIO = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "m4a": "audio/mp4", "webm": "audio/webm"}


def formato_audio(contenido: bytes) -> str | None:
    """Por el contenido, no por el nombre del archivo."""
    if contenido[:4] == b"RIFF" and contenido[8:12] == b"WAVE":
        return "wav"
    if contenido[:3] == b"ID3" or contenido[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "mp3"
    if contenido[:4] == b"OggS":
        return "ogg"
    if contenido[4:8] == b"ftyp":
        return "m4a"
    if contenido[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    return None


Progreso = Callable[[float], None]


class TranscriptorSimulado:
    simulado = True

    def transcribir(self, contenido: bytes, progreso: Progreso) -> str:
        progreso(0)
        return ("[00:00] Transcripción simulada: el modo de transcripción es de prueba y la grabación "
                f"({len(contenido)} bytes) no se procesó.")


class TranscriptorWhisper:
    """faster-whisper en CPU. El modelo se descarga la primera vez y queda en la carpeta de modelos."""

    simulado = False

    def __init__(self, modelo: str, *, rapido: bool = False):
        self.rapido = rapido
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise ErrorTranscripcion("Falta instalar faster-whisper (requirements-whisper.txt).") from None
        opciones = {"cpu_threads": 5} if rapido else {}
        if rapido:
            try:
                self.modelo = WhisperModel(modelo, device="cpu", compute_type="int8",
                                           local_files_only=True, **opciones)
                return
            except FileNotFoundError:
                pass
            except Exception as e:
                from huggingface_hub.errors import LocalEntryNotFoundError
                if not isinstance(e, LocalEntryNotFoundError):
                    raise
        self.modelo = WhisperModel(modelo, device="cpu", compute_type="int8", **opciones)

    def transcribir(self, contenido: bytes, progreso: Progreso) -> str:
        # En memoria: el audio nunca pasa sin cifrar por la carpeta temporal.
        opciones = {"beam_size": 1, "temperature": 0, "condition_on_previous_text": False} if self.rapido else {}
        segmentos, _ = self.modelo.transcribe(io.BytesIO(contenido), language="es", vad_filter=True, **opciones)
        lineas, aviso = [], 0.0
        for s in segmentos:
            lineas.append(f"[{int(s.start // 60):02d}:{int(s.start % 60):02d}] {s.text.strip()}")
            if s.end - aviso >= 30:  # renueva el arriendo de la cola en audios largos
                progreso(s.end)
                aviso = s.end
        return "\n".join(lineas)


def crear_transcriptor(modo: str, modelo: str):
    return TranscriptorSimulado() if modo == "simulado" else TranscriptorWhisper(modelo)


class DictadoDirecto:
    """Modelo residente e independiente de la cola de investigaciones y entrevistas."""
    def __init__(self, modo: str, modelo: str):
        self.modo, self.modelo = modo, modelo
        self.motor = None
        self.carga = Lock()
        self.turno = Lock()

    def preparar(self):
        with self.carga:
            if self.motor is None:
                try:
                    if self.modo == "simulado":
                        self.motor = TranscriptorSimulado()
                    elif self.modelo == "parakeet":
                        from .escucha import Escucha
                        self.motor = Escucha()
                    else:
                        self.motor = TranscriptorWhisper(self.modelo, rapido=True)
                except Exception:
                    raise ErrorTranscripcion("No se pudo preparar el dictado local.") from None
            return self.motor

    def transcribir(self, audio: bytes, parcial: bool = False) -> dict:
        motor = self.preparar()
        with self.turno:
            try:
                if self.modelo == "parakeet" and not motor.simulado:
                    return motor.reconocer(audio, parcial)
                texto = motor.transcribir(audio, lambda _: None)
            except Exception:
                raise ErrorTranscripcion("No se pudo reconocer ese audio.") from None
        texto = re.sub(r"^\[\d+:\d{2}\]\s*", "", texto, flags=re.M).replace("\n", " ").strip()
        return {"texto": texto, "simulado": motor.simulado}


class Transcripciones:
    def __init__(self, base: Base, expedientes: Expedientes, transcriptor=None):
        self.base, self.expedientes, self.transcriptor = base, expedientes, transcriptor

    def guardar(self, estudio_id: str, expediente_id: str, nombre: str, contenido: bytes) -> Grabacion | None:
        formato = formato_audio(contenido)
        if formato is None:
            raise ValueError("Formato de audio no admitido: usá MP3, WAV, OGG, M4A o WEBM")
        if self.expedientes.obtener(estudio_id, expediente_id) is None:
            return None
        with self.base.escritura() as s:
            g = Grabacion(expediente_id=expediente_id, nombre=nombre.strip()[:200], formato=formato, contenido=contenido)
            s.add(g)
            s.flush()
            return g

    def de(self, estudio_id: str, grabacion_id: str) -> Grabacion | None:
        with self.base.lectura() as s:
            return s.scalar(select(Grabacion).join(Expediente).where(
                Grabacion.id == grabacion_id, Expediente.estudio_id == estudio_id))

    def listar(self, expediente_id: str) -> list[Grabacion]:
        with self.base.lectura() as s:
            return list(s.scalars(select(Grabacion).where(Grabacion.expediente_id == expediente_id)
                                  .order_by(Grabacion.creada_en)))

    def ejecutar(self, trabajo_id: str, usuario: Usuario, datos: dict, avisar) -> dict:
        g = self.de(usuario.estudio_id, datos["grabacion_id"])
        if g is None:
            raise ErrorTranscripcion("La grabación no existe")
        avisar("transcribiendo", {"segundos": 0})
        texto = self.transcriptor.transcribir(g.contenido, lambda seg: avisar("transcribiendo", {"segundos": int(seg)}))
        if len(texto.strip()) < 40:
            raise ErrorTranscripcion("No se reconoció habla suficiente en la grabación")
        documento, _ = self.expedientes.agregar_documento(usuario.estudio_id, g.expediente_id, f"Transcripción: {g.nombre}",
                                                          texto.encode("utf-8"), origen="transcripcion")
        with self.base.escritura() as s:
            s.get(Grabacion, g.id).documento_id = documento
        return {"grabacion_id": g.id, "documento_id": documento, "simulado": self.transcriptor.simulado}
