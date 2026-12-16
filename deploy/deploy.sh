#!/usr/bin/env bash
# Run from a workstation with Node 22, existing frontend dependencies, rsync and SSH.
# Ubuntu host needs Docker Compose v2, rsync, curl, Python 3 and cron.
set -euo pipefail
cd "$(dirname "$0")/.."
host=${DEPLOY_HOST:-root@118.31.225.196}
port=${VELVET_PORT:-8080}
[[ $port =~ ^[1-9][0-9]{0,4}$ && $port -le 65535 ]] || { echo "Invalid VELVET_PORT" >&2; exit 1; }

for dir in /opt/homebrew/bin /Users/mrs_lupin/.nvm/versions/node/v22.21.1/bin; do
  if [[ -d $dir ]]; then PATH="$dir:$PATH"; fi
done
export PATH
[[ $(node -p 'process.versions.node.split(".")[0]') == 22 ]] || { echo "Node 22 required" >&2; exit 1; }
NEXT_PUBLIC_BASE_PATH="/velvet" NEXT_PUBLIC_API_BASE_URL="" npm --prefix frontend run build -- --webpack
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
set -euo pipefail
cd /opt/velvet
export VELVET_PORT COMPOSE_PARALLEL_LIMIT=1
chmod +x deploy/backup-db.sh
if [[ -s data/tipsy_rp.db ]]; then
  deploy/backup-db.sh
fi
# The Compose build context contains the persistent volume on this host.
printf '%s\n' 'data/' '**/.env*' '**/__pycache__/' > deploy/Dockerfile.dockerignore
start_velvet() {
  DOCKER_REGISTRY="$1" docker compose -f /opt/velvet/deploy/docker-compose.yml up -d --build --remove-orphans
}
start_from_cached_base() {
  docker image inspect velvet:base >/dev/null 2>&1 || docker tag velvet:latest velvet:base
  DOCKER_BUILDKIT=0 docker build -t velvet:latest -f - /opt/velvet <<'DOCKERFILE'
FROM velvet:base
WORKDIR /app/backend
RUN rm -rf ./app
COPY backend/app/ ./app/
WORKDIR /app/frontend
RUN rm -rf ./.next ./public ./server.js ./package.json ./node_modules
COPY frontend/.next/standalone/ ./
COPY frontend/.next/static/ ./.next/static/
COPY frontend/public/ ./public/
COPY deploy/nginx.conf /etc/nginx/conf.d/velvet.conf
COPY deploy/entrypoint.sh /usr/local/bin/velvet-entrypoint.sh
RUN chmod +x /usr/local/bin/velvet-entrypoint.sh && nginx -t && test -s server.js
WORKDIR /app
DOCKERFILE
  docker compose -f /opt/velvet/deploy/docker-compose.yml up -d --no-build --force-recreate --remove-orphans
}
if ! start_velvet docker.1ms.run/library/; then
  echo "Primary mirror failed, retrying with DaoCloud" >&2
  if ! start_velvet docker.m.daocloud.io/library/; then
    echo "Registry mirrors unreachable, building overlay from local cached velvet:base" >&2
    start_from_cached_base
  fi
fi
echo '15 4 * * * root /opt/velvet/deploy/backup-db.sh >/var/log/velvet-backup.log 2>&1' |
  install -m 0644 /dev/stdin /etc/cron.d/velvet-backup
for attempt in {1..30}; do
  if curl -fsS --max-time 4 "http://127.0.0.1:$VELVET_PORT/velvet/api/health" &&
     curl -fsS --max-time 5 -o /dev/null "http://127.0.0.1:$VELVET_PORT/velvet"; then
    echo "Velvet is ready at /velvet on port $VELVET_PORT"
    exit 0
  fi
  sleep 2
done
docker compose -f /opt/velvet/deploy/docker-compose.yml ps velvet
exit 1
REMOTE
