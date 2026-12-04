# Revisión de privacidad antes de usar datos reales (fase 12)

El entorno `real` está apagado en el código (`app/config.py`). Se enciende solo cuando esta lista esté
completa y la abogada la haya aprobado. Esto es una lista de control técnica: no reemplaza el análisis jurídico
de la Ley 25.326 de Protección de Datos Personales ni del secreto profesional, que hace la abogada.

## Qué sale del servidor y a quién

| Dato | Proveedor | Cuándo | Cómo se limita |
|---|---|---|---|
| Consulta, pasajes de normas y fallos leídos, pasajes del expediente leídos | Anthropic (Claude) | Al investigar en modo real | Solo lo que el investigador pide leer. En caché solo van el prompt y las herramientas, nunca la consulta ni el expediente. |
| Todo el texto del expediente (chats completos incluidos) | Anthropic (Claude) | Al "Analizar el caso" en modo real | Necesario para el análisis completo. Sin caché. |
| Fotos, capturas y PDF escaneados | Anthropic (Claude) | Al leerlos con IA en modo real | Las fotos sueltas se leen al subirlas; las de un chat, solo si se pide. |
| Preguntas dichas en voz | Nadie | — | Se transcriben con Whisper en el servidor y el audio se borra enseguida. |
| Texto de la respuesta aprobada (puede incluir hechos del expediente) | ElevenLabs | Al tocar "Escuchar" en modo real | Solo respuestas ya aprobadas. Se guarda el audio para no volver a enviarlo. |
| Grabaciones de entrevistas y audiencias | Nadie | — | Se transcriben con Whisper en el propio servidor. |
| Documentos del expediente completos | Nadie | — | Se guardan cifrados. Solo salen los pasajes que el investigador lee. |

## A completar antes de encender `real`

- [ ] Condiciones de uso y de retención de datos de Anthropic y ElevenLabs revisadas para datos de clientes.
      Confirmar si se puede contratar retención cero y si los datos se usan para entrenar.
- [ ] Transferencia internacional de datos (los dos proveedores procesan fuera de Argentina): base legal y
      cláusulas contractuales.
- [ ] Consentimiento informado de los clientes para el uso de estas herramientas, con texto aprobado por la abogada.
- [ ] Registro de la base de datos ante la autoridad de control, si corresponde.
- [ ] Plazo de conservación de expedientes, grabaciones, audios e investigaciones, y procedimiento de borrado
      (desde la pantalla se puede eliminar un chat o un proyecto entero, con todo lo suyo; un documento suelto
      no se edita ni se borra por separado, para que las citas no cambien).
- [ ] Quién tiene acceso al servidor y a la clave de cifrado. La clave se guarda separada de las copias.
- [ ] Prueba de restauración de una copia de seguridad hecha con éxito.
- [ ] Servidor con HTTPS, actualizaciones automáticas de seguridad y puertos cerrados salvo 80 y 443.
- [ ] Revisión de los registros: la API, Caddy y el trabajador no guardan direcciones, IP ni textos de consultas.

## Ya resuelto en el sistema

- Bases cifradas (SQLCipher), separadas en pública (normas) y privada (expedientes).
- Acceso con usuario y contraseña (Argon2, 12 caracteres o más); sesiones guardadas solo como huella; bloqueo de 15 minutos tras 5 intentos fallidos. Sin segundo factor por decisión del usuario (2026-12-03): antes de cargar datos reales de clientes conviene volver a evaluarlo.
- Todo filtrado por estudio: un estudio no ve ni cita lo de otro.
- Auditoría de acciones sin textos del caso.
- Los archivos subidos se leen en memoria: no pasan sin cifrar por la carpeta temporal.
