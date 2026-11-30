#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"

terminate_pid() {
  local pid="$1"
  [[ -n "$pid" ]] || return 0
  kill -- -"$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
}

for name in web api ollama; do
  file=".local/$name.pid"
  if [[ -f "$file" ]]; then
    pid=$(cat "$file")
    terminate_pid "$pid"
    rm -f "$file"
  fi
done

# pnpm/Next can occasionally leave a child server behind after the recorded
# launcher PID exits. Only reap processes whose cwd belongs to this JOBN copy.
for pid in $(pgrep -f 'next-server|next dev --hostname 127\.0\.0\.1' 2>/dev/null || true); do
  cwd=$(readlink -f "/proc/$pid/cwd" 2>/dev/null || true)
  if [[ "$cwd" == "$ROOT/apps/web" || "$cwd" == "$ROOT" ]]; then
    terminate_pid "$pid"
  fi
done
