"""Compuertas de validación: código puro, sin IA ni base de datos.

Reciben lo que propuso el investigador y los bloques reales, y devuelven fallas.
Una lista vacía significa que pasó estas reglas, no que la interpretación sea correcta:
después la revisa el verificador independiente y, siempre, la abogada.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

ETIQUETAS = {"hecho", "norma", "interpretacion", "jurisprudencia", "doctrina", "conclusion"}
BUSQUEDAS_OBLIGATORIAS = ("excepciones", "derogaciones", "transitorias", "competencia", "posicion_contraria")
MIN_CITA = 20


@dataclass(frozen=True)
class BloqueFuente:
    id: int
    texto: str
    articulo_completo: str
    articulo: str | None = None
    rol: str = "texto"  # en fallos: decision | disidencia | argumento_parte | sin_clasificar
    tipo: str = "norma"  # norma | fallo | doctrina | expediente
    oficial: bool = True
    jurisdiccion: str = "nacional"
    titulo: str = ""
    numero: str | None = None
    fecha: date | None = None
    tribunal: str | None = None
    caratula: str | None = None
    derogada: bool = False


@dataclass(frozen=True)
class Cita:
    bloque_id: int
    texto: str


@dataclass(frozen=True)
class Afirmacion:
    id: str
    etiqueta: str
    texto: str
    citas: tuple[Cita, ...]
    texto_hablado: str = ""
    calculos: tuple[str, ...] = ()


@dataclass(frozen=True)
class Contexto:
    bloques: dict[int, BloqueFuente]
    leidos: frozenset[int]
    jurisdiccion: str = "san_juan"
    calculos: dict[str, str] = field(default_factory=dict)  # resultados producidos por código


@dataclass(frozen=True)
class Falla:
    codigo: str
    detalle: str


# --- normalización -----------------------------------------------------------
_TIPOGRAFIA = str.maketrans({"“": '"', "”": '"', "«": '"', "»": '"', "‘": "'", "’": "'",
                             "–": "-", "—": "-", "\xad": None, "​": None, "\xa0": " "})


def normalizar(t: str) -> str:
    """Iguala espacios, comillas, guiones y cortes de renglón. No toca palabras ni números."""
    t = unicodedata.normalize("NFC", t).translate(_TIPOGRAFIA)
    t = re.sub(r"(?<=[a-záéíóúñü])-\n(?=[a-záéíóúñü])", "", t)
    return re.sub(r"\s+", " ", t).strip()


def plano(t: str) -> str:
    t = unicodedata.normalize("NFD", normalizar(t).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


# --- números, leyes, artículos, fechas ---------------------------------------
_UNIDADES = {p: i for i, p in enumerate(
    "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis "
    "diecisiete dieciocho diecinueve veinte veintiuno veintidos veintitres veinticuatro veinticinco "
    "veintiseis veintisiete veintiocho veintinueve".split())}
_UNIDADES["veintiun"] = 21
_DECENAS = {p: (i + 3) * 10 for i, p in enumerate(
    "treinta cuarenta cincuenta sesenta setenta ochenta noventa".split())}
_CENTENAS = {"cien": 100, "ciento": 100, "doscientos": 200, "trescientos": 300, "cuatrocientos": 400,
             "quinientos": 500, "seiscientos": 600, "setecientos": 700, "ochocientos": 800, "novecientos": 900}
_CENTENAS |= {k[:-2] + "as": v for k, v in _CENTENAS.items() if k.endswith("tos")}
_FRACCIONES = {"mitad": "1/2", "tercio": "1/3", "tercios": "1/3", "cuarto": "1/4", "doble": "x2", "triple": "x3"}
_MESES = {m: i + 1 for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split())}
_MESES["setiembre"] = 9

_LEY = re.compile(r"\b(?:ley(?:es)?|decreto(?:[ -]ley)?|acordada|resolucion)\s*(?:nacional |provincial )?"
                  r"(?:n[°ºo]?\.?\s*)?(\d{1,3}(?:\.\d{3})+|\d{2,6})(?:\s*[/-]\s*([a-z]\b|\d{2,4}))?")
_ART = re.compile(r"\bart(?:iculo|s|iculos)?\.?\s*(?:n[°º]\s*)?(\d{1,4}[°º]?(?:\s*(?:bis|ter|quater|quinquies|sexies|septies)\b)?"
                  r"(?:(?:\s*,\s*|\s+y\s+|\s+e\s+|\s+a\s+|\s+al\s+)\d{1,4}[°º]?(?:\s*(?:bis|ter|quater)\b)?)*)")
_FECHA_NUM = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_FECHA_TXT = re.compile(r"\b(\d{1,2})[°º]?\s+de\s+(" + "|".join(_MESES) + r")\s+(?:de|del)\s+(?:ano\s+)?(\d{4})\b")


def _entero(t: str) -> str:
    return re.sub(r"\.(?=\d{3}\b)", "", t)


def leyes(p: str) -> set[str]:
    return {_entero(n) + (f"-{s}" if s else "") for n, s in _LEY.findall(p)}


def articulos(p: str) -> set[str]:
    salida = set()
    for grupo in _ART.findall(p):
        salida |= {re.sub(r"[°º\s]", "", a) for a in
                   re.findall(r"\d{1,4}[°º]?(?:\s*(?:bis|ter|quater|quinquies|sexies|septies)\b)?", grupo)}
    return salida


def fechas(p: str) -> set[tuple[int, int, int]]:
    return ({(int(a), int(m), int(d)) for d, m, a in _FECHA_NUM.findall(p)}
            | {(int(a), _MESES[m], int(d)) for d, m, a in _FECHA_TXT.findall(p)})


_MEDIDAS = {"ano": "ano", "anos": "ano", "mes": "mes", "meses": "mes", "semana": "semana", "semanas": "semana",
            "dia": "dia", "dias": "dia", "hora": "hora", "horas": "hora", "jornada": "jornada", "jornadas": "jornada",
            "%": "%", "$": "peso", "peso": "peso", "pesos": "peso", "dolar": "dolar", "dolares": "dolar",
            "sueldo": "sueldo", "sueldos": "sueldo", "salario": "sueldo", "salarios": "sueldo",
            "remuneracion": "sueldo", "remuneraciones": "sueldo", "jus": "jus", "grado": "grado", "grados": "grado"}
_CALIFICA = {"habil": "habil", "habiles": "habil", "corrido": "corrido", "corridos": "corrido"}
_ORDINALES = {r + g: str(i + 1) for i, r in enumerate("primer segund tercer cuart quint sext".split()) for g in "oa"}
_ORDINALES |= {"primer": "1", "tercer": "3"}
_PARTES = {"tercera": "1/3", "terceras": "1/3", "cuarta": "1/4", "cuartas": "1/4", "quinta": "1/5", "quintas": "1/5"}
_NO_FRACCION = {"lugar", "parrafo", "inciso", "apartado", "punto", "orden", "grado"}
_SUELDOS = {"sueldo", "sueldos", "salario", "salarios", "remuneracion", "remuneraciones"}
# "7 y 1/2" es siete y medio, no un 1 y un 2. Las fechas y los números de norma se sacan antes.
_TOKEN = re.compile(r"(?<![\d/])\d{1,2}/\d{1,2}(?![\d/])|\d+(?:\.\d{3})*(?:,\d+)?|[%$]|[a-z]+")


def cantidades(p: str) -> list[tuple[str, str]]:
    """(valor, medida) en orden. 'dos (2) años hábiles' da ('2', 'ano habil'); sin medida, ''."""
    for patron in (_FECHA_NUM, _FECHA_TXT, _LEY, _ART):
        p = patron.sub(" ; ", p)
    tk = _TOKEN.findall(re.sub(r"\bpor ciento\b", "%", p))
    ver = lambda k: tk[k] if 0 <= k < len(tk) else ""  # noqa: E731
    halladas: list[list] = []  # [valor, medida, posición inicial, posición siguiente]
    i = 0
    while i < len(tk):
        w, sig = tk[i], ver(i + 1)
        if w[0].isdigit():
            halladas.append([_entero(w).replace(",", "."), "", i, i + 1])
        elif w in {"un", "una", "uno"} and (sig in _MEDIDAS or sig == "1" or (
                sig in {"a", "o"} and (ver(i + 2)[:1].isdigit() or ver(i + 2) in _UNIDADES or ver(i + 2) in _DECENAS))):
            halladas.append(["1", "", i, i + 1])
        elif w in _ORDINALES and sig in {"grado", "grados"}:
            halladas.append([_ORDINALES[w], "", i, i + 1])
        elif w in _PARTES and sig in {"parte", "partes"}:
            halladas.append([_PARTES[w], "", i, i + 2])
        elif w in {"medio", "media"} and (sig in _MEDIDAS or (ver(i - 1) == "y" and (
                ver(i - 2) in _MEDIDAS or ver(i - 2)[:1].isdigit() or ver(i - 2) in _UNIDADES or ver(i - 2) in _DECENAS))):
            halladas.append(["1/2", "", i, i + 1])
        elif w in _FRACCIONES and sig not in _NO_FRACCION:
            halladas.append([_FRACCIONES[w], "", i, i + 1])
        else:
            total = parcial = 0
            j = i
            while j < len(tk):
                x = tk[j]
                if x in _UNIDADES and not (x == "uno" and j == i):
                    parcial += _UNIDADES[x]
                elif x in _DECENAS:
                    parcial += _DECENAS[x]
                elif x in _CENTENAS:
                    parcial += _CENTENAS[x]
                elif x == "mil":
                    total, parcial = (total + (parcial or 1)) * 1000, 0
                elif x == "y" and j > i and tk[j - 1] in _DECENAS and 0 < _UNIDADES.get(ver(j + 1), 0) < 10:
                    pass
                else:
                    break
                j += 1
            if j == i:
                i += 1
                continue
            halladas.append([str(total + parcial), "", i, j])
        i = halladas[-1][3]
    # De atrás para adelante: en "uno a seis años" y "dos (2) años" la medida vale para ambos.
    extra = []
    for k in range(len(halladas) - 1, -1, -1):
        h = halladas[k]
        prox = halladas[k + 1] if k + 1 < len(halladas) else None
        if ver(h[3]) in _MEDIDAS:
            h[1] = _MEDIDAS[ver(h[3])]
            if ver(h[3] + 1) in _CALIFICA:
                h[1] += " " + _CALIFICA[ver(h[3] + 1)]
            # "un mes de sueldo" también es "un sueldo" (no al revés: un año de sueldos no es un sueldo).
            if h[1] == "mes" and ver(h[3] + 1) == "de" and ver(h[3] + 2) in _SUELDOS:
                extra.append((h[0], "sueldo"))
        elif ver(h[2] - 1) == "$":
            h[1] = "peso"
        elif prox and (prox[2] == h[3] and prox[0] == h[0] or prox[2] == h[3] + 1 and ver(h[3]) in {"a", "o", "y", "hasta"}):
            h[1] = prox[1]
    return [(v, m) for v, m, *_ in halladas] + extra


def numeros(p: str) -> set[str]:
    """Cifras y números en palabras, con la misma forma: 'dos' y '2' son iguales."""
    return {v for v, _ in cantidades(p)}


def medidas(p: str) -> set[tuple[str, str]]:
    return {(v, m) for v, m in cantidades(p) if m}


# --- menciones de fallos -----------------------------------------------------
_NOMBRE = r"[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ.]*"
_PARTES_JUICIO = re.compile(rf"({_NOMBRE})[\"”»,]*\s+(?:c/|c\.|vs?\.|vs|contra|s/)\s*(?:el |la |los |las )?[\"“«]*({_NOMBRE}|(?<=s/)\w+|(?<=s/ )\w+)")
_PRECEDENTE = re.compile(rf"\b(?:[Ff]allo|[Cc]aso|[Pp]recedente|[Aa]utos|[Pp]lenario|[Cc]ausa)s?\s+(?:de\s+)?[\"“«']*({_NOMBRE})")
_TOMO = re.compile(r"\bfallos:?\s*(\d{2,3}:\d+)")
_VOZ_JUDICIAL = re.compile(
    r"\b(la corte|csjn|los tribunales|la jurisprudencia|la camara|el tribunal|los jueces|el plenario)\b.{0,60}?"
    r"\b(resolvi\w+|sostuv\w+|sostien\w+|entend\w+|entiend\w+|fallo|dijo|considera\w*|interpret\w+|fij\w+|admit\w+|rechaz\w+)")


def precedentes(texto: str) -> set[str]:
    """Nombres propios y tomos con los que el texto alude a un fallo concreto."""
    salida = {plano(n).strip(".") for par in _PARTES_JUICIO.findall(normalizar(texto)) for n in par if n}
    salida |= {plano(n).strip(".") for n in _PRECEDENTE.findall(normalizar(texto))}
    return salida | set(_TOMO.findall(plano(texto)))


# --- compuertas --------------------------------------------------------------
_EXCEPCION = re.compile(r"\b(salvo|excepto|excepcion|a menos que|con excepcion|no obstante|sin perjuicio|"
                        r"no sera aplicable|no se aplica|quedan? excluid[oa]s?)\b")
# "En caso de incumplimiento de esta prohibición" remite a otra oración: no niega nada por sí misma.
_NEGACION = re.compile(r"\b(no|nunca|jamas|tampoco|ningun[oa]?|(?<!esta )(?<!dicha )(?<!tal )(?<!esa )prohib\w+|"
                       r"improcedente|nul[oa]s?)\b")
_VACIAS = set("para como sobre desde cuando donde este esta estos estas dicho dicha dichos dichas presente caso casos "
              "sera seran podra podran haya hayan otra otro otras otros toda todo todas todos cual cuales "
              "articulo articulos inciso incisos parrafo ley leyes norma normas dispuesto establecido previsto "
              "prevista supuesto supuestos".split())


def _cercano(completo: str, citas: list[str]) -> str:
    """Los párrafos del artículo donde está lo citado y el que sigue: ahí una salvedad cambia lo citado.
    Las de otros párrafos (un inciso que trata otra cosa) las revisa el verificador, que ve el artículo entero."""
    parrafos = [x for x in completo.split("\n") if x.strip()]
    planos = [plano(x) for x in parrafos]
    elegidos = set()
    for cita in map(plano, citas):
        donde = [i for i, x in enumerate(planos) if cita[:60] in x or cita[-60:] in x]
        if not donde:
            return completo  # no se pudo ubicar: se mira todo el artículo
        elegidos |= set(range(min(donde), max(donde) + 2))
    return "\n".join(parrafos[i] for i in sorted(elegidos) if i < len(parrafos)) or completo


def _salvedades(completo: str) -> list[tuple[str, set[str]]]:
    """Cada salvedad del artículo: el fragmento ("salvo prueba en contrario") y sus palabras propias."""
    p = plano(completo)
    original = normalizar(completo)
    legible = original if len(original) == len(p) else p
    salida = []
    for m in _EXCEPCION.finditer(p):
        fin = m.end() + (re.search(r"[,.;:()]|$", p[m.end():m.end() + 90]).start())
        palabras = {w for w in re.findall(r"[a-z]{4,}|\d+", p[m.end():fin]) if w not in _VACIAS}
        salida.append((legible[m.start():fin].strip(), palabras))
    return salida


def _existencia(a: Afirmacion, c: Contexto):
    if a.etiqueta not in ETIQUETAS:
        yield Falla("etiqueta_invalida", a.etiqueta)
    if not a.citas:
        yield Falla("sin_citas", "La afirmación no tiene ninguna fuente")
    for cita in a.citas:
        if cita.bloque_id not in c.bloques:
            yield Falla("fuente_inexistente", f"No existe el bloque {cita.bloque_id}")
        elif cita.bloque_id not in c.leidos:
            yield Falla("fuente_no_leida", f"El bloque {cita.bloque_id} no se leyó en esta investigación")


def _literal(a: Afirmacion, c: Contexto):
    for cita in a.citas:
        texto, real = normalizar(cita.texto), normalizar(c.bloques[cita.bloque_id].texto)
        if texto not in real:
            yield Falla("cita_alterada", f"La cita no es copia literal del bloque {cita.bloque_id}")
        elif len(texto) < MIN_CITA and texto != real:
            yield Falla("cita_muy_corta", "La cita no alcanza para sustentar la afirmación")


def _datos(a: Afirmacion, c: Contexto):
    """Todo dato duro del texto tiene que estar en los bloques citados o en la ficha de la fuente."""
    citados = [c.bloques[x.bloque_id] for x in a.citas]
    soporte = plano(" \n ".join(b.articulo_completo for b in citados))
    titulos = plano(" ".join(f"{b.titulo} {b.caratula or ''} {b.tribunal or ''}" for b in citados))
    leyes_ok = leyes(soporte) | leyes(titulos) | {_entero(plano(b.numero)) for b in citados if b.numero}
    # Un artículo leído en esta investigación se puede nombrar ("como dice el art. 182"); uno inventado, no.
    # Que lo que se le atribuye sea correcto lo revisa el verificador, que ve el número de cada artículo citado.
    leidos = [c.bloques[i] for i in c.leidos if i in c.bloques]
    arts_ok = articulos(soporte) | {plano(b.articulo).replace(" ", "") for b in citados + leidos if b.articulo}
    fechas_ok = fechas(soporte) | fechas(titulos) | {(b.fecha.year, b.fecha.month, b.fecha.day) for b in citados if b.fecha}
    # Las cifras deben estar en el fragmento resaltado, no en cualquier parte del artículo.
    visible = [plano(x.texto) for x in a.citas] + [plano(c.calculos[k]) for k in a.calculos if k in c.calculos]
    medidas_ok = set().union(*map(medidas, visible))
    # "el 182" o "la 27.802" a secas: un número de artículo o de ley con respaldo no es una cifra suelta.
    referencias = {m.group() for x in arts_ok if (m := re.match(r"\d+", x))} | {x.split("-")[0] for x in leyes_ok}
    numeros_ok = (set().union(*map(numeros, visible)) | numeros(titulos) | {str(f[0]) for f in fechas_ok}
                  | referencias)
    for k in a.calculos:
        if k not in c.calculos:
            yield Falla("calculo_inexistente", f"El cálculo {k} no lo hizo el sistema")
    for origen in (a.texto, a.texto_hablado):
        p = plano(origen)
        for nombre, hallado, permitido in (("ley", leyes(p), leyes_ok), ("articulo", articulos(p), arts_ok),
                                           ("fecha", fechas(p), fechas_ok), ("numero", numeros(p), numeros_ok),
                                           ("medida", medidas(p), medidas_ok)):
            for dato in sorted(hallado - permitido, key=str):
                yield Falla(f"{nombre}_sin_respaldo", f"{dato} no figura en lo citado")


def _tipo_de_fuente(a: Afirmacion, c: Contexto):
    citados = [c.bloques[x.bloque_id] for x in a.citas]
    if a.etiqueta == "hecho":
        if any(b.tipo != "expediente" for b in citados):
            yield Falla("fuente_inadecuada", "Un hecho se apoya en el expediente")
        return
    if any(b.tipo == "expediente" for b in citados):
        yield Falla("documento_privado", "Un documento del expediente no sustenta derecho")
    if a.etiqueta == "doctrina":
        if any(b.tipo != "doctrina" for b in citados):
            yield Falla("fuente_inadecuada", "La doctrina debe citar doctrina")
        return
    if not any(b.oficial and b.tipo in {"norma", "fallo"} for b in citados):
        yield Falla("sin_fuente_oficial", "Falta una fuente oficial")
    if a.etiqueta == "norma" and any(b.tipo != "norma" or not b.oficial for b in citados):
        yield Falla("fuente_inadecuada", "El texto de una norma debe citar la norma oficial")
    if a.etiqueta == "jurisprudencia" and any(b.tipo != "fallo" or not b.oficial for b in citados):
        yield Falla("fallo_sin_documento", "La jurisprudencia exige el fallo oficial")


def _fallos(a: Afirmacion, c: Contexto):
    citados = [c.bloques[x.bloque_id] for x in a.citas]
    p = plano(a.texto)
    conocido = plano(" ".join([b.caratula or "" for b in citados if b.tipo == "fallo"] + [x.texto for x in a.citas]))
    for nombre in sorted(precedentes(a.texto) | precedentes(a.texto_hablado)):
        if not re.search(rf"(?<!\w){re.escape(nombre)}(?!\w)", conocido):
            yield Falla("fallo_sin_documento", f"Alude a un fallo que no está citado: {nombre}")
    # Si la propia norma citada dice "el tribunal resolverá…", no es jurisprudencia.
    if a.etiqueta != "doctrina" and not any(b.tipo == "fallo" for b in citados) \
            and any(m.group(0) not in conocido for m in _VOZ_JUDICIAL.finditer(p)):
        yield Falla("fallo_sin_documento", "Atribuye un criterio a los tribunales sin citar un fallo")
    for b in citados:
        if b.tipo != "fallo":
            continue
        if not (b.tribunal and b.fecha and b.caratula):
            yield Falla("fallo_incompleto", "Falta tribunal, fecha o carátula")
        if b.rol == "disidencia" and not re.search(r"\b(disidencia|minoria|voto disidente)\b", p):
            yield Falla("disidencia_como_decision", "Presenta una disidencia como si fuera la decisión")
        elif b.rol == "argumento_parte" and not re.search(
                r"\b(actora?|demandad[oa]|recurrente|apelante|defensa|querella|parte)\b.*\b(aleg|sostuv|argument|plante|afirm)", p):
            yield Falla("argumento_como_decision", "Presenta el argumento de una parte como decisión")
        elif b.rol not in {"decision", "disidencia", "argumento_parte"}:
            yield Falla("rol_sin_clasificar", "Falta indicar qué parte del fallo se cita")


def _alcance(a: Afirmacion, c: Contexto):
    p = plano(a.texto)
    for cita in a.citas:
        b = c.bloques[cita.bloque_id]
        if b.tipo == "expediente":
            continue
        if b.jurisdiccion not in {"nacional", c.jurisdiccion} and b.tipo != "doctrina":
            yield Falla("jurisdiccion_equivocada", f"La fuente es de {b.jurisdiccion}")
        completo = plano(b.articulo_completo)
        derogado = b.derogada or re.match(r"^\W*art\w*\W*\d+\w*\W*\(?\s*(articulo )?derogad[oa]\b", completo)
        if derogado and "derogad" not in p:
            yield Falla("norma_derogada", "Usa una norma derogada sin decirlo")
        cerca = _cercano(b.articulo_completo, [x.texto for x in a.citas
                                               if c.bloques[x.bloque_id].articulo_completo == b.articulo_completo])
        if b.tipo == "norma" and _EXCEPCION.search(plano(cerca)) and not _EXCEPCION.search(p) and not re.search(
                r"\b(excluy\w+|limit\w+|condicion\w*|siempre que|solo si|salvedad\w*)\b", p):
            # Vale nombrarla con otras palabras: "admite prueba en contrario" menciona "salvo prueba en contrario".
            for fragmento, palabras in _salvedades(cerca):
                if not palabras or len(palabras & set(re.findall(r"[a-z]{4,}|\d+", p))) < min(2, len(palabras)):
                    yield Falla("excepcion_omitida", f'El artículo dice "{fragmento}" y la afirmación no lo menciona')
                    break
        if a.etiqueta == "norma" and _NEGACION.search(plano(cita.texto)) and not _NEGACION.search(p):
            yield Falla("negacion_omitida", "La cita niega o prohíbe algo y la afirmación no")


def validar(a: Afirmacion, c: Contexto) -> list[Falla]:
    fallas = list(_existencia(a, c))
    if fallas:  # sin fuentes reales no tiene sentido seguir
        return fallas
    for regla in (_literal, _datos, _tipo_de_fuente, _fallos, _alcance):
        fallas += regla(a, c)
    return list(dict.fromkeys(fallas))


def validar_cierre(busquedas: dict[str, int]) -> list[Falla]:
    """Antes de concluir hay que haber buscado lo que podría contradecir el resultado."""
    return [Falla("busqueda_faltante", b) for b in BUSQUEDAS_OBLIGATORIAS if busquedas.get(b, 0) < 1]


VEREDICTOS = {"respalda", "parcial", "no_respalda"}


def estado_final(fallas: list[Falla], veredicto: str | None) -> str:
    """Solo se aprueba con todas las reglas en verde y un 'respalda' explícito."""
    if fallas or veredicto == "no_respalda" or (veredicto and veredicto not in VEREDICTOS):
        return "rechazada"
    return "aprobada" if veredicto == "respalda" else "no_verificada"
