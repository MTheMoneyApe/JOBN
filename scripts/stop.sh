#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
for name in web api ollama; do
  file=".local/$name.pid"
  if [[ -f "$file" ]]; then
    pid=$(cat "$file")
    kill -- -"$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
    rm -f "$file"
  fi
done
