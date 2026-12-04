"""Lectura de chats exportados de WhatsApp. Los chats son ficticios."""
import io
import zipfile
from datetime import datetime

from app.whatsapp import abrir_zip, es_chat, leer, linea

ANDROID = """3/3/25, 09:00 - Los mensajes y las llamadas están cifrados de extremo a extremo.
3/3/25, 14:05 - Juan Pérez: Hola María, mañana no vengas más.
Ya está decidido.
3/3/25, 14:07 - María Gómez: ¿Me estás despidiendo por WhatsApp?
4/3/25, 8:15 - Juan Pérez: IMG-20250304-WA0001.jpg (archivo adjunto)
4/3/25, 8:16 - María Gómez: <Multimedia omitido>
"""
IPHONE = """[3/3/25, 2:05:10 p. m.] Juan Pérez: Hola María
[3/3/25, 2:07:00 p. m.] María Gómez: <adjunto: 00000012-PHOTO-2025-03-03-14-07-00.jpg>
[03/03/2025, 23:59:59] +54 9 264 555-1234: Soy el contador
"""


def test_android():
    m = leer(ANDROID)
    assert es_chat(ANDROID)
    assert [x.autor for x in m] == [None, "Juan Pérez", "María Gómez", "Juan Pérez", "María Gómez"]
    assert m[1].fecha == datetime(2025, 3, 3, 14, 5) and m[1].texto == "Hola María, mañana no vengas más.\nYa está decidido."
    assert m[3].adjunto == "IMG-20250304-WA0001.jpg" and m[3].texto == "(adjunto: IMG-20250304-WA0001.jpg)"
    assert m[4].texto == "(archivo adjunto no incluido en la exportación)"
    assert linea(m[1]).startswith("[03/03/2025 14:05] Juan Pérez: Hola María")
    assert linea(m[0]).startswith("[03/03/2025 09:00] Aviso de WhatsApp: ")


def test_iphone_doce_horas_y_telefonos():
    m = leer(IPHONE)
    assert [x.fecha.hour for x in m] == [14, 14, 23]
    assert m[1].adjunto == "00000012-PHOTO-2025-03-03-14-07-00.jpg"
    assert m[2].autor == "+54 9 264 555-1234"


def test_texto_comun_no_es_chat():
    assert not es_chat("Carta documento de prueba.\nLa trabajadora fue notificada el 3/3/2025.\n")


def test_zip_con_adjuntos():
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as z:
        z.writestr("Chat de WhatsApp con Juan.txt", ANDROID)
        z.writestr("IMG-20250304-WA0001.jpg", b"\xff\xd8\xff\xe0foto")
    texto, adjuntos = abrir_zip(salida.getvalue())
    assert texto == ANDROID and list(adjuntos) == ["IMG-20250304-WA0001.jpg"]
    assert abrir_zip(b"no es un zip") is None
