#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .local
OLLAMA_BIN=$(command -v ollama || true)
if [[ -z "$OLLAMA_BIN" && -x .tooling/ollama/bin/ollama ]]; then OLLAMA_BIN=.tooling/ollama/bin/ollama; fi
if [[ -n "$OLLAMA_BIN" ]] && ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  nohup setsid env OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS="$PWD/.tooling/ollama-models" "$OLLAMA_BIN" serve >.local/ollama.log 2>&1 & echo $! >.local/ollama.pid
fi
nohup setsid env UV_CACHE_DIR=${UV_CACHE_DIR:-/tmp/jobn-uv-cache} uv run --project apps/api uvicorn jobn_api.main:app --host 127.0.0.1 --port 8000 >.local/api.log 2>&1 & echo $! >.local/api.pid
nohup setsid env XDG_DATA_HOME=${XDG_DATA_HOME:-/tmp/jobn-pnpm-data} XDG_CACHE_HOME=${XDG_CACHE_HOME:-/tmp/jobn-pnpm-cache} pnpm --filter web dev >.local/web.log 2>&1 & echo $! >.local/web.pid
api_ready=0
for _ in $(seq 1 45); do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; then
    api_ready=1
    break
  fi
  sleep 1
done
if [[ "$api_ready" != 1 ]]; then
  echo "API did not become ready. Recent API log:" >&2
  tail -n 40 .local/api.log >&2 || true
  exit 1
fi

web_ready=0
for _ in $(seq 1 45); do
  if [[ $(curl -sS -o /dev/null -w '%{http_code}' http://127.0.0.1:3000 2>/dev/null || true) == 200 ]]; then
    web_ready=1
    break
  fi
  sleep 1
done
if [[ "$web_ready" != 1 ]]; then
  echo "Web app did not become ready. Recent web log:" >&2
  tail -n 40 .local/web.log >&2 || true
  exit 1
fi

echo "JOBN ready"
echo "Web: http://127.0.0.1:3000"
echo "API: http://127.0.0.1:8000"
