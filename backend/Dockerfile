FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/backend
COPY backend/requirements.txt backend/requirements-whisper.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Whisper pesa varios cientos de MB: lo usan la API de voz y el transcriptor de expedientes.
ARG CON_WHISPER=0
RUN if [ "$CON_WHISPER" = "1" ]; then pip install --no-cache-dir -r requirements-whisper.txt; fi
COPY backend/ ./
COPY config/ /app/config/
RUN useradd --uid 10001 asistente && mkdir -p /app/datos /app/modelos && chown asistente /app/datos /app/modelos
USER asistente
ENV HF_HOME=/app/modelos
EXPOSE 8000
# Sin registro de accesos: las direcciones pedidas no quedan guardadas.
CMD ["uvicorn", "--factory", "app.main:crear_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
