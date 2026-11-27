#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .local
OLLAMA_BIN=$(command -v ollama || true)
if [[ -z "$OLLAMA_BIN" && -x .tooling/ollama/bin/ollama ]]; then OLLAMA_BIN=.tooling/ollama/bin/ollama; fi
if [[ -n "$OLLAMA_BIN" ]] && ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS="$PWD/.tooling/ollama-models" nohup "$OLLAMA_BIN" serve >.local/ollama.log 2>&1 & echo $! >.local/ollama.pid
fi
nohup env UV_CACHE_DIR=${UV_CACHE_DIR:-/tmp/jobn-uv-cache} uv run --project apps/api uvicorn jobn_api.main:app --host 127.0.0.1 --port 8000 >.local/api.log 2>&1 & echo $! >.local/api.pid
nohup env XDG_DATA_HOME=${XDG_DATA_HOME:-/tmp/jobn-pnpm-data} XDG_CACHE_HOME=${XDG_CACHE_HOME:-/tmp/jobn-pnpm-cache} pnpm --filter web dev >.local/web.log 2>&1 & echo $! >.local/web.pid
for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:8000/health >/dev/null && exit 0; sleep 1; done
echo "API did not become ready" >&2; exit 1
