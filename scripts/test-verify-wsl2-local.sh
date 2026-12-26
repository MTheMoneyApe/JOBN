#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$ROOT/scripts/verify-wsl2-local.sh"

bash -n "$SCRIPT"

help_output="$("$SCRIPT" --help)"
printf '%s\n' "$help_output" | grep -q "EXPECTED_BRANCH"
printf '%s\n' "$help_output" | grep -q "develop"

grep -F 'EXPECTED_BRANCH="${EXPECTED_BRANCH:-develop}"' "$SCRIPT" >/dev/null
if grep -F 'EXPECTED_BRANCH="feat/m08-self-serve-core-flow"' "$SCRIPT" >/dev/null; then
  echo "verify-wsl2-local.sh still hardcodes the M08 feature branch" >&2
  exit 1
fi

fn="$(sed -n '/^overall_exit_code()/,/^}/p' "$SCRIPT")"
if [[ -z "$fn" ]]; then
  echo "overall_exit_code() is missing from verify-wsl2-local.sh" >&2
  exit 1
fi

pass_code="$(bash -c "$fn"$'\n''overall_exit_code 0 0')"
fail_code="$(bash -c "$fn"$'\n''overall_exit_code 1 0')"
blocked_code="$(bash -c "$fn"$'\n''overall_exit_code 0 1')"
fail_wins_code="$(bash -c "$fn"$'\n''overall_exit_code 1 1')"

[[ "$pass_code" == "0" ]]
[[ "$fail_code" == "1" ]]
[[ "$blocked_code" == "2" ]]
[[ "$fail_wins_code" == "1" ]]

grep -F 'OVERALL VERDICT: BLOCKED' "$SCRIPT" >/dev/null
grep -F 'exit "$OVERALL_EXIT"' "$SCRIPT" >/dev/null

WEB_PACKAGE="$ROOT/apps/web/package.json"
WEB_START="$ROOT/apps/web/scripts/start.mjs"
if ! grep -F '"start":"node ./scripts/start.mjs"' "$WEB_PACKAGE" >/dev/null; then
  echo "apps/web/package.json is missing the production start script" >&2
  exit 1
fi
if [[ ! -f "$WEB_START" ]]; then
  echo "apps/web/scripts/start.mjs is missing" >&2
  exit 1
fi
if ! grep -F 'pnpm --filter web start' "$SCRIPT" >/dev/null; then
  echo "verify-wsl2-local.sh no longer starts the frontend with pnpm --filter web start" >&2
  exit 1
fi
if grep -F 'next start' "$SCRIPT" >/dev/null; then
  echo "verify-wsl2-local.sh still documents next start, which does not match the standalone web build" >&2
  exit 1
fi

echo "verify-wsl2-local.sh syntax and exit-code checks passed"
