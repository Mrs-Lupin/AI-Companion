#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/Users/mrs_lupin/.nvm/versions/node/v22.21.1/bin:$PATH"

if ! command -v npm >/dev/null || ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) < 22 ? 1 : 0)'; then
  echo "请先安装 Node.js 22 或更高版本和 npm。" >&2
  exit 1
fi
if [[ ! -x backend/.venv/bin/python ]]; then
  python3 -m venv backend/.venv
fi
python=backend/.venv/bin/python
if [[ ! -x backend/.venv/bin/uvicorn || backend/requirements.txt -nt backend/.venv/bin/uvicorn ]]; then
  "$python" -m pip install -r backend/requirements.txt
fi
if [[ ! -x frontend/node_modules/.bin/next || frontend/package.json -nt frontend/node_modules/.package-lock.json ]]; then
  (cd frontend && npm install)
fi

"$python" - <<'PY'
import socket
for port in (8000, 3000):
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind(("127.0.0.1", port))
        except OSError as exc:
            raise SystemExit(f"无法使用 127.0.0.1:{port}，请检查端口占用。{exc}")
PY

api_pid=
web_pid=
cleanup() {
  trap - EXIT INT TERM HUP
  for pid in "$web_pid" "$api_pid"; do
    if [[ -n "$pid" ]]; then kill -TERM "$pid" 2>/dev/null || true; fi
  done
  wait || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
"$python" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 &
api_pid=$!
"$python" - <<'PY'
import time, urllib.request
for _ in range(100):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=1) as res:
            if res.status == 200:
                break
    except OSError:
        pass
    time.sleep(.15)
else:
    raise SystemExit("后端启动超时，请查看上方日志。")
PY
(cd frontend && exec node node_modules/next/dist/bin/next dev --hostname 127.0.0.1 --port 3000) &
web_pid=$!
echo "打开 http://127.0.0.1:3000 ，按 Ctrl+C 同时退出两个服务。"
while kill -0 "$web_pid" 2>/dev/null && kill -0 "$api_pid" 2>/dev/null; do
  sleep 1
done
echo "一个服务已退出，正在关闭另一个服务。" >&2
exit 1
