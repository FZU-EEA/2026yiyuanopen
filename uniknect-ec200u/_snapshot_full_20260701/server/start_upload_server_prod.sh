#!/bin/bash
set -euo pipefail
BASE="/root/uniknect_upload"
cd "$BASE"
export HOME="$BASE"
GUNI="$BASE/asr_venv/bin/gunicorn"
CERT="$BASE/certs/upload_server.crt"
KEY="$BASE/certs/upload_server.key"
ARGS=(
  "upload_server_prod_entry:app"
  "--worker-class" "gthread"
  "--workers" "1"
  "--threads" "16"
  "--timeout" "120"
  "--graceful-timeout" "20"
  "--keep-alive" "5"
  "--bind" "0.0.0.0:5000"
  "--access-logfile" "-"
  "--error-logfile" "-"
  "--capture-output"
  "--log-level" "info"
)
if [[ -f "$CERT" && -f "$KEY" ]]; then
  exec "$GUNI" "${ARGS[@]}" --certfile "$CERT" --keyfile "$KEY"
else
  exec "$GUNI" "${ARGS[@]}"
fi
