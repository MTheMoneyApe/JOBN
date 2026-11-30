#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"

terminate_pid() {
  local pid="$1"
  [[ -n "$pid" ]] || return 0
  kill -- -"$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
}

wait_for_exit() {
  local pid="$1"
  for _ in $(seq 1 20); do
    if ! kill -0 "$pid" 2>/dev/null; then
      return 0
    fi
    sleep 0.1
  done
  kill -KILL -- -"$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
}

stop_tree() {
  local pid="$1"
  [[ -n "$pid" ]] || return 0

  # Stop known descendants first so package-manager launchers cannot leave
  # a detached Next child listening on :3000.
  for child in $(pgrep -P "$pid" 2>/dev/null || true); do
    stop_tree "$child"
  done

  terminate_pid "$pid"
  wait_for_exit "$pid"
}

for name in web api ollama; do
  file=".local/$name.pid"
  if [[ -f "$file" ]]; then
    pid=$(cat "$file")
    stop_tree "$pid"
    rm -f "$file"
  fi
done

# Reap any orphaned Next process whose cwd belongs to this checkout. This is
# intentionally scoped to JOBN so unrelated local Next apps are never touched.
for pid in $(pgrep -f 'next-server|next dev' 2>/dev/null || true); do
  cwd=$(readlink -f "/proc/$pid/cwd" 2>/dev/null || true)
  if [[ "$cwd" == "$ROOT/apps/web" || "$cwd" == "$ROOT" ]]; then
    stop_tree "$pid"
  fi
done
