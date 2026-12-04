"""Investigación: el modelo busca y lee en la base jurídica y en el expediente; el código valida todo lo que propone.

Pasos: el investigador usa herramientas (buscar, leer, concluir) -> compuertas -> verificador
independiente -> presentador. Solo llega a la respuesta lo aprobado; lo demás queda en el detalle
para que la abogada lo revise.

El modo "analizar" recorre el expediente completo y arma la respuesta por secciones (cronología,
quién es quién, puntos débiles, vías posibles). Si el expediente es largo (un chat de meses), primero
un modelo barato marca los pasajes relevantes por partes y el investigador trabaja sobre esos.
"""
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .busqueda import Buscador
from .compuertas import (BUSQUEDAS_OBLIGATORIAS, ETIQUETAS, Afirmacion, BloqueFuente, Cita, Contexto, Falla,
                         articulos, estado_final, fechas, leyes, numeros, plano, precedentes, validar, validar_cierre)
from .corpus import Corpus
from .expedientes import Expedientes
from .gasto import Llamador
from .ia import ClienteIA, texto_de
from .modelos_privados import Usuario
from .normativa import ErrorNormativa, Normativa
from .presentador import Aprobada, componer, plantilla
from .presupuesto import Presupuesto, SinSaldo
from .router_modelos import Router

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
MOTIVOS = ("principal", *BUSQUEDAS_OBLIGATORIAS)
# investigar_intermedio está apagado en modelos.yaml: el router lo frena salvo en una evaluación.
MODOS = ("investigar", "investigar_profundo", "investigar_intermedio", "analizar")
# Vueltas: cada pedido al modelo (puede usar varias herramientas a la vez). Alcanza para ubicar la norma,
# traerla, leer los artículos, hacer las búsquedas de control y concluir.
LIMITES = {"investigar": {"vueltas": 10, "lecturas": 14}, "investigar_profundo": {"vueltas": 16, "lecturas": 30},
           "investigar_intermedio": {"vueltas": 10, "lecturas": 14}, "analizar": {"vueltas": 10, "lecturas": 30}}
MAX_DESCARGAS = 3  # normas traídas de argentina.gob.ar por investigación (cada una tarda 10 s o más)
SECCIONES = {"resumen": "Resumen", "participantes": "Quién es quién", "cronologia": "Cronología",
             "hechos": "Hechos relevantes", "puntos_debiles": "Puntos débiles y contradicciones",
             "pruebas": "Prueba con la que se cuenta", "vias": "Vías posibles", "general": "Otros puntos"}
SECCIONES_IDS = tuple(SECCIONES)
RESULTADOS_POR_BUSQUEDA = 8
EXTRACTO = 300
VECINOS_CHAT = 6  # al leer un mensaje se ven también los de alrededor
MAPA_DIRECTO = 60_000  # caracteres: un expediente más corto se pasa entero al análisis
PARTE_MAPA = 150_000  # caracteres por parte al marcar pasajes de un expediente largo
MAX_MAPA = 400  # pasajes como máximo en el mapa del análisis
MAX_PENDIENTES = 8
A_FONDO = "<investigar a fondo>"  # lo devuelve la charla cuando la consulta pide una investigación profunda
MAX_HISTORIAL = 5


class ErrorInvestigacion(Exception):
    """Se informa a la abogada. No se reintenta sola: reintentar vuelve a gastar."""


class Cancelada(Exception):
    pass


Avisar = Callable[..., None]  # avisar(tipo, datos): lanza Cancelada si hay que detenerse


# --- lo que puede pedir el modelo ---------------------------------------------
def _objeto(propiedades: dict, requeridas: list[str] | None = None) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": propiedades,
            "required": list(propiedades) if requeridas is None else requeridas}


_CITA = _objeto({"bloque_id": {"type": "integer"}, "texto": {"type": "string"}})
_AFIRMACION = _objeto({
    "id": {"type": "string", "description": "Identificador corto: a1, a2..."},
    "tipo": {"type": "string", "enum": ["conclusion", "sustento", "contraria"]},
    "etiqueta": {"type": "string", "enum": sorted(ETIQUETAS)},
    "seccion": {"type": "string", "enum": list(SECCIONES_IDS)},
    "texto": {"type": "string"},
    "texto_hablado": {"type": "string"},
    "citas": {"type": "array", "items": _CITA},
})
HERRAMIENTAS = [
    {"name": "buscar", "strict": True,
     "description": "Busca pasajes en la base jurídica del estudio. Devuelve extractos con su bloque_id.",
     "input_schema": _objeto({"texto": {"type": "string"},
                              "motivo": {"type": "string", "enum": list(MOTIVOS)}})},
    {"name": "leer", "strict": True,
     "description": "Abre el artículo o pasaje completo de un bloque, con los datos de su fuente y su vigencia. "
                    "Los bloques del expediente tienen id negativo; en un chat trae también los mensajes de alrededor.",
     "input_schema": _objeto({"bloque_id": {"type": "integer"}})},
    {"name": "concluir", "strict": True,
     "description": "Entrega las afirmaciones finales y las preguntas pendientes. Termina la investigación.",
     "input_schema": _objeto({"afirmaciones": {"type": "array", "items": _AFIRMACION},
                              "pendientes": {"type": "array", "items": {"type": "string"},
                                             "description": "Datos que faltan para responder mejor, como preguntas."}})},
]
# Leyes y decretos nacionales que todavía no están en la base: se encuentran en el catálogo de InfoLEG y su
# texto oficial se trae de argentina.gob.ar. Solo si el sitio está habilitado en fuentes.yaml.
BUSCAR_NORMA = {
    "name": "buscar_norma", "strict": True,
    "description": "Busca leyes y decretos nacionales en el catálogo oficial de InfoLEG, por número (\"20744\", "
                   "\"70/2023\") o por palabras de su nombre (\"contrato de trabajo\", \"riesgos del trabajo\"). "
                   "Devuelve infoleg_id, nombre, fecha y si ya está en la biblioteca. No trae el texto.",
    "input_schema": _objeto({"texto": {"type": "string"}})}
