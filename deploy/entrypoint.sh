#!/usr/bin/env bash
set -euo pipefail

mkdir -p -m 700 /data/uploads /data/backups
cd /app/backend
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 &
API_PID=$!
cd /app/frontend
HOSTNAME=127.0.0.1 PORT=3000 node /app/frontend/server.js &
WEB_PID=$!
nginx -g 'daemon off;' &
NGINX_PID=$!

shutdown() {
  trap '' TERM INT
  kill -TERM "$NGINX_PID" "$WEB_PID" "$API_PID" 2>/dev/null || true
  wait || true
  exit "$1"
}

trap 'shutdown 0' TERM INT
wait -n "$API_PID" "$WEB_PID" "$NGINX_PID" || true
echo "A Velvet service exited unexpectedly. Stopping the container." >&2
shutdown 1
