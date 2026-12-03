FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY config/ /app/config/
RUN useradd --uid 10001 asistente && mkdir /app/datos && chown asistente /app/datos
USER asistente
EXPOSE 8000
# Sin registro de accesos: las direcciones pedidas no quedan guardadas.
CMD ["uvicorn", "--factory", "app.main:crear_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
