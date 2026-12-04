# Asistente legal (demo)

**Solo casos ficticios.** El entorno `real` está apagado en el código hasta completar la
[revisión de privacidad](docs/privacidad.md).

## Estado

| Fase | Estado |
|---|---|
| 1. Base: cifrado, acceso con usuario y contraseña, cola, router y presupuesto | Hecha y probada |
| 2. Fuentes: ingesta, versiones, búsqueda e InfoLEG | Hecha y probada; falta elegir normas con la abogada |
| 3. Compuertas de validación | Hecha y probada |
| 4. Investigación: investigador con herramientas, verificador, presentador y trabajador | Hecha y probada (simulada) |
| 5. IA real (Claude) | Lista y probada con un proveedor falso; **falta `ANTHROPIC_API_KEY`** |
| 6. Expedientes ficticios: documentos, notas, agenda y hechos citables | Hecha y probada |
| 7. Pantalla web | Hecha y probada en el navegador |
| 8. Voz: lectura de respuestas (ElevenLabs) y transcripción local (Whisper) | Hecha y probada con claves reales (voz Matías) |
| 9. Evaluación de precisión con la abogada | Herramienta lista; faltan los casos y la calificación |
| 10. Copias de seguridad cifradas | Hecha y probada |
| 11. Publicación con HTTPS | Lista; falta el servidor y el dominio |
| 12. Revisión de privacidad y paso a datos reales | Pendiente: [lista de control](docs/privacidad.md) |

El plan original de las fases 4 a 12 no quedó escrito: estas fases se definieron a partir de lo que el código
ya anticipaba. Pendiente sin fase asignada: cálculo de plazos (necesita el
calendario de feriados y ferias judiciales), búsqueda web en sitios oficiales y lectura de escaneos (OCR).

## Empezar en una computadora (desde `backend/`)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.cli preparar
.venv/bin/python -m app.cli crear-usuario USUARIO "NOMBRE" admin   # pide la contraseña dos veces
.venv/bin/uvicorn --factory app.main:crear_app --no-access-log
.venv/bin/python -m app.trabajador --tipos investigacion,transcripcion   # en otra terminal
```

La pantalla (desde `web/`, en otra terminal): `npm install` y `npm run dev`, y se abre en http://localhost:5173.
Para desarrollo sin https, `ASISTENTE_COOKIE_SEGURA=false` en `.env`. Si los puertos 5173 u 8000 están
ocupados: `WEB_PUERTO=5180 API_URL=http://127.0.0.1:8010 npm run dev`, la API con `--port 8010` y
`ASISTENTE_ORIGENES=["http://localhost:5180"]`.

Otros comandos: `.venv/bin/python -m app.cli --help`. Pruebas: `.venv/bin/python -m pytest`.

## Cuando lleguen las claves

Todo arranca en modo simulado: no gasta y no interpreta derecho. Para pasar a real, en `.env`:

| Para | Variables |
|---|---|
| Investigar con Claude | `ASISTENTE_MODO_IA=real` y `ANTHROPIC_API_KEY` |
| Escuchar respuestas | `ASISTENTE_MODO_VOZ=real`, `ELEVENLABS_API_KEY` y `ASISTENTE_VOZ_ID` (una voz en español) |
| Transcribir grabaciones | `ASISTENTE_MODO_TRANSCRIPCION=real` (Whisper local, sin clave; usa la imagen del transcriptor) |

Después reiniciar la API y el trabajador. Sin la clave, la API responde 503 y el trabajador no arranca: nada
falla a medias. Antes de la demo: revisar precios en `config/modelos.yaml` (Claude y la estimación de voz) y
correr la evaluación.

## Investigación

`POST /api/investigaciones` con `texto`, `clave` (la genera la pantalla; reenviarla no duplica) y opcionalmente
`modo`, `jurisdiccion` y `expediente_id`. El avance y el resultado se leen en `GET /api/trabajos/{id}`.