TRAER_NORMA = {
    "name": "traer_norma", "strict": True,
    "description": "Abre una norma nacional por su infoleg_id y busca adentro. Si no está en la biblioteca, trae "
                   "el texto oficial de argentina.gob.ar (el actualizado cuando existe; tarda unos segundos). "
                   "Devuelve extractos con bloque_id: después se leen con leer.",
    "input_schema": _objeto({"infoleg_id": {"type": "integer"},
                             "texto": {"type": "string", "description": "Qué buscar dentro de la norma"}})}
# Solo cuando la investigación tiene un expediente vinculado.
BUSCAR_EXPEDIENTE = {
    "name": "buscar_expediente", "strict": True,
    "description": "Busca en los documentos y chats del expediente vinculado. Devuelve extractos con bloque_id negativo.",
    "input_schema": _objeto({"texto": {"type": "string"}})}
FORMATO_VEREDICTOS = {"type": "json_schema", "schema": _objeto({"veredictos": {"type": "array", "items": _objeto({
    "id": {"type": "string"}, "veredicto": {"type": "string", "enum": ["respalda", "parcial", "no_respalda"]},
    "motivo": {"type": "string"}})}})}
FORMATO_SEGMENTOS = {"type": "json_schema", "schema": _objeto({"segmentos": {"type": "array", "items": _objeto(
    {"texto": {"type": "string"}, "claim_id": {"type": "string"}}, requeridas=[])}})}
FORMATO_MARCAS = {"type": "json_schema", "schema": _objeto({"marcas": {"type": "array", "items": _objeto({
    "bloque_id": {"type": "integer"}, "seccion": {"type": "string", "enum": list(SECCIONES_IDS)},
    "resumen": {"type": "string"}})}})}
FORMATO_CHARLA = {"type": "json_schema", "schema": _objeto({
    "accion": {"type": "string", "enum": ["responder", "investigar", "investigar_a_fondo"]},
    "respuesta": {"type": "string"}})}


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Buscar(_Estricto):
    texto: str = Field(min_length=2, max_length=500)
    motivo: Literal[MOTIVOS]


class _Leer(_Estricto):
    bloque_id: int


class _BuscarExpediente(_Estricto):
    texto: str = Field(min_length=2, max_length=500)


class _BuscarNorma(_Estricto):
    texto: str = Field(min_length=2, max_length=300)


class _TraerNorma(_Estricto):
    infoleg_id: int = Field(gt=0)
    texto: str = Field(min_length=2, max_length=500)


class _CitaIn(_Estricto):
    bloque_id: int
    texto: str = Field(min_length=1, max_length=6000)


class _AfirmacionIn(_Estricto):
    id: str = Field(pattern=r"^[a-z][a-z0-9]{0,9}$")
    tipo: Literal["conclusion", "sustento", "contraria"]
    etiqueta: str = Field(max_length=20)  # una etiqueta inválida la marca la compuerta, no se descarta acá
    seccion: Literal[SECCIONES_IDS] = "general"
    texto: str = Field(min_length=1, max_length=3000)
    texto_hablado: str = Field(default="", max_length=1500)
    citas: list[_CitaIn] = Field(max_length=8)


class _Concluir(_Estricto):
    afirmaciones: list[_AfirmacionIn] = Field(max_length=60)
    pendientes: list[str] = Field(default=[], max_length=20)


class _Veredicto(_Estricto):
    id: str
    veredicto: Literal["respalda", "parcial", "no_respalda"]
    motivo: str = Field(default="", max_length=500)


class _Veredictos(_Estricto):
    veredictos: list[_Veredicto]


class _Marca(_Estricto):
    bloque_id: int
    seccion: Literal[SECCIONES_IDS] = "hechos"
    resumen: str = Field(default="", max_length=400)


class _Marcas(_Estricto):
    marcas: list[_Marca]


class _Charla(_Estricto):
    accion: Literal["responder", "investigar", "investigar_a_fondo"]
    respuesta: str = Field(default="", max_length=3000)


