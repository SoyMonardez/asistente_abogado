"""Chats exportados de WhatsApp (el .txt o el .zip con adjuntos), Android y iPhone.

Cada mensaje queda como un pasaje citable con su fecha y su autor. El texto se reescribe con un formato fijo,
"[dd/mm/aaaa hh:mm] Autor: mensaje", para que las fechas se puedan controlar igual que en cualquier cita.
"""
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime

# "3/3/25, 14:05 - Juan: hola" · "03/03/2025 2:05 p. m. - Juan: hola" · "[3/3/25, 14:05:22] Juan: hola"
_INICIO = re.compile(
    r"^[‎‏﻿]*\[?(?P<d>\d{1,2})[/.-](?P<m>\d{1,2})[/.-](?P<a>\d{2,4}),?\s+"
    r"(?P<h>\d{1,2}):(?P<min>\d{2})(?::\d{2})?(?:\s*(?P<ampm>[ap])\.?\s?m\.?)?\]?\s*(?:[-–]\s*)?(?P<resto>.*)$",
    re.I)
_ADJUNTO = re.compile(r"(?:<adjunto:\s*(?P<a>[^>]+)>|(?P<b>[\w-]+\.\w{2,5}) \((?:archivo adjunto|file attached)\))", re.I)
_OMITIDO = re.compile(r"^<(multimedia omitido|media omitted|imagen omitida|audio omitido|video omitido)>$", re.I)
MAX_AUTOR = 120


@dataclass
class Mensaje:
    fecha: datetime
    autor: str | None  # None: aviso del sistema ("Los mensajes están cifrados…")
    texto: str
    adjunto: str | None = None


def _encabezado(linea: str) -> tuple[datetime, str] | None:
    m = _INICIO.match(linea)
    if not m:
        return None
    anio = int(m["a"]) + (2000 if len(m["a"]) == 2 else 0)
    hora = int(m["h"]) % 12 + (12 if (m["ampm"] or "").lower() == "p" else 0) if m["ampm"] else int(m["h"])
    try:
        return datetime(anio, int(m["m"]), int(m["d"]), hora, int(m["min"])), m["resto"]
    except ValueError:
        return None


def es_chat(texto: str) -> bool:
    lineas = [x for x in texto.splitlines()[:60] if x.strip()]
    return len(lineas) >= 2 and sum(_encabezado(x) is not None for x in lineas) >= max(2, len(lineas) // 2)


def leer(texto: str) -> list[Mensaje]:
    mensajes: list[Mensaje] = []
    for linea in texto.replace("\r\n", "\n").split("\n"):
        e = _encabezado(linea)
        if e is None:
            if mensajes:  # continuación de un mensaje de varias líneas
                mensajes[-1].texto += "\n" + linea
            continue
        fecha, resto = e
        autor, cuerpo = None, resto
        if ": " in resto:
            posible, cuerpo_ = resto.split(": ", 1)
            if 0 < len(posible) <= MAX_AUTOR:
                autor, cuerpo = posible.strip("‎‪‬ "), cuerpo_
        mensajes.append(Mensaje(fecha, autor, cuerpo.strip("‎")))
    for m in mensajes:
        m.texto = m.texto.strip()
        a = _ADJUNTO.search(m.texto)
        if a:
            m.adjunto = (a["a"] or a["b"]).strip()
            m.texto = _ADJUNTO.sub(f"(adjunto: {m.adjunto})", m.texto).strip()
        elif _OMITIDO.match(m.texto):
            m.texto = "(archivo adjunto no incluido en la exportación)"
    return [m for m in mensajes if m.texto]


def linea(m: Mensaje) -> str:
    quien = f"{m.autor}: " if m.autor else "Aviso de WhatsApp: "
    return f"[{m.fecha:%d/%m/%Y %H:%M}] {quien}{m.texto}"


def abrir_zip(contenido: bytes) -> tuple[str, dict[str, bytes]] | None:
    """(texto del chat, adjuntos por nombre), o None si el zip no es una exportación de WhatsApp."""
    try:
        z = zipfile.ZipFile(io.BytesIO(contenido))
    except zipfile.BadZipFile:
        return None
    archivos = {i.filename.rsplit("/", 1)[-1]: i for i in z.infolist() if not i.is_dir()}
    # Límite contra zips que se expanden a gigas.
    if sum(i.file_size for i in archivos.values()) > 400 * 1024 * 1024:
        raise ValueError("El zip descomprimido supera los 400 MB")
    textos = [n for n in archivos if n.lower().endswith(".txt")]
    for nombre in sorted(textos, key=lambda n: (not n.lower().startswith(("_chat", "chat de whatsapp", "whatsapp chat")), n)):
        crudo = z.read(archivos[nombre])
        for cod in ("utf-8-sig", "cp1252"):
            try:
                texto = crudo.decode(cod)
                break
            except UnicodeDecodeError:
                continue
        else:
            continue
        if es_chat(texto):
            return texto, {n: z.read(i) for n, i in archivos.items() if n != nombre}
    return None
