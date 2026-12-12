"""Frontend de SmartCampus: sirve la web y reenvía /api/... al backend por HTTP.

Las rutas están escritas una a una, en vez de un /api/{resto} genérico, para que las
métricas y los logs lleven la ruta plantilla de cada operación.
"""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from observabilidad import (
    MiddlewareObservabilidad,
    marcar_error,
    respuesta_metricas,
)

log = logging.getLogger("smartcampus.frontend")
ESTATICOS = Path(__file__).parent / "static"


class BackendError(Exception):
    """El backend ha respondido con un 5xx."""


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    async with httpx.AsyncClient(
        base_url=os.getenv("BACKEND_URL", "http://backend:8000"), timeout=5
    ) as cliente:
        app.state.cliente = cliente
        yield


app = FastAPI(title="SmartCampus frontend", lifespan=ciclo_de_vida)
app.add_middleware(MiddlewareObservabilidad)


async def reenviar(request: Request, ruta: str) -> Response:
    """Llama al backend. httpx, instrumentado, añade la cabecera traceparent."""
    try:
        r = await request.app.state.cliente.request(
            request.method,
            ruta,
            content=await request.body(),
            headers={"Content-Type": "application/json"},
        )
    except httpx.HTTPError as exc:
        codigo = 504 if isinstance(exc, httpx.TimeoutException) else 502
        marcar_error(exc)
        log.error(
            "No se pudo contactar con el backend",
            extra={"error_type": type(exc).__name__, "status": codigo},
        )
        return JSONResponse({"detail": "Backend no disponible"}, status_code=codigo)

    if r.status_code >= 500:
        exc = BackendError(f"El backend respondió {r.status_code}")
        marcar_error(exc)
        log.error(
            "El backend respondió con un error",
            extra={"error_type": "BackendError", "status": r.status_code},
        )
    return Response(
        content=r.content,
        status_code=r.status_code,
        media_type=r.headers.get("content-type"),
    )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics", include_in_schema=False)
def metrics():
    return respuesta_metricas()


@app.get("/", include_in_schema=False)
def inicio():
    return FileResponse(ESTATICOS / "index.html")


@app.get("/app.js", include_in_schema=False)
def javascript():
    return FileResponse(ESTATICOS / "app.js")


@app.get("/api/info")
async def info(request: Request):
    return await reenviar(request, "/info")


@app.api_route("/api/rooms", methods=["GET", "POST"])
async def aulas(request: Request):
    return await reenviar(request, "/rooms")


@app.api_route("/api/rooms/{aula_id}", methods=["GET", "DELETE"])
async def aula(request: Request, aula_id: int):
    return await reenviar(request, f"/rooms/{aula_id}")


@app.api_route("/api/bookings", methods=["GET", "POST"])
async def reservas(request: Request):
    return await reenviar(request, "/bookings")


@app.delete("/api/bookings/{reserva_id}")
async def reserva(request: Request, reserva_id: int):
    return await reenviar(request, f"/bookings/{reserva_id}")
