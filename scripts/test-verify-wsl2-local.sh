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

echo "verify-wsl2-local.sh syntax and exit-code checks passed"