El investigador busca y lee en la base con herramientas y no puede concluir sin buscar excepciones, derogaciones,
transitorias, competencia y posición contraria. Con un expediente vinculado también busca en sus documentos: los
hechos se citan del expediente y el expediente nunca sustenta derecho. Cada afirmación pasa por las compuertas y
por un verificador que no ve la consulta. La respuesta muestra solo lo aprobado; lo descartado queda en el detalle
con su motivo. Sin modelos de respaldo automáticos: ante una falla se informa.

- **Biblioteca:** 20 leyes nacionales con su texto oficial de argentina.gob.ar (Constitución, Código Civil y
  Comercial, LCT y leyes laborales, defensa del consumidor, datos personales, entre otras; lista en
  `config/biblioteca.yaml`) y los códigos procesales Civil (988-O) y Penal (754-O) de San Juan. Se carga con
  `python -m app.cli cargar-biblioteca` (10 s entre pedidos, como pide el sitio).
- **Normas que faltan:** con `buscar_norma` el investigador ubica una ley o decreto en el catálogo de InfoLEG y con
  `traer_norma` trae su texto oficial (hasta 3 por consulta). Queda en la biblioteca para la próxima.
- **Corrección:** si una afirmación no pasa las compuertas, el investigador recibe una vez qué falló (el número que
  no está en lo citado, la salvedad omitida) y la corrige. Esa vuelta usa la función `corregir` (mismo modelo, menos
  esfuerzo). Si no entra en el tope de la investigación, se sigue con lo que había.
- **Costo:** Opus con esfuerzo alto, hasta 10 vueltas y 14 lecturas. Una consulta laboral típica costó USD 0,96;
  con la corrección, alrededor de USD 1,15. Tope por investigación: USD 1,50 (`config/modelos.yaml`).
- **Sin tope diario:** desde el 4/12/2026 la herramienta no se frena a mitad del día. El total de cada bolsa es
  una referencia que avisa al 50, 80 y 100 %; el único freno es el de cada consulta. El techo real de gasto se fija
  en la consola de Claude. Para volver a poner un tope diario: `tope_diario_usd` en `config/modelos.yaml`.
- **Modo automático** (el de siempre en la pantalla): la charla decide si contesta, investiga o investiga a fondo
  (`investigar_a_fondo`, solo para consultas que cruzan varias normas, comparan regímenes o piden una estrategia
  completa). Normal y Profunda fijan la profundidad cuando hay que investigar.
- En el chat se ve el paso en curso ("Leyendo Ley de contrato de trabajo, art. 178…") y "Ver pasos" abre el detalle.

## Archivos del caso, análisis y conversación

El cuadro del chat es el mismo en el inicio y en cada conversación: con **+** se suben archivos al caso o se pide
analizarlo; al lado se elige el **caso** (selector flotante con los recientes, buscador y "Caso nuevo" con el nombre
del cliente) y el **modo** (Automático, Normal o Profunda). Si se suben archivos o se pide un análisis sin caso,
primero pregunta a qué caso van. Cambiar el caso de un chat ya empezado lo mueve a ese caso.

Los archivos aceptan varios a la vez (hasta 100 MB): chats de WhatsApp exportados
(`.txt` o `.zip` con archivos, Android o iPhone), PDF, Word, texto, fotos, capturas y audios.

- **Chats de WhatsApp:** cada mensaje queda como pasaje citable con su fecha y autor. "Ver chat" los muestra por
  día, con filtro por persona y búsqueda. Los audios del zip se transcriben en el servidor; las fotos del zip se
  leen con IA a pedido ("Leer con IA"), porque pueden ser cientos y cada lectura cuesta.
- **Fotos sueltas y PDF escaneados:** se leen con IA al subirlos. La lectura queda como otro documento, marcado
  como automático; si es una captura de chat, queda mensaje por mensaje.
- **Analizar el caso:** se abre como un chat del caso. Recorre todos los archivos y arma cronología, quién es quién, puntos débiles, prueba y vías
  posibles, más preguntas para completar el caso. Si el expediente es largo, primero un modelo barato marca por
  partes los pasajes relevantes. Las vías (cómo reclamar o apelar) exigen citar normas cargadas.
