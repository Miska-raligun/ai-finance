#!/usr/bin/env bash
# 本地开发:装依赖,前台启动后端(5000)、两个 MCP 服务(5001/5002)和 Vite 开发服务器(5173)。
# Ctrl+C 全部停掉。服务器部署请用 ./deploy.sh。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT/backend"

for port in 5000 5001 5002; do
  pid="$(lsof -ti:"$port" 2>/dev/null || true)"
  [ -n "$pid" ] && { echo "[dev] 端口 $port 被占用,结束进程 $pid"; kill "$pid"; }
done

[ -d venv ] || python3 -m venv venv
venv/bin/pip install -q --disable-pip-version-check -r requirements-dev.txt
[ -f .env ] || venv/bin/python config.py --init-env

venv/bin/waitress-serve --host=127.0.0.1 --port=5000 app:app > ../backend.log 2>&1 &
pids=($!)
venv/bin/python mcp_server.py > ../mcp.log 2>&1 &
pids+=($!)
venv/bin/python minimax_mcp_server.py > ../minimax_mcp.log 2>&1 &
pids+=($!)

cd "$ROOT/frontend"
[ -d node_modules ] || npm ci --no-audit --no-fund
npm run dev -- --open false > ../frontend.log 2>&1 &
pids+=($!)

cleanup() { echo "[dev] 停止…"; kill "${pids[@]}" 2>/dev/null || true; }
trap cleanup INT TERM EXIT

for _ in $(seq 1 30); do
  curl -fsS -o /dev/null -m 2 http://127.0.0.1:5000/api/heartbeat && break
  sleep 1
done
cat <<EOF

  前端         http://localhost:5173
  后端         http://localhost:5000
  记账 MCP     http://localhost:5001/mcp
  日志         backend.log / mcp.log / minimax_mcp.log / frontend.log

EOF
wait
