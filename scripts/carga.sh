#!/usr/bin/env bash
# Genera tráfico contra el frontend durante N segundos (por defecto, 300).
# Mezcla lecturas, reservas creadas y borradas, y algún 404 y 409 normales.
set -uo pipefail
FIN=$((SECONDS + ${1:-300}))
WEB=http://localhost:8080
n=0

pedir() { curl -s -o /dev/null --max-time 10 "$@"; }

while ((SECONDS < FIN)); do
  n=$((n + 1))
  pedir "$WEB/api/rooms" &
  pedir "$WEB/api/rooms/$((RANDOM % 3 + 1))" &
  pedir "$WEB/api/bookings" &
  if ((n % 5 == 0)); then
    # Cada reserva usa una fecha distinta y se borra después.
    fecha=$(date -d "2030-01-01 +$((RANDOM % 3000)) days" +%F)
    id=$(curl -s --max-time 10 -H 'Content-Type: application/json' \
      -d "{\"aula_id\": 1, \"usuario\": \"usuario-demo\", \"fecha\": \"$fecha\", \"hora_inicio\": \"10:00\", \"hora_fin\": \"11:00\"}" \
      "$WEB/api/bookings" | sed -n 's/.*"id": *\([0-9]*\).*/\1/p')
    [[ -n "$id" ]] && pedir -X DELETE "$WEB/api/bookings/$id" &
  fi
  if ((n % 20 == 0)); then
    pedir "$WEB/api/rooms/999" &
    pedir -H 'Content-Type: application/json' \
      -d '{"aula_id": 1, "usuario": "usuario-demo", "fecha": "2026-11-02", "hora_inicio": "10:30", "hora_fin": "11:30"}' \
      "$WEB/api/bookings" &
  fi
  sleep 0.5
done
wait
echo "Carga terminada: $n vueltas"
