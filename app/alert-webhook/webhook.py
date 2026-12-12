"""Receptor local de Alertmanager: escribe en stdout y guarda cada aviso recibido.

POST /alerts  lo llama Alertmanager.
GET  /alerts  devuelve los últimos avisos (para comprobarlo sin mirar los logs).
"""

import json
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RECIBIDOS = deque(maxlen=100)


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def registrar(level: str, msg: str, **extra) -> None:
    linea = {"ts": ahora(), "level": level, "service": "alert-webhook", "msg": msg}
    print(
        json.dumps(
            {**linea, "trace_id": "", "span_id": "", **extra}, ensure_ascii=False
        ),
        flush=True,
    )


class Receptor(BaseHTTPRequestHandler):
    def responder(self, codigo: int, cuerpo) -> None:
        datos = json.dumps(cuerpo, ensure_ascii=False, indent=2).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        if self.path == "/health":
            self.responder(200, {"status": "ok"})
        elif self.path == "/alerts":
            self.responder(200, list(RECIBIDOS))
        else:
            self.responder(404, {"detail": "No existe"})

    def do_POST(self):
        if self.path != "/alerts":
            self.responder(404, {"detail": "No existe"})
            return
        try:
            aviso = json.loads(
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
            )
            alertas = aviso["alerts"]
        except (ValueError, KeyError, TypeError):
            registrar("warning", "Aviso con formato no válido")
            self.responder(400, {"detail": "Formato no válido"})
            return
        for alerta in alertas:
            etiquetas = alerta.get("labels", {})
            datos = {
                "alertname": etiquetas.get("alertname", ""),
                "alert_status": alerta.get("status", ""),
                "severity": etiquetas.get("severity", ""),
                "alert_service": etiquetas.get("service", ""),
                "starts_at": alerta.get("startsAt", ""),
                "ends_at": alerta.get("endsAt", ""),
                "summary": alerta.get("annotations", {}).get("summary", ""),
            }
            RECIBIDOS.append({"recibido": ahora(), **datos})
            registrar("warning", "Alerta recibida de Alertmanager", **datos)
        self.responder(200, {"recibidas": len(alertas)})

    def log_message(self, *args):
        """Apaga el log de acceso en texto plano."""


if __name__ == "__main__":
    registrar("info", "Receptor de alertas en marcha")
    ThreadingHTTPServer(("0.0.0.0", 9000), Receptor).serve_forever()