# --- estado de una investigación ----------------------------------------------
@dataclass
class _Estado:
    modo: str
    jurisdiccion: str
    estudio_id: str
    expediente_id: str | None = None
    bloques: dict[int, BloqueFuente] = field(default_factory=dict)
    vigencias: dict[int, dict] = field(default_factory=dict)
    fechas: dict[int, datetime] = field(default_factory=dict)  # de cada mensaje de chat
    leidos: set[int] = field(default_factory=set)
    busquedas: dict[str, int] = field(default_factory=dict)
    lecturas: int = 0
    descargas: int = 0
    # Primera conclusión con fallas: se devuelve una vez para corregir. Si no alcanza el presupuesto, se usa esta.
    borrador: "_Concluir | None" = None


_REGLAS = {
    "cita_alterada": "la cita no es copia exacta del bloque", "cita_muy_corta": "la cita es demasiado corta",
    "numero_sin_respaldo": "un número no está en el fragmento citado",
    "medida_sin_respaldo": "un plazo o cantidad no está en el fragmento citado",
    "articulo_sin_respaldo": "nombra un artículo que no leíste", "ley_sin_respaldo": "nombra una ley que no está en lo citado",
    "fecha_sin_respaldo": "una fecha no está en lo citado", "excepcion_omitida": "omite una salvedad del artículo",
    "negacion_omitida": "la cita niega o prohíbe algo y la afirmación no",
}


def pedir_correccion(fallas: dict[str, list[Falla]]) -> str:
    """Le dice al investigador qué falló, afirmación por afirmación, para que lo arregle una vez."""
    lineas = [f"- {i}: " + "; ".join(f"{_REGLAS.get(f.codigo, f.codigo)} ({f.detalle})" for f in fs)
              for i, fs in fallas.items() if fs]
    return ("Los controles automáticos rechazarían estas afirmaciones:\n" + "\n".join(lineas) + "\n\n"
            "Corregilas y volvé a llamar a `concluir` con la lista completa (las que estaban bien, sin cambios). "
            "Para corregir: citá también la oración donde está el dato, sacá el dato que no figura, mencioná la "
            "salvedad con sus palabras o quitá la afirmación. Si hace falta, podés leer antes. Es la única corrección: "
            "lo que vuelva a fallar se descarta.")


def _json(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)


def _con_datos(instruccion: str, datos: dict) -> str:
    return f"{instruccion}\n<datos>{_json(datos)}</datos>"


_GARANTIA = ("garantiz", "seguro que", "segura que", "tranquil", "sin duda", "vas a ganar", "va a ganar")


def sin_datos(t: str) -> bool:
    """Sin normas, fechas, cifras, fallos, enlaces ni promesas: eso solo puede ir citado en una afirmación."""
    p = plano(t)
    return ("http" not in p and not any(g in p for g in _GARANTIA)
            and not (leyes(p) or articulos(p) or fechas(p) or numeros(p) or precedentes(t)))


def pendiente_ok(t: str) -> bool:
    """Una pregunta pendiente no lleva datos ni normas."""
    return 5 <= len(t) <= 300 and sin_datos(t)


def charla_breve(mensaje: str) -> str | None:
    """Solo frases completas. Un saludo seguido de una consulta nunca la oculta."""
    mensaje = " ".join(re.findall(r"\w+", plano(mensaje)))
    frase = re.sub(r"^(?:(?:eh+|em+|mm+|bueno) )+", "", mensaje)
    saludo = r"(?:(?:hola|buenas|buen dia|buenos dias|buenas tardes|buenas noches) )*"
    if re.fullmatch(saludo + r"(?:me (?:escuchas|ois|escuchan|podes escuchar)|se (?:me )?escucha)(?: bien)?", frase):
        return "Sí, te escucho. Contame."
    if re.fullmatch(saludo + r"(?:como (?:estas|andas|va|te va)|que tal|todo bien)", frase):
        return "¡Todo bien! ¿Y vos, cómo estás?"
    if re.fullmatch(saludo + r"(?:hola|buenas|buen dia|buenos dias|buenas tardes|buenas noches)", frase):
        return "¡Hola! ¿Cómo estás?"
    if re.fullmatch(saludo + r"(?:estas ahi|tenes un minuto|te puedo (?:hacer una pregunta|consultar algo)|tengo una (?:consulta|pregunta|duda))", frase):
        return "Sí, contame. ¿Qué necesitás?"
    if frase in {"gracias", "muchas gracias", "mil gracias", "perfecto gracias"}:
        return "¡De nada!"
    if re.fullmatch(r"(?:gracias )?(?:chau|hasta luego|nos vemos)", frase):
        return "¡Hasta luego!"
    return None


def resultado_charla(texto: str, simulado: bool = False) -> dict:
    return {"simulado": simulado, "modo": "charla", "plantilla": False,
            "respuesta": [{"clase": "charla", "texto": texto, "citas": []}],
            "afirmaciones": [], "pendientes": [], "busquedas": {}, "leidos": []}


