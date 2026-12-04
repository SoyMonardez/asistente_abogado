"""Cliente de IA. La aplicación habla en el formato de mensajes de la API de Claude.

El modo simulado arma las respuestas con código a partir de lo que el sistema le muestra: no gasta
y no interpreta derecho, solo copia pasajes literales. Sirve para probar todo el circuito.
"""
import itertools
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from .compuertas import BUSQUEDAS_OBLIGATORIAS, MIN_CITA, normalizar, plano
from .router_modelos import Router, Uso


class ErrorIA(Exception):
    """Falla del proveedor, con un mensaje para la abogada. sin_cobro: es seguro que no se cobró."""

    def __init__(self, mensaje: str, *, sin_cobro: bool = False):
        super().__init__(mensaje)
        self.sin_cobro = sin_cobro


@dataclass(frozen=True)
class Respuesta:
    contenido: list[dict]  # bloques "text" y "tool_use", como los devuelve la API
    fin: str = "end_turn"  # end_turn | tool_use | max_tokens | refusal
    uso: Uso = field(default_factory=Uso)


class ClienteIA(Protocol):
    simulado: bool

    def llamar(self, funcion: str, *, sistema: str, mensajes: list[dict],
               herramientas: list[dict] | None = None, formato: dict | None = None) -> Respuesta: ...


def texto_de(r: Respuesta) -> str:
    return "".join(b.get("text", "") for b in r.contenido if b.get("type") == "text")


def datos_de(mensaje: dict) -> dict:
    """Lo que va entre <datos> en un mensaje armado por el sistema."""
    return json.loads(re.search(r"<datos>(.*)</datos>", mensaje["content"], re.S).group(1))


_ids = itertools.count(1)


def usar(*llamadas: tuple[str, dict]) -> Respuesta:
    """Respuesta que pide herramientas."""
    return Respuesta([{"type": "tool_use", "id": f"simulado_{next(_ids)}", "name": n, "input": i}
                      for n, i in llamadas], fin="tool_use")


def escribir(texto: str) -> Respuesta:
    return Respuesta([{"type": "text", "text": texto}])


# Un guion reemplaza, en orden, las respuestas de una función. Sirve para probar casos trampa.
Guion = dict[str, list[Respuesta | Callable[[list[dict]], Respuesta]]]


class IASimulada:
    simulado = True

    def __init__(self, guion: Guion | None = None):
        self.guion = {k: list(v) for k, v in (guion or {}).items()}
        self.llamadas: list[str] = []

    def llamar(self, funcion, *, sistema, mensajes, herramientas=None, formato=None) -> Respuesta:
        self.llamadas.append(funcion)
        if self.guion.get(funcion):
            r = self.guion[funcion].pop(0)
            return r(mensajes) if callable(r) else r
        if funcion in ("investigar", "investigar_profundo", "investigar_intermedio", "analizar", "corregir"):
            return investigador_simulado(mensajes, herramientas)
        if funcion == "marcar":
            return _marcador(mensajes)
        if funcion == "nombrar":
            return _nombrador(mensajes)
        if funcion == "conversar":
            return _conversador(mensajes)
        if funcion == "afinar":
            return _afinador(mensajes)
        if funcion == "leer_imagen":
            return escribir("[Lectura simulada] El modo de IA es de prueba: el archivo no se analizó.\n"
                            "Descripción: archivo de prueba sin leer.")
        if funcion == "verificar":
            return _verificador(mensajes)
        if funcion == "presentar":
            return _presentador(mensajes)
        raise ValueError(f"No hay simulación para {funcion}")


class IAReal:
    """Claude por la API oficial. Sin modelos de respaldo automáticos: ante una falla se informa."""

    simulado = False

    def __init__(self, router: Router, api_key: str, *, cliente=None):
        import anthropic

        self.router = router
        self.cliente = cliente or anthropic.Anthropic(api_key=api_key, timeout=600, max_retries=2)

    def llamar(self, funcion, *, sistema, mensajes, herramientas=None, formato=None) -> Respuesta:
        import anthropic

        f = self.router.funcion(funcion)
        p = self.router.parametros(funcion)
        # En caché solo entra lo fijo (herramientas y prompt). Nunca la consulta ni el expediente,
        # que van en los mensajes, después del último punto de caché.
        bloque = {"type": "text", "text": sistema}
        if "prompt" in f.cache:
            bloque["cache_control"] = {"type": "ephemeral"}
        if formato:
            p["output_config"] = {**p["output_config"], "format": formato}
        pedido = {**p, "system": [bloque], "messages": mensajes} | ({"tools": herramientas} if herramientas else {})
        try:
            r = self.cliente.messages.create(**pedido)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise ErrorIA("La clave de la IA no es válida o no tiene permiso.", sin_cobro=True) from None
        except anthropic.RateLimitError:
            raise ErrorIA("La IA está saturada. Probá de nuevo en unos minutos.", sin_cobro=True) from None
        except anthropic.BadRequestError:
            raise ErrorIA("La IA rechazó el pedido. Avisale al administrador.", sin_cobro=True) from None
        except anthropic.APIStatusError:
            raise ErrorIA("La IA no respondió bien. Se puede volver a intentar.") from None
        except anthropic.APIConnectionError:
            raise ErrorIA("No se pudo conectar con la IA. Se puede volver a intentar.") from None
        u = r.usage
        uso = Uso(entrada=u.input_tokens, salida=u.output_tokens, cache_lectura=u.cache_read_input_tokens or 0,
                  cache_escritura=u.cache_creation_input_tokens or 0,
                  busquedas_web=(u.server_tool_use.web_search_requests or 0) if u.server_tool_use else 0)
        # Los bloques vuelven tal cual (también los de razonamiento): la API exige reenviarlos sin cambios.
        return Respuesta([b.to_dict() for b in r.content], fin=r.stop_reason or "end_turn", uso=uso)


