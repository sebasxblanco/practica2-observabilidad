# El contexto de construcción es app/, para compartir app/comun con el otro servicio.
FROM python:3.14.10-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

# Primero las dependencias: si solo cambia el código, Docker reutiliza esta capa.
COPY requirements-comun.txt ./
COPY frontend/requirements.txt ./frontend/
RUN pip install --no-cache-dir -r frontend/requirements.txt

COPY comun/ ./
COPY frontend/main.py ./app/main.py
COPY frontend/static ./app/static

RUN useradd --create-home appuser
USER appuser

EXPOSE 8000

# Instrumentación automática: detecta las librerías y lee la configuración de OTEL_*.
CMD ["opentelemetry-instrument", "python", "servidor.py"]