- **Chats del caso:** una conversación sobre el caso que recuerda lo ya preguntado. Los saludos y las pruebas
  de micrófono habituales se responden localmente. El modelo conversa o pide aclaraciones, y deriva
  las consultas jurídicas y las preguntas sobre documentos al circuito de investigación y verificación.

### Conversación por voz

En un chat, el botón azul de ondas inicia la escucha con permiso del navegador (HTTPS o localhost); desde el
inicio, abre un chat nuevo ya escuchando. El micrófono dicta en vivo: el texto aparece palabra por palabra en el
cuadro, con puntuación, y al terminar se reemplaza por la versión afinada para revisarla antes de enviar. En conversación, una pausa envía la frase
automáticamente: 0,65 segundos si la frase quedó completa y 1,4 si quedó colgada ("…y", "…porque"). La detección se basa en volumen, por lo que conviene usar auriculares
en lugares ruidosos. A los tres minutos sin pausa se descarta la grabación. Silenciar descarta la frase
en curso. La X, Escape, cambiar de chat u ocultar la pestaña cierran la sesión. Una consulta ya enviada
puede terminar en el historial.

El dictado y la conversación usan Whisper local en memoria en la API, sin guardar audio ni esperar la
cola de investigación. En modo real instalá también `backend/requirements-whisper.txt` en la API.
El modelo de conversación (`ASISTENTE_MODELO_CONVERSACION=base`) se carga al abrir el micrófono.
Las grabaciones de expedientes siguen usando el transcriptor separado y su propio modelo.

Con `ASISTENTE_MODELO_CONVERSACION=parakeet` la transcripción aparece mientras se habla: cada 0,7 segundos, más o menos, se
vuelve a reconocer lo grabado con más contexto, así que las palabras provisorias (en gris) se corrigen solas.
Al terminar la frase, Haiku la afina (`afinar`): saca muletillas, deja solo la versión corregida cuando uno se
corrige y arregla términos mal oídos. Si cambia una cifra o pierde una negación, se usa el texto literal.
En la charla por voz el asistente contesta en una a tres oraciones habladas y, si una consulta tarda, avisa con frases variadas
("Dejame ver.", "Dale, lo reviso.", "Ya casi lo tengo.").

La respuesta se escucha en streaming: `GET /api/investigaciones/{id}/voz` va pasando el audio de ElevenLabs a
medida que se genera y el navegador lo reproduce con el primer trozo. En la conversación usa `eleven_flash_v2_5`
(`modelo_tts_vivo`): el primer audio llegó en 0,36 s, contra 0,83 s de `eleven_multilingual_v2` y más de 1 s
esperando el audio entero. "Escuchar" usa el modelo de mejor calidad, también en streaming. Lo ya leído queda
guardado y no se vuelve a pagar.

Durante una consulta se puede seguir hablando. Las aclaraciones se transcriben en orden y se envían
juntas como siguiente turno cuando termina el anterior. La respuesta previa queda escrita. Hablar
interrumpe la lectura. Los avisos breves de escucha y progreso usan la voz configurada, se descuentan
del presupuesto al sintetizarlos y se reutilizan en memoria hasta reiniciar la API. Los avisos no se
agregan al historial. Conviene usar auriculares para evitar que el micrófono capte el altavoz.
La transcripción simulada solo genera un borrador. Para probar el detector desde web con Node 22.20 o superior, ejecutar
`node --experimental-strip-types --test tests/detector.mjs`.

### Casos y chats

En la barra lateral, cada caso (uno por cliente) tiene sus chats adentro; los chats sin caso van aparte.
La IA nombra un chat después de la primera pregunta y un caso creado sin nombre cuando se le suben archivos.
Con clic derecho sobre un caso o un chat: renombrar, nombrar con IA, nuevo chat y eliminar (pide confirmación
y borra de verdad: archivos, chats, notas, agenda e investigaciones del caso; el registro de gasto queda).