class Investigador:
    def __init__(self, *, corpus: Corpus, buscador: Buscador, router: Router, presupuesto: Presupuesto,
                 ia: ClienteIA, expedientes: Expedientes | None = None, normativa: Normativa | None = None):
        self.corpus, self.buscador, self.router, self.presupuesto, self.ia = corpus, buscador, router, presupuesto, ia
        self.expedientes, self.normativa = expedientes, normativa
        self.prompts = {n: (PROMPTS / f"{n}.md").read_text("utf-8")
                        for n in ("investigar", "verificar", "presentar", "analizar", "marcar", "conversar")}

    def ejecutar(self, investigacion_id: str, usuario: Usuario, datos: dict, avisar: Avisar) -> dict:
        modo = datos.get("modo")
        # Automático: la charla decide si hace falta investigar y con qué profundidad.
        automatico = modo == "automatico"
        if automatico:
            modo = "investigar"
        if modo not in MODOS:
            raise ErrorInvestigacion("Modo de investigación desconocido")
        self.router.funcion(modo)  # si está apagada, se informa antes de gastar
        e = _Estado(modo, datos.get("jurisdiccion") or "san_juan", usuario.estudio_id)
        caratula = None
        if datos.get("expediente_id"):
            expediente = self.expedientes and self.expedientes.obtener(usuario.estudio_id, datos["expediente_id"])
            if not expediente:
                raise ErrorInvestigacion("El expediente no existe")
            e.expediente_id, e.jurisdiccion, caratula = expediente.id, expediente.jurisdiccion, expediente.caratula
        if modo == "analizar" and not e.expediente_id:
            raise ErrorInvestigacion("El análisis necesita un expediente")
        llamar = Llamador(self.router, self.presupuesto, self.ia, usuario, investigacion_id=investigacion_id, modo=modo)
        if datos.get("conversacion_id") and modo != "analizar":
            avisar("pensando", {"vuelta": 0})
            charla = self._charlar(datos["texto"], caratula, datos.get("historial") or [], llamar,
                                   voz=bool(datos.get("voz")))
            if charla and charla != A_FONDO:
                return resultado_charla(charla, self.ia.simulado)
            if automatico and charla == A_FONDO and self.router.catalogo.funciones["investigar_profundo"].habilitado:
                modo = e.modo = "investigar_profundo"
                llamar = Llamador(self.router, self.presupuesto, self.ia, usuario, investigacion_id=investigacion_id,
                                  modo=modo)

        mapa = self._mapa(e, avisar, llamar) if modo == "analizar" else None
        conclusion = self._investigar(e, datos["texto"], caratula, datos.get("historial") or [], mapa, avisar, llamar)
        propuestas = conclusion.afirmaciones
        avisar("validando", {"afirmaciones": len(propuestas)})
        fallas = self._validar(e, propuestas)
        pasan = [a for a in propuestas if not fallas[a.id]]
        avisar("verificando", {"afirmaciones": len(pasan)})
        veredictos = self._verificar(e, pasan, llamar)

        detalle = []
        for a in propuestas:
            veredicto, motivo = veredictos.get(a.id, (None, ""))
            detalle.append({"id": a.id, "tipo": a.tipo, "etiqueta": a.etiqueta, "seccion": a.seccion, "texto": a.texto,
                            "texto_hablado": a.texto_hablado, "citas": [c.model_dump() for c in a.citas],
                            "estado": estado_final(fallas[a.id], veredicto), "veredicto": veredicto,
                            "motivo": motivo, "fallas": [asdict(f) for f in fallas[a.id]]})
        aprobadas = [a for a in detalle if a["estado"] == "aprobada"]
        incertidumbres = self._incertidumbres(e, detalle, aprobadas)
        pendientes = [p.strip() for p in dict.fromkeys(conclusion.pendientes) if pendiente_ok(p.strip())][:MAX_PENDIENTES]
        avisar("presentando", {})
        if modo == "analizar":
            respuesta, uso_plantilla = self._por_secciones(e, aprobadas, incertidumbres), True
        else:
            respuesta, uso_plantilla = self._presentar([self._aprobada(a) for a in aprobadas] + incertidumbres, llamar)
        if pendientes:
            # Preguntas del asistente: sin datos ni normas, y marcadas aparte de lo verificado.
            respuesta += [{"clase": "seccion", "texto": "Preguntas para completar el caso"}] + [
                {"clase": "pendiente", "texto": p, "citas": []} for p in pendientes]
        return {"simulado": self.ia.simulado, "modo": modo, "respuesta": respuesta, "plantilla": uso_plantilla,
                "afirmaciones": detalle, "pendientes": pendientes, "busquedas": e.busquedas, "leidos": sorted(e.leidos)}

    @staticmethod
    def _aprobada(a: dict) -> Aprobada:
        return Aprobada(a["id"], a["tipo"], a["texto"], tuple(dict.fromkeys(c["bloque_id"] for c in a["citas"])))

    # --- mapa del expediente (solo para analizar) ---
    def _mapa(self, e: _Estado, avisar: Avisar, llamar) -> list[dict]:
        """Los pasajes que el análisis tiene a la vista. Se pasan literales: cuentan como leídos."""
        pasajes = self.expedientes.pasajes(e.estudio_id, e.expediente_id)
        if not pasajes:
            raise ErrorInvestigacion("El expediente no tiene documentos con texto para analizar")
        if sum(len(p["texto"]) for p in pasajes) > MAPA_DIRECTO:
            pasajes = self._marcar(e, pasajes, avisar, llamar)
        for p in pasajes[:MAX_MAPA]:
            self._registrar_expediente(e, p["id"], p["texto"], p["documento"], p["fecha"])
            e.leidos.add(-p["id"])
        return [{"bloque_id": -p["id"], "documento": p["documento"], "fecha": p["fecha"], "autor": p["autor"],
                 "texto": p["texto"], **({"resumen": p["resumen"]} if p.get("resumen") else {})}
                for p in pasajes[:MAX_MAPA]]

    def _marcar(self, e: _Estado, pasajes: list[dict], avisar: Avisar, llamar) -> list[dict]:
        """Expediente largo: un modelo barato marca, parte por parte, qué pasajes importan para el caso."""
        partes, actual, largo = [], [], 0
        for p in pasajes:
            if actual and largo + len(p["texto"]) > PARTE_MAPA:
                partes.append(actual)
                actual, largo = [], 0
            actual.append(p)
            largo += len(p["texto"])
        partes.append(actual)
        marcas: dict[int, str] = {}
        for i, parte in enumerate(partes, 1):
            avisar("resumiendo", {"parte": i, "de": len(partes)})
            datos = {"pasajes": [{"bloque_id": -p["id"], "fecha": p["fecha"], "autor": p["autor"],
                                  "documento": p["documento"], "texto": p["texto"]} for p in parte]}
            r = llamar("marcar", self.prompts["marcar"],
                       [{"role": "user", "content": _con_datos("Marcá los pasajes relevantes para el caso.", datos)}],
                       formato=FORMATO_MARCAS)
            try:
                validas = _Marcas.model_validate_json(texto_de(r)).marcas if r.fin == "end_turn" else []
            except ValidationError:
                validas = []
            ids = {p["id"] for p in parte}
            for m in validas:
                if -m.bloque_id in ids:  # un id inventado o de otra parte no entra
                    marcas[-m.bloque_id] = m.resumen
        return [p | {"resumen": marcas[p["id"]]} for p in pasajes if p["id"] in marcas]

    # --- charla ---
    def _charlar(self, texto: str, caratula: str | None, historial: list[dict], llamar,
                 voz: bool = False) -> str | None:
        """La charla es el punto de partida. Solo una consulta concreta activa la investigación."""
        mensaje = " ".join(re.findall(r"\w+", plano(texto)))
        if directa := charla_breve(mensaje):
            return directa
        # Derivar pedidos inequívocos aun si el modelo conversacional no está disponible.
        if re.search(r"\b(?:es legal que|es ilegal que|investiga(?:me)? si|investigues si|busca jurisprudencia sobre) .+", mensaje):
            return None
        datos = {"mensaje": texto, "canal": "voz" if voz else "texto", "expediente": caratula,
                 "historial": historial[-MAX_HISTORIAL:]}
        r = llamar("conversar", self.prompts["conversar"],
                   [{"role": "user", "content": _con_datos("Decidí cómo seguir con este mensaje.", datos)}],
                   formato=FORMATO_CHARLA)
        try:
            c = _Charla.model_validate_json(texto_de(r)) if r.fin == "end_turn" else None
        except ValidationError:
            c = None
        if c and c.accion == "investigar_a_fondo":
            return A_FONDO
        if c and c.accion == "investigar":
            return None
        if not c or not c.respuesta.strip():
            return "¿Me contás un poco más sobre lo que necesitás?"
        if not sin_datos(c.respuesta):
            # Nunca mostrar datos sin verificar. Si no hay indicios de consulta, pedir precisión.
            if re.search(r"\b(?:plazo|reclamar|ley|articulo|fallo|demanda|derecho|legal|jurisprudencia)\b", mensaje):
                return None
            return "¿Qué punto concreto querés que revise?"
        return c.respuesta.strip()

    # --- investigador ---
    def _investigar(self, e: _Estado, consulta: str, caratula: str | None, historial: list[dict],
                    mapa: list[dict] | None, avisar: Avisar, llamar) -> _Concluir:
        partes = [f"Consulta de la abogada:\n<consulta>\n{consulta}\n</consulta>", f"Jurisdicción del caso: {e.jurisdiccion}."]
        if caratula:
            partes.append(f"Expediente vinculado: {caratula}. Sus documentos y chats se buscan con buscar_expediente.")
        if historial:
            previas = "\n\n".join(
                f"Pregunta: {h['pregunta']}\n"
                f"{'Respuesta del asistente (charla, sin fuentes)' if h.get('charla') else 'Respuesta verificada'}: "
                f"{h['respuesta']}" for h in historial[-MAX_HISTORIAL:])
            partes.append(f"Conversación previa (sirve para entender a qué se refiere la pregunta; no es una fuente):"
                          f"\n<historial>\n{previas}\n</historial>")
        if mapa is not None:
            partes.append("Pasajes del expediente ya leídos (se pueden citar directamente):\n"
                          f"<mapa>{_json(mapa)}</mapa>")
        mensajes = [{"role": "user", "content": "\n".join(partes)}]
        herramientas = (HERRAMIENTAS + ([BUSCAR_NORMA, TRAER_NORMA] if self.normativa else [])
                        + ([BUSCAR_EXPEDIENTE] if e.expediente_id else []))
        prompt = self.prompts["analizar" if e.modo == "analizar" else "investigar"]
        limite, vuelta = LIMITES[e.modo]["vueltas"], 0
        while vuelta < limite:
            vuelta += 1
            avisar("pensando", {"vuelta": vuelta})
            try:
                # La corrección sigue la misma charla con el mismo modelo, pero pensando menos: es más barata.
                r = llamar("corregir" if e.borrador is not None else e.modo, prompt, mensajes, herramientas=herramientas)
            except SinSaldo:
                if e.borrador is None:
                    raise
                return e.borrador  # la corrección no entra en el presupuesto: sigue lo que había
            if r.fin == "max_tokens":
                if e.borrador is not None:
                    return e.borrador
                raise ErrorInvestigacion("La respuesta del investigador superó el largo permitido")
            mensajes.append({"role": "assistant", "content": r.contenido})
            usos = [b for b in r.contenido if b.get("type") == "tool_use"]
            if not usos:
                raise ErrorInvestigacion("La investigación terminó sin una conclusión")
            resultados, final = [], None
            for u in usos:
                contenido, error, conclusion = self._herramienta(e, u, avisar)
                resultados.append({"type": "tool_result", "tool_use_id": u["id"], "content": contenido}
                                  | ({"is_error": True} if error else {}))
                final = final or conclusion
            if final is not None:
                return final
            # Todos los resultados juntos, en un solo mensaje.
            mensajes.append({"role": "user", "content": resultados})
            if e.borrador is not None and vuelta == limite == LIMITES[e.modo]["vueltas"]:
                limite += 1  # la corrección tiene su vuelta aunque la conclusión llegue en la última (una sola vez)
        if e.borrador is not None:
            return e.borrador
        raise ErrorInvestigacion("La investigación no llegó a una conclusión dentro de su límite de pasos")

    def _herramienta(self, e: _Estado, uso: dict, avisar: Avisar) -> tuple[str, bool, _Concluir | None]:
        """Devuelve (contenido, es_error, conclusión)."""
        try:
            if uso["name"] == "buscar":
                p = _Buscar.model_validate(uso.get("input"))
                hallados = self.buscador.buscar(p.texto, jurisdicciones=["nacional", e.jurisdiccion],
                                                limite=RESULTADOS_POR_BUSQUEDA)
                e.busquedas[p.motivo] = e.busquedas.get(p.motivo, 0) + 1
                avisar("buscando", {"motivo": p.motivo, "encontrados": len(hallados)})
                return _json([{"bloque_id": h.bloque_id, "titulo": h.titulo, "articulo": h.articulo,
                               "extracto": h.texto[:EXTRACTO]} for h in hallados]), False, None
            if uso["name"] == "buscar_expediente" and e.expediente_id:
                p = _BuscarExpediente.model_validate(uso.get("input"))
                hallados = self.expedientes.buscar(e.estudio_id, e.expediente_id, p.texto, RESULTADOS_POR_BUSQUEDA)
                avisar("buscando", {"motivo": "expediente", "encontrados": len(hallados)})
                return _json([{"bloque_id": -h["bloque_id"], "documento": h["documento"], "pagina": h["pagina"],
                               "extracto": h["texto"][:EXTRACTO]} for h in hallados]), False, None
            if uso["name"] == "buscar_norma" and self.normativa:
                p = _BuscarNorma.model_validate(uso.get("input"))
                hallados = self.normativa.buscar(p.texto, RESULTADOS_POR_BUSQUEDA)
                avisar("buscando", {"motivo": "normas", "encontrados": len(hallados)})
                return _json(hallados), False, None
            if uso["name"] == "traer_norma" and self.normativa:
                p = _TraerNorma.model_validate(uso.get("input"))
                fuente_id = self.normativa.fuente_de(p.infoleg_id)
                if fuente_id is None:
                    if e.descargas >= MAX_DESCARGAS:
                        return ("Ya se trajeron las normas permitidas en esta investigación: seguí con las que "
                                "están en la biblioteca."), True, None
                    avisar("trayendo", {"infoleg_id": p.infoleg_id, "norma": self.normativa.nombre_de(p.infoleg_id)})
                    e.descargas += 1
                    try:
                        fuente_id, _ = self.normativa.traer(p.infoleg_id)
                    except ErrorNormativa as ex:
                        return f"No se pudo traer la norma: {ex}", True, None
                hallados = self.buscador.buscar(p.texto, fuentes=[fuente_id], limite=RESULTADOS_POR_BUSQUEDA)
                e.busquedas["principal"] = e.busquedas.get("principal", 0) + 1
                avisar("buscando", {"motivo": "principal", "encontrados": len(hallados)})
                if not hallados:
                    return ("La norma está en la biblioteca pero esas palabras no aparecen en su texto. Probá "
                            "con otras (sinónimos, el término técnico o el número de artículo)."), False, None
                return _json([{"bloque_id": h.bloque_id, "titulo": h.titulo, "articulo": h.articulo,
                               "extracto": h.texto[:EXTRACTO]} for h in hallados]), False, None
            if uso["name"] == "leer":
                p = _Leer.model_validate(uso.get("input"))
                releer = p.bloque_id in e.leidos  # volver a mirar algo ya leído (por ejemplo, al corregir) no cuenta
                if not releer and e.lecturas >= LIMITES[e.modo]["lecturas"]:
                    return "Se alcanzó el máximo de lecturas: concluí con lo leído.", True, None
                lectura = self._cargar(e, p.bloque_id, vecinos=True)
                if lectura is None:
                    return f"No existe el bloque {p.bloque_id}", True, None
                e.lecturas += 0 if releer else 1
                e.leidos.update(b["id"] for b in lectura["bloques"])
                avisar("leyendo", {"titulo": lectura["fuente"]["titulo"],
                                   "articulo": lectura["bloques"][0].get("articulo")})
                return _json(lectura), False, None
            if uso["name"] == "concluir":
                p = _Concluir.model_validate(uso.get("input"))
                ids = [a.id for a in p.afirmaciones]
                if len(set(ids)) != len(ids):
                    return "Hay afirmaciones con el mismo id", True, None
                faltan = validar_cierre(e.busquedas)
                if faltan:
                    return "Antes de concluir faltan estas búsquedas: " + ", ".join(f.detalle for f in faltan), True, None
                if e.borrador is None:
                    fallas = self._validar(e, p.afirmaciones)
                    if any(fallas.values()):
                        e.borrador = p
                        avisar("corrigiendo", {"afirmaciones": sum(1 for f in fallas.values() if f)})
                        return pedir_correccion(fallas), True, None
                return "Recibido.", False, p
        except ValidationError as ex:
            errores = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in ex.errors())
            return f"Datos inválidos: {errores}", True, None
        return f"Herramienta desconocida: {uso.get('name')}", True, None

    def _cargar(self, e: _Estado, bloque_id: int, vecinos: bool = False) -> dict | None:
        """Trae el artículo completo del bloque y registra sus partes. No las marca como leídas."""
        if bloque_id < 0:
            return self._cargar_expediente(e, bloque_id, vecinos)
        c = self.corpus.contexto(bloque_id)
        if c is None:
            return None
        f, v = c["fuente"], c["vigencia"]
        completo = "\n".join(b.texto for b in c["articulo"])
        for b in c["articulo"]:
            e.bloques[b.id] = BloqueFuente(
                b.id, b.texto, completo, articulo=b.articulo, rol=b.rol, tipo=f.tipo, oficial=f.oficial,
                jurisdiccion=f.jurisdiccion, titulo=f.titulo, numero=f.numero, fecha=f.fecha, tribunal=f.tribunal,
                caratula=f.caratula, derogada=f.derogada or v.estado == "derogada")
            e.vigencias[b.id] = {"titulo": f.titulo, **asdict(v)}
        return {"fuente": {"titulo": f.titulo, "tipo": f.tipo, "numero": f.numero, "jurisdiccion": f.jurisdiccion,
                           "oficial": f.oficial, "fecha": f.fecha, "tribunal": f.tribunal, "caratula": f.caratula},
                "vigencia": asdict(v),
                "bloques": [{"id": b.id, "articulo": b.articulo, "rol": b.rol, "texto": b.texto} for b in c["articulo"]]}

    def _registrar_expediente(self, e: _Estado, bloque_id: int, texto: str, documento: str,
                              fecha: datetime | None) -> None:
        """bloque_id positivo, como está en la base; en la investigación se usa negativo."""
        e.bloques[-bloque_id] = BloqueFuente(-bloque_id, texto, texto, tipo="expediente", oficial=False,
                                             jurisdiccion=e.jurisdiccion, titulo=documento)
        e.vigencias[-bloque_id] = {"titulo": documento, "estado": "no_aplica", "texto": "Documento del expediente"}
        if fecha:
            e.fechas[-bloque_id] = fecha

    def _cargar_expediente(self, e: _Estado, bloque_id: int, vecinos: bool) -> dict | None:
        """Solo pasajes del expediente de esta investigación y de este estudio."""
        if not e.expediente_id:
            return None
        c = self.expedientes.contexto(e.estudio_id, -bloque_id, e.expediente_id, 0)
        if c and vecinos:
            # En un chat, un mensaje suelto no se entiende: se traen los de alrededor.
            n = VECINOS_CHAT if c["documento"].formato == "whatsapp" else 1
            c = self.expedientes.contexto(e.estudio_id, -bloque_id, e.expediente_id, n)
        if not c:
            return None
        d = c["documento"]
        for b in c["bloques"]:
            self._registrar_expediente(e, b.id, b.texto, d.nombre, b.fecha)
        return {"fuente": {"titulo": d.nombre, "tipo": "expediente", "formato": d.formato},
                "vigencia": {"estado": "no_aplica", "texto": "Documento del expediente"},
                "bloques": [{"id": -b.id, "pagina": b.pagina, "fecha": b.fecha, "autor": b.autor, "texto": b.texto}
                            for b in c["bloques"]]}

    # --- controles ---
    def _validar(self, e: _Estado, propuestas: list[_AfirmacionIn]) -> dict[str, list[Falla]]:
        # Citar algo que solo apareció en una búsqueda debe dar "no leída", no "inexistente".
        for c in (c for a in propuestas for c in a.citas):
            if c.bloque_id not in e.bloques:
                self._cargar(e, c.bloque_id)
        ctx = Contexto(e.bloques, frozenset(e.leidos), e.jurisdiccion)
        return {a.id: validar(Afirmacion(a.id, a.etiqueta, a.texto, tuple(Cita(c.bloque_id, c.texto) for c in a.citas),
                                         a.texto_hablado), ctx) for a in propuestas}

    def _verificar(self, e: _Estado, afirmaciones: list[_AfirmacionIn], llamar) -> dict[str, tuple[str, str]]:
        """El verificador no ve la consulta ni el razonamiento: solo la afirmación y lo citado."""
        if not afirmaciones:
            return {}
        datos = {"afirmaciones": [{"id": a.id, "texto": a.texto, "citas": [
            {"fuente": e.bloques[c.bloque_id].titulo, "articulo": e.bloques[c.bloque_id].articulo, "texto_citado": c.texto,
             "articulo_completo": e.bloques[c.bloque_id].articulo_completo} for c in a.citas]} for a in afirmaciones]}
        r = llamar("verificar", self.prompts["verificar"],
                   [{"role": "user", "content": _con_datos("Verificá estas afirmaciones.", datos)}],
                   formato=FORMATO_VEREDICTOS)
        try:
            v = _Veredictos.model_validate_json(texto_de(r)) if r.fin == "end_turn" else None
        except ValidationError:
            v = None
        # Sin veredicto válido, la afirmación queda sin verificar: no se aprueba.
        return {x.id: (x.veredicto, x.motivo) for x in v.veredictos} if v else {}

    @staticmethod
    def _incertidumbres(e: _Estado, detalle: list[dict], aprobadas: list[dict]) -> list[Aprobada]:
        """Las arma el sistema, no el modelo: vigencia sin confirmar, descartes y falta de respaldo."""
        textos = []
        for bloque_id in dict.fromkeys(c["bloque_id"] for a in aprobadas for c in a["citas"]):
            if e.bloques[bloque_id].tipo != "norma":
                continue
            v = e.vigencias[bloque_id]
            linea = f"{v['titulo']}: {v['texto'][0].lower()}{v['texto'][1:]}."
            if v["estado"] != "sin_modificatorias" and linea not in textos:
                textos.append(linea)
        n = sum(a["estado"] != "aprobada" for a in detalle)
        if n:
            textos.append((f"Se descartaron {n} afirmaciones que no superaron" if n > 1
                           else "Se descartó una afirmación que no superó") + " los controles; se puede revisar en el detalle.")
        if not aprobadas:
            textos.append("No se encontró respaldo suficiente en las fuentes cargadas para responder la consulta.")
        return [Aprobada(f"inc-{i}", "incertidumbre", t) for i, t in enumerate(textos, 1)]

    def _presentar(self, aprobadas: list[Aprobada], llamar) -> tuple[list[dict], bool]:
        if all(a.tipo == "incertidumbre" for a in aprobadas):
            return plantilla(aprobadas), True  # no hay nada que ordenar: no se gasta
        datos = {"afirmaciones": [{"id": a.id, "tipo": a.tipo, "texto": a.texto} for a in aprobadas]}
        r = llamar("presentar", self.prompts["presentar"],
                   [{"role": "user", "content": _con_datos("Ordená esta respuesta.", datos)}], formato=FORMATO_SEGMENTOS)
        return componer(texto_de(r) if r.fin == "end_turn" else "", aprobadas)

    @staticmethod
    def _por_secciones(e: _Estado, aprobadas: list[dict], incertidumbres: list[Aprobada]) -> list[dict]:
        """El análisis se ordena con código: por sección, y la cronología por la fecha de lo citado."""
        def cuando(a: dict) -> datetime:
            return min((e.fechas[c["bloque_id"]] for c in a["citas"] if c["bloque_id"] in e.fechas), default=datetime.max)

        salida = []
        for seccion, titulo in SECCIONES.items():
            items = [a for a in aprobadas if a["seccion"] == seccion]
            if seccion == "cronologia":
                items.sort(key=cuando)
            if items:
                salida.append({"clase": "seccion", "texto": titulo})
                salida += [{"clase": a["tipo"], "claim_id": a["id"], "texto": a["texto"],
                            "citas": list(dict.fromkeys(c["bloque_id"] for c in a["citas"]))} for a in items]
        if incertidumbres:
            salida.append({"clase": "seccion", "texto": "Lo que falta confirmar"})
            salida += [{"clase": "incertidumbre", "claim_id": a.id, "texto": a.texto, "citas": []} for a in incertidumbres]
        return salida
