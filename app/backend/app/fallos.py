"""Fallos a demanda para simular incidentes.

Se activan con ERROR_RATE y LATENCY_MS al arrancar, o en caliente con
/admin/faults y la cabecera X-Fault-Token. Solo afectan a /rooms y /bookings.
"""

import hmac
import logging
import os
import random
import time

from fastapi import Header, HTTPException
from opentelemetry import trace
from pydantic import BaseModel, Field

from observabilidad import marcar_error

log = logging.getLogger("smartcampus.fallos")
tracer = trace.get_tracer("smartcampus.backend")


class SimulatedFailureError(Exception):
    """Error provocado a propósito por ERROR_RATE."""


class Faults(BaseModel):
    error_rate: float = Field(default=0, ge=0, le=1)
    latency_ms: int = Field(default=0, ge=0, le=4000)


actual = Faults(
    error_rate=float(os.getenv("ERROR_RATE") or 0),
    latency_ms=int(os.getenv("LATENCY_MS") or 0),
)


def comprobar_token(x_fault_token: str = Header(default="")) -> None:
    esperado = os.getenv("FAULT_TOKEN", "")
    # Sin token configurado, el endpoint queda desactivado.
    if not esperado or not hmac.compare_digest(
        x_fault_token.encode(), esperado.encode()
    ):
        raise HTTPException(status_code=403, detail="Token no válido")


def cambiar(nuevo: Faults) -> Faults:
    global actual
    actual = nuevo
    log.warning("Configuración de fallos cambiada", extra=nuevo.model_dump())
    return actual


def aplicar_fallos() -> None:
    """Dependencia de las rutas de negocio. Sin fallos activos no hace nada."""
    config = actual
    if not config.error_rate and not config.latency_ms:
        return
    with tracer.start_as_current_span(
        "fallo_simulado", record_exception=False, set_status_on_exception=False
    ) as span:
        span.set_attribute("fault.latency_ms", config.latency_ms)
        span.set_attribute("fault.error_rate", config.error_rate)
        time.sleep(config.latency_ms / 1000)
        if random.random() < config.error_rate:
            exc = SimulatedFailureError("Fallo simulado por ERROR_RATE")
            marcar_error(exc, span)
            log.error(
                "Fallo simulado en el backend: ERROR_RATE y LATENCY_MS activos",
                extra={"error_type": type(exc).__name__, **config.model_dump()},
            )
            raise exc
