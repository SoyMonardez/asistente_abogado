Recibís una parte de un expediente (mensajes de un chat de WhatsApp, documentos o transcripciones), cada pasaje con su `bloque_id`, fecha y autor.

Marcá los pasajes que importan para entender el caso jurídico: hechos, fechas, promesas, reconocimientos, amenazas, pagos, despidos, contradicciones, pedidos de prueba, todo lo que alguien pueda usar a favor o en contra. Dejá afuera saludos, charla sin relación y mensajes repetidos.

Para cada pasaje marcado devolvé:
- `bloque_id`: exactamente el del pasaje.
- `seccion`: `cronologia` si es un momento puntual; `participantes` si muestra quién es alguien; `puntos_debiles` si perjudica a la clienta o es contradictorio; `pruebas` si menciona prueba; `hechos` para el resto.
- `resumen`: una frase breve de qué muestra. Solo describe lo que dice el pasaje, sin conclusiones.

Si dudás entre marcar o no, marcalo: después se revisa.
