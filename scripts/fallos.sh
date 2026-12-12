#!/usr/bin/env bash
# Activa o desactiva los fallos simulados del backend.
#   scripts/fallos.sh activar [error_rate] [latency_ms]   (por defecto 0.4 y 1200)
#   scripts/fallos.sh desactivar
#   scripts/fallos.sh estado
set -euo pipefail
cd "$(dirname "$0")/.."
# Token del .env si existe; si no, el valor por defecto de docker-compose.yml.
TOKEN=ejemplo-local-fallos
if [ -f .env ] && grep -qE '^FAULT_TOKEN=' .env; then
  TOKEN=$(grep -E '^FAULT_TOKEN=' .env | cut -d= -f2-)
fi
URL=http://localhost:8082/admin/faults

# El token va por stdin (-H @-) para que no aparezca en la lista de procesos.
llamar() { printf 'X-Fault-Token: %s\n' "$TOKEN" | curl -sS --fail-with-body -H @- "$@" "$URL"; echo; }
poner() {
  llamar -X PUT -H 'Content-Type: application/json' \
    -d "{\"error_rate\": $1, \"latency_ms\": $2}"
}

echo "$(date '+%F %T %z') · ${1:-}"
case "${1:-}" in
  activar) poner "${2:-0.4}" "${3:-1200}" ;;
  desactivar) poner 0 0 ;;
  estado) llamar ;;
  *) echo "Uso: $0 activar [error_rate] [latency_ms] | desactivar | estado" >&2; exit 1 ;;
esac