def crear_ia(modo: str, router: Router, api_key: str | None) -> ClienteIA:
    if modo == "simulado":
        return IASimulada()
    if not api_key:
        raise ErrorIA("Falta ANTHROPIC_API_KEY para usar la IA real.", sin_cobro=True)
    return IAReal(router, api_key)


# --- investigador -----------------------------------------------------------
LECTURAS_SIMULADAS = 4
_PISTAS = {"principal": "", "excepciones": " salvo excepto", "derogaciones": " derogada deroga",
           "transitorias": " transitoria", "competencia": " competencia juez tribunal",
           "posicion_contraria": " no corresponde"}
_ETIQUETA = {"norma": "norma", "fallo": "jurisprudencia", "doctrina": "doctrina", "expediente": "hecho"}
LECTURAS_EXPEDIENTE = 2
LECTURAS_MAPA = 8


def _pares(mensajes: list[dict]) -> list[tuple[dict, dict]]:
    """(pedido de herramienta, resultado) de toda la conversación, en orden."""
    usos = {b["id"]: b for m in mensajes if m["role"] == "assistant" for b in m["content"]
            if b.get("type") == "tool_use"}
    return [(usos[b["tool_use_id"]], b) for m in mensajes if m["role"] == "user" and isinstance(m["content"], list)
            for b in m["content"] if b.get("type") == "tool_result" and b["tool_use_id"] in usos]


def investigador_simulado(mensajes: list[dict], herramientas: list[dict] | None = None) -> Respuesta:
    """Busca todo lo obligatorio (y en el expediente, si hay), lee lo primero y concluye con copias literales."""
    consulta = re.search(r"<consulta>(.*?)</consulta>", mensajes[0]["content"], re.S).group(1).strip()
    pares = [(u, r) for u, r in _pares(mensajes) if not r.get("is_error")]
    hechas = {u["input"]["motivo"] for u, _ in pares if u["name"] == "buscar"}
    pedidos = [("buscar", {"texto": consulta + _PISTAS[m], "motivo": m}) for m in _PISTAS if m not in hechas]
    if any(h["name"] == "buscar_expediente" for h in herramientas or []) \
            and not any(u["name"] == "buscar_expediente" for u, _ in pares):
        pedidos.append(("buscar_expediente", {"texto": consulta}))
    if pedidos:
        return usar(*pedidos)
    lecturas = [json.loads(r["content"]) for u, r in pares if u["name"] == "leer"]
    if not lecturas:
        encontrados = sorted(((u["input"]["motivo"] != "principal", x["bloque_id"]) for u, r in pares
                              if u["name"] == "buscar" for x in json.loads(r["content"])), key=lambda p: p[0])
        del_expediente = [x["bloque_id"] for u, r in pares if u["name"] == "buscar_expediente"
                          for x in json.loads(r["content"])]
        ids = (list(dict.fromkeys(i for _, i in encontrados))[:LECTURAS_SIMULADAS]
               + list(dict.fromkeys(del_expediente))[:LECTURAS_EXPEDIENTE])
        if ids:
            return usar(*(("leer", {"bloque_id": i}) for i in ids))
    mapa = re.search(r"<mapa>(.*?)</mapa>", mensajes[0]["content"], re.S)
    del_mapa = [{"fuente": {"tipo": "expediente"}, "vigencia": {"estado": "no_aplica"},
                 "bloques": [{"id": x["bloque_id"], "rol": "texto", "texto": x["texto"]}]}
                for x in json.loads(mapa.group(1))[:LECTURAS_MAPA]] if mapa else []
    pendientes = ["¿Hay otras personas que hayan presenciado lo que se cuenta?"] if mapa else []
    return usar(("concluir", {"afirmaciones": _afirmaciones(del_mapa + lecturas), "pendientes": pendientes}))


