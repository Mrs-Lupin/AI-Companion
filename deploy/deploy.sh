#!/usr/bin/env bash
# Run from a workstation with Node 22, existing frontend dependencies, rsync and SSH.
# Ubuntu host needs Docker Compose v2, rsync, curl and Python 3.
set -euo pipefail
cd "$(dirname "$0")/.."
host=${DEPLOY_HOST:-root@118.31.225.196}
port=${VELVET_PORT:-8080}
[[ $port =~ ^[1-9][0-9]{0,4}$ && $port -le 65535 ]] || { echo "Invalid VELVET_PORT" >&2; exit 1; }

NEXT_PUBLIC_API_BASE_URL="" npm --prefix frontend run build -- --webpack
test -s frontend/.next/standalone/server.js

ssh "$host" 'set -eu
  cd /opt
  mkdir -p velvet/backend/app velvet/frontend/.next/standalone velvet/frontend/.next/static velvet/frontend/public velvet/deploy
  mkdir -p -m 700 velvet/data'

# Only mirror disposable application subdirectories. Never sync the project root.
for dir in backend/app frontend/.next/standalone frontend/.next/static frontend/public deploy; do
  rsync -az --delete --exclude='data/' --exclude='__pycache__/' --exclude='.env*' --exclude='.DS_Store' \
    "$dir/" "$host:/opt/velvet/$dir/"
done
rsync -az backend/requirements.txt "$host:/opt/velvet/backend/"

ssh "$host" "VELVET_PORT=$port bash -se" <<'REMOTE'
cd /opt/velvet
export VELVET_PORT COMPOSE_PARALLEL_LIMIT=1
if [[ -s data/tipsy_rp.db ]]; then
  deploy/backup-db.sh
fi
docker compose -f /opt/velvet/deploy/docker-compose.yml up -d --build --remove-orphans
# Reload the bind-mounted configuration after rsync replaces the file.
docker compose -f /opt/velvet/deploy/docker-compose.yml restart velvet-gateway
for attempt in {1..30}; do
  if curl -fsS --max-time 4 "http://127.0.0.1:$VELVET_PORT/api/health" &&
     curl -fsS --max-time 5 -o /dev/null "http://127.0.0.1:$VELVET_PORT/"; then
    echo "Velvet is ready on port $VELVET_PORT"
    exit 0
  fi
  sleep 2
done
docker compose -f /opt/velvet/deploy/docker-compose.yml ps
exit 1
REMOTE
