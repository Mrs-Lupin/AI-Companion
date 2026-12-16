ARG DOCKER_REGISTRY=docker.1ms.run/library/
FROM ${DOCKER_REGISTRY}node:22-bookworm-slim AS node_runtime

FROM ${DOCKER_REGISTRY}python:3.12-slim-bookworm
ENV TIPSY_DB_PATH=/data/tipsy_rp.db \
    TIPSY_NETWORK_MODE=public \
    NODE_ENV=production \
    PORT=3000 \
    HOSTNAME=127.0.0.1 \
    NEXT_TELEMETRY_DISABLED=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY --from=node_runtime /usr/local/bin/node /usr/local/bin/node

RUN if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
        sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources; \
    elif [ -f /etc/apt/sources.list ]; then \
        sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list; \
    fi && \
    apt-get update && \
    apt-get install -y --no-install-recommends nginx-light ca-certificates curl libstdc++6 && \
    rm -rf /var/lib/apt/lists/* && \
    node --version

WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN grep -v '^pytest' requirements.txt > /tmp/runtime.txt && \
    pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com -r /tmp/runtime.txt && \
    rm -f /tmp/runtime.txt
COPY backend/app/ ./app/

WORKDIR /app/frontend
COPY frontend/.next/standalone/ ./
COPY frontend/.next/static/ ./.next/static/
COPY frontend/public/ ./public/

# One worker keeps Nginx within the container budget on many-core hosts.
RUN rm -f /etc/nginx/sites-enabled/default /etc/nginx/conf.d/*.conf && \
    sed -i 's/^worker_processes .*/worker_processes 1;/' /etc/nginx/nginx.conf
COPY deploy/nginx.conf /etc/nginx/conf.d/velvet.conf
COPY deploy/entrypoint.sh /usr/local/bin/velvet-entrypoint.sh
RUN chmod +x /usr/local/bin/velvet-entrypoint.sh && nginx -t && test -s server.js

WORKDIR /app
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --start-period=12s --retries=3 \
    CMD curl -fsS http://127.0.0.1:80/velvet/api/health >/dev/null && curl -fsS http://127.0.0.1:80/velvet >/dev/null || exit 1
CMD ["/usr/local/bin/velvet-entrypoint.sh"]
