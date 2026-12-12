"""Métricas, logs y trazas comunes al frontend y al backend.

- Logs: una línea JSON por stdout, con el trace_id y el span_id del span activo.
- Métricas: http_requests_total y http_request_duration_seconds, siempre con la
  ruta plantilla (/rooms/{aula_id}), nunca con la URL real.
- Errores: el span se marca con estado ERROR y se registra la excepción.

Nunca se escribe en los logs el cuerpo de la petición, la URL completa ni el mensaje
de una excepción no controlada: podrían llevar el usuario de una reserva.
"""

import json
import logging
import os
import sys
import time
import traceback
from datetime import datetime, timezone

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from starlette.responses import JSONResponse, Response

SERVICIO = os.getenv("OTEL_SERVICE_NAME", "smartcampus")

# Rutas internas: no cuentan como tráfico de usuarios ni para el objetivo de servicio.
RUTAS_INTERNAS = {"/health", "/metrics"}

# Campos que un log puede llevar además de los obligatorios. Es una lista cerrada:
# lo que no esté aquí no se escribe, aunque alguien lo pase en "extra".
CAMPOS_EXTRA = (
    "method",
    "route",
    "status",
    "duration_ms",
    "error_type",
    "booking_id",
    "room_id",
    "reason",
    "error_rate",
    "latency_ms",
)

PETICIONES = Counter(
    "http_requests_total",
    "Peticiones HTTP atendidas",
    ["method", "route", "status"],
)
# El límite de 0,5 s es el umbral del objetivo de servicio y de HighLatency.
DURACION = Histogram(
    "http_request_duration_seconds",
    "Duración de las peticiones HTTP en segundos",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 1, 1.5, 2.5, 5, 10),
)
EN_CURSO = Gauge(
    "smartcampus_http_requests_in_progress",
    "Peticiones HTTP que se están atendiendo ahora mismo",
)


class FormatoJSON(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        contexto = trace.get_current_span().get_span_context()
        linea = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname.lower(),
            "service": SERVICIO,
            "msg": record.getMessage(),
            "trace_id": format(contexto.trace_id, "032x") if contexto.is_valid else "",
            "span_id": format(contexto.span_id, "016x") if contexto.is_valid else "",
        }
        for campo in CAMPOS_EXTRA:
            if hasattr(record, campo):
                linea[campo] = getattr(record, campo)
        if record.exc_info and record.exc_info[0]:
            # Tipo y líneas de código, sin el mensaje de la excepción.
            linea["error_type"] = record.exc_info[0].__name__
            linea["stack"] = "".join(traceback.format_tb(record.exc_info[2])[-5:])
        return json.dumps(linea, ensure_ascii=False)


def configurar_logs() -> None:
    manejador = logging.StreamHandler(sys.stdout)
    manejador.setFormatter(FormatoJSON())
    logging.basicConfig(level=logging.INFO, handlers=[manejador], force=True)
    # httpx escribe la URL completa de cada llamada en nivel INFO.
    for ruidoso in ("httpx", "httpx2", "httpcore"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)


log = logging.getLogger("smartcampus")


def marcar_error(exc: BaseException, span: trace.Span | None = None) -> None:
    """Registra la excepción en el span y lo deja en estado ERROR."""
    span = span or trace.get_current_span()
    span.record_exception(exc)
    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))


def respuesta_metricas() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


class MiddlewareObservabilidad:
    """Middleware ASGI: mide cada petición y escribe su línea de log.

    Es ASGI puro, y no BaseHTTPMiddleware, para conservar el contexto de la traza.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in RUTAS_INTERNAS:
            await self.app(scope, receive, send)
            return

        estado = {"codigo": 500, "enviado": False}

        async def enviar(mensaje):
            if mensaje["type"] == "http.response.start":
                estado["codigo"] = mensaje["status"]
                estado["enviado"] = True
            await send(mensaje)

        inicio = time.perf_counter()
        EN_CURSO.inc()
        try:
            await self.app(scope, receive, enviar)
        except Exception as exc:
            marcar_error(exc)
            log.error("Error no controlado", exc_info=True)
            if estado["enviado"]:
                raise
            respuesta = JSONResponse({"detail": "Error interno"}, status_code=500)
            await respuesta(scope, receive, enviar)
        finally:
            EN_CURSO.dec()
            self._registrar(scope, estado["codigo"], time.perf_counter() - inicio)

    @staticmethod
    def _registrar(scope, codigo: int, duracion: float) -> None:
        # Lo que no encaja con ninguna ruta va a un único valor: si no, cualquiera
        # podría crear series nuevas pidiendo URLs inventadas.
        ruta = getattr(scope.get("route"), "path", None) or "sin_ruta"
        metodo = scope["method"]
        if metodo not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
            metodo = "OTRO"
        PETICIONES.labels(metodo, ruta, str(codigo)).inc()
        DURACION.labels(metodo, ruta).observe(duracion)
        if codigo >= 500:
            nivel = logging.ERROR
        elif codigo >= 400:
            nivel = logging.WARNING
        else:
            nivel = logging.INFO
        log.log(
            nivel,
            "Petición atendida",
            extra={
                "method": metodo,
                "route": ruta,
                "status": codigo,
                "duration_ms": round(duracion * 1000, 1),
            },
        )