def _afirmaciones(lecturas: list[dict]) -> list[dict]:
    salida, vistos = [], set()
    for lectura in lecturas:
        f, derogada = lectura["fuente"], lectura["vigencia"]["estado"] == "derogada"
        for b in lectura["bloques"]:
            cita = b["texto"].strip()
            if b["id"] in vistos or len(normalizar(cita)) < MIN_CITA:
                continue
            vistos.add(b["id"])
            rol = b.get("rol", "texto")
            if f["tipo"] == "fallo" and rol not in {"decision", "disidencia"}:
                continue  # sin clasificar o argumento de parte: no se presenta como criterio
            prefijo = ("Derogada: " if derogada else "") + ("En disidencia: " if rol == "disidencia" else "")
            salida.append({"id": f"a{len(salida) + 1}", "tipo": "sustento" if salida else "conclusion",
                           "etiqueta": _ETIQUETA[f["tipo"]], "texto": prefijo + cita, "texto_hablado": "",
                           "seccion": "cronologia" if f["tipo"] == "expediente" else "general",
                           "citas": [{"bloque_id": b["id"], "texto": cita}]})
    return salida


# --- verificador y presentador -----------------------------------------------
def _verificador(mensajes: list[dict]) -> Respuesta:
    """Solo confirma copias literales: nunca aprueba lo que no puede comprobar."""
    veredictos = []
    for a in datos_de(mensajes[-1])["afirmaciones"]:
        literal = all(normalizar(c["texto_citado"]) in normalizar(a["texto"]) for c in a["citas"])
        veredictos.append({"id": a["id"], "veredicto": "respalda" if literal else "parcial",
                           "motivo": "Copia literal del pasaje." if literal
                           else "El simulador solo confirma copias literales."})
    return escribir(json.dumps({"veredictos": veredictos}, ensure_ascii=False))


def _nombrador(mensajes: list[dict]) -> Respuesta:
    """Las primeras palabras de la primera línea, sin el rótulo ("Pregunta:", "Documento:")."""
    datos = datos_de(mensajes[-1])
    primera = re.sub(r"^[^:]{1,20}:\s*", "", datos["contenido"].strip().splitlines()[0])
    palabras = re.findall(r"[\wáéíóúñÁÉÍÓÚÑ/.-]+", primera)[:6]
    nombre = " ".join(palabras) or "Sin nombre"
    if datos["tipo"] == "expediente":
        nombre = f"Caso: {nombre}"
    return escribir(json.dumps({"nombre": nombre[:1].upper() + nombre[1:]}, ensure_ascii=False))


def _conversador(mensajes: list[dict]) -> Respuesta:
    """En simulación, los saludos ya fueron resueltos antes de llamar al modelo."""
    mensaje = plano(datos_de(mensajes[-1])["mensaje"])
    if re.search(r"\b(?:charlar|conversar|contarte algo|tuve un dia|ayudame a organizar|como uso)\b", mensaje):
        return escribir(json.dumps({"accion": "responder", "respuesta": "Contame un poco más. ¿Qué necesitás?"}))
    return escribir(json.dumps({"accion": "investigar", "respuesta": ""}))


def _afinador(mensajes: list[dict]) -> Respuesta:
    """Saca muletillas sueltas; no corrige palabras (eso lo hace solo el modelo real)."""
    dictado = re.search(r"<dictado>\n?(.*?)\n?</dictado>", mensajes[-1]["content"], re.S).group(1)
    limpio = re.sub(r"(?i)(?:^|(?<=[\s,]))(?:eh+|em+|este|o sea|viste),?\s+", "", dictado).strip()
    limpio = limpio[:1].upper() + limpio[1:]
    return escribir(json.dumps({"texto": limpio}, ensure_ascii=False))


def _marcador(mensajes: list[dict]) -> Respuesta:
    """Marca uno de cada tres pasajes: alcanza para probar el análisis de expedientes largos."""
    marcas = [{"bloque_id": x["bloque_id"], "seccion": "cronologia", "resumen": x["texto"][:100]}
              for x in datos_de(mensajes[-1])["pasajes"][::3]]
    return escribir(json.dumps({"marcas": marcas}, ensure_ascii=False))


_TRANSICIONES = {"conclusion": "Esto es lo que encontré en las fuentes cargadas:", "sustento": "En qué se apoya:",
                 "contraria": "Hay otra mirada:", "incertidumbre": "Lo que falta confirmar:"}


def _presentador(mensajes: list[dict]) -> Respuesta:
    orden = list(_TRANSICIONES)
    segmentos, anterior = [], None
    for a in sorted(datos_de(mensajes[-1])["afirmaciones"], key=lambda a: orden.index(a["tipo"])):
        if a["tipo"] != anterior:
            segmentos.append({"texto": _TRANSICIONES[a["tipo"]]})
            anterior = a["tipo"]
        segmentos.append({"claim_id": a["id"]})
    return escribir(json.dumps({"segmentos": segmentos}, ensure_ascii=False))