- **Agenda:** vencido, hoy, próximos 7 días y más adelante; el círculo marca lo cumplido y lo saca de la lista.
- **Fuentes:** lista lo que tiene la biblioteca (`GET /api/fuentes`), con cuántos pasajes y si es oficial; abajo, la
  carga a mano para fallos, doctrina o normas que no están en InfoLEG.
- **Consumo:** gasto de hoy, total y promedio por investigación, con los precios con los que se calcula
  (`GET /api/admin/precios`, los de `config/modelos.yaml`).

El chat se usa como cualquier chat de IA: un saludo o una duda sobre el uso se contesta enseguida (Haiku,
fracciones de centavo) y lo jurídico se investiga con todos los controles. Si la respuesta directa trae normas,
fechas, cifras o fallos, el código la descarta y se investiga. Escribir en la pantalla de inicio abre un chat nuevo.

## Evaluación de precisión

```bash
.venv/bin/python -m app.cli evaluar ../config/evaluacion/casos-ejemplo.yaml --usuario ADMIN --modo investigar
```

Escribe un informe en `datos/<entorno>/evaluaciones/` para que la abogada califique cada caso. Gasta de la bolsa
interna. Para probar el modelo intermedio (apagado): `--modo investigar_intermedio --probar-apagada`; se
habilita en `config/modelos.yaml` solo si sus calificaciones igualan a las del modo normal.

## Copias de seguridad

```bash
.venv/bin/python -m app.cli copia                 # en Docker: docker compose exec api python -m app.cli copia
.venv/bin/python -m app.cli verificar-copia CARPETA
.venv/bin/python -m app.cli restaurar CARPETA --confirmar   # con la API y el trabajador detenidos
```

Las copias quedan cifradas con la clave del `.env`: guardala en otro lugar. Se conservan las últimas 14.
Programarlas una vez por día (cron o el Programador de tareas).

## Docker

Demo local: `docker compose up -d --build` (API en 127.0.0.1:8000, o `API_PUERTO`). Con HTTPS en un servidor:
completar `DOMINIO`, `ASISTENTE_ORIGENES` y `ASISTENTE_COOKIE_SEGURA=true` en `.env`, y luego
`docker compose -f docker-compose.yml -f docker-compose.produccion.yml up -d --build`. Caddy obtiene el
certificado solo, sirve la pantalla y pasa `/api` a la API, que deja de estar expuesta.

## Cargar una norma

Se descarga a mano desde el sitio oficial (desde la pantalla, en Fuentes, o con `app.cli agregar-fuente`).
Las leyes nacionales también las puede traer el investigador desde argentina.gob.ar (ver Investigación).
`texto_al` es la fecha hasta la que está **actualizado el texto**, no la de descarga. Sin ese dato, el sistema
informa que la vigencia no se puede verificar.

## Reglas que no se cambian a la ligera

- `config/fuentes.yaml` decide qué es oficial. Ningún sitio pasa a `directo` sin revisar sus condiciones.
- `config/modelos.yaml` asigna los modelos. Sin respaldos automáticos.
- `app/compuertas.py`: todo cambio lleva un caso trampa en `tests/test_compuertas.py`.
- `app/investigacion.py` y `prompts/`: todo cambio lleva un caso trampa en `tests/test_investigacion.py`.
  Las incertidumbres las arma el código, nunca el modelo.
- Nada de recursos externos en la pantalla (fuentes, scripts, imágenes): la política de seguridad de Caddy lo impide.
- La pantalla usa Tailwind y componentes de [unlumen](https://ui.unlumen.com/components) copiados en
  `web/src/components/unlumen-ui/` (barra lateral `sidebar-001`, `sidebar-toggle-icon` y `motion-navigation-menu`).
  Las citas (`web/src/components/mencion-fuente.tsx`) toman el diseño de `notion-mention-link`, pero la vista
  previa sale de la propia API: el original consulta sitios externos y eso no se permite acá.
