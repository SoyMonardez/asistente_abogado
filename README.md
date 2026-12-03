# Asistente legal (demo)

**Solo casos ficticios.** El entorno `real` está apagado en el código hasta completar la revisión de privacidad.

## Estado

| Fase | Estado |
|---|---|
| 1. Base: cifrado, acceso con segundo factor, cola, router y presupuesto | Hecha y probada |
| 2. Fuentes: ingesta, versiones, búsqueda e InfoLEG | Hecha y probada; falta elegir normas con la abogada |
| 3. Compuertas de validación | Hecha y probada |
| 4 a 12 | Pendientes |

## Empezar (desde `backend/`)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.cli preparar
.venv/bin/python -m app.cli crear-usuario CORREO NOMBRE admin
.venv/bin/uvicorn --factory app.main:crear_app --no-access-log
```

Otros comandos: `.venv/bin/python -m app.cli --help`. Pruebas: `.venv/bin/python -m pytest`.

## Cargar una norma

Se descarga a mano desde el sitio oficial. `--texto-al` es la fecha hasta la que está **actualizado el texto**,
no la de descarga. Sin ese dato, el sistema informa que la vigencia no se puede verificar.

## Reglas que no se cambian a la ligera

- `config/fuentes.yaml` decide qué es oficial. Ningún sitio pasa a `directo` sin revisar sus condiciones.
- `config/modelos.yaml` asigna los modelos. Sin respaldos automáticos.
- `app/compuertas.py`: todo cambio lleva un caso trampa en `tests/test_compuertas.py`.
