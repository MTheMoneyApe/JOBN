#!/usr/bin/env bash
set -euo pipefail

# JOBN — Windows 11 / WSL2 Local Verification Handoff Script (MISSION 08 Checkpoint F.2)
# Target workspace: /mnt/c/Users/M/Projects/JOBN (Intel i5-1135G7, 8 GB RAM)
# Safety guarantees:
#   - Never auto-pulls or downloads Ollama models.
#   - Never deletes or overwrites .local/ or existing user data (uses mktemp -d under /tmp).
#   - Runs live Ollama tests sequentially (one by one) and verifies /api/ps unload after each.
#   - Cleans up only the backend/frontend processes started by this script via trap.

EXPECTED_BRANCH="${EXPECTED_BRANCH:-develop}"
OLLAMA_URL="${OLLAMA_URL:-http://127.0.0.1:11434}"
API_HOST="127.0.0.1"
API_PORT="8000"
WEB_HOST="127.0.0.1"
WEB_PORT="3000"

EXPECTED_SHA=""
NO_BUILD=0
USE_DEV=0
REPO_DIR="${JOBN_REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"

usage() {
  cat <<'EOF'
Usage: scripts/verify-wsl2-local.sh [OPTIONS] [EXPECTED_SHA]

Options:
  --expected-sha <sha>   Verify HEAD matches the exact expected commit SHA
  --no-build             Skip 'pnpm --filter web build' before 'pnpm --filter web start'
  --dev                  Start frontend with 'pnpm --filter web dev' instead of build+start
  --repo-dir <path>      Override repository path (default: script parent, e.g. /mnt/c/Users/M/Projects/JOBN)
  -h, --help             Show this help message

Environment:
  EXPECTED_BRANCH        Git branch to verify (default: develop)
  OLLAMA_URL             Loopback Ollama URL (default: http://127.0.0.1:11434)
  JOBN_REPO_DIR          Repository path override
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --expected-sha)
      EXPECTED_SHA="${2:-}"
      shift 2
      ;;
    --no-build)
      NO_BUILD=1
      shift
      ;;
    --dev)
      USE_DEV=1
      shift
      ;;
    --repo-dir)
      REPO_DIR="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [[ -z "$EXPECTED_SHA" ]]; then
        EXPECTED_SHA="$1"
        shift
      else
        echo "Unexpected positional argument: $1" >&2
        usage >&2
        exit 2
      fi
      ;;
  esac
done

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
SUMMARY_LOG="/tmp/jobn-wsl2-summary-${TIMESTAMP}.log"
ISOLATED_DATA_DIR="$(mktemp -d /tmp/jobn-wsl2-data.XXXXXX)"
export JOBN_DATA_DIR="$ISOLATED_DATA_DIR"

API_PID=""
WEB_PID=""

declare -a RESULT_NAMES=()
declare -a RESULT_STATUSES=()
declare -a RESULT_DETAILS=()

record_result() {
  local name="$1"
  local status="$2"
  local detail="$3"
  RESULT_NAMES+=("$name")
  RESULT_STATUSES+=("$status")
  RESULT_DETAILS+=("$detail")
}

log() {
  printf '%s\n' "$*" | tee -a "$SUMMARY_LOG"
}

terminate_pid() {
  local pid="$1"
  [[ -n "$pid" ]] || return 0
  kill -TERM -- -"$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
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
  local child
  for child in $(pgrep -P "$pid" 2>/dev/null || true); do
    stop_tree "$child"
  done
  terminate_pid "$pid"
  wait_for_exit "$pid"
}

cleanup() {
  local exit_code=$?
  if [[ -n "$WEB_PID" ]]; then
    stop_tree "$WEB_PID"
  fi
  if [[ -n "$API_PID" ]]; then
    stop_tree "$API_PID"
  fi
  exit "$exit_code"
}
trap cleanup EXIT INT TERM

tree_rss_kb() {
  local root_pid="$1"
  local total_kb=0
  local pids_to_visit=("$root_pid")
  local idx=0
  while [[ $idx -lt ${#pids_to_visit[@]} ]]; do
    local p="${pids_to_visit[$idx]}"
    idx=$((idx + 1))
    if kill -0 "$p" 2>/dev/null; then
      local rss
      rss=$(ps -o rss= -p "$p" 2>/dev/null | tr -d '[:space:]' || true)
      if [[ "$rss" =~ ^[0-9]+$ ]]; then
        total_kb=$((total_kb + rss))
      fi
      local child
      for child in $(pgrep -P "$p" 2>/dev/null || true); do
        pids_to_visit+=("$child")
      done
    fi
  done
  printf '%s' "$total_kb"
}

port_in_use() {
  local port="$1"
  python3 -c "
import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(0.5)
res = s.connect_ex(('127.0.0.1', int(sys.argv[1])))
s.close()
sys.exit(0 if res == 0 else 1)
" "$port" 2>/dev/null
}

check_ollama_unloaded() {
  local label="$1"
  local unloaded=0
  local ps_json=""
  for _ in $(seq 1 10); do
    ps_json="$(curl -fsS "$OLLAMA_URL/api/ps" 2>/dev/null || true)"
    if [[ -n "$ps_json" ]] && python3 -c "
import json, sys
data = json.loads(sys.argv[1])
models = data.get('models', [])
sys.exit(0 if isinstance(models, list) and len(models) == 0 else 1)
" "$ps_json" 2>/dev/null; then
      unloaded=1
      break
    fi
    sleep 1
  done
  if [[ "$unloaded" -eq 1 ]]; then
    record_result "Unload check after $label" "PASS" "/api/ps returned {\"models\":[]}"
  else
    record_result "Unload check after $label" "FAIL" "/api/ps still reports loaded models: ${ps_json:-unreachable}"
  fi
}

overall_exit_code() {
  local has_fail="$1"
  local has_blocked="$2"
  if [[ "$has_fail" -eq 1 ]]; then
    printf '%s' "1"
  elif [[ "$has_blocked" -eq 1 ]]; then
    printf '%s' "2"
  else
    printf '%s' "0"
  fi
}

print_summary_and_checklist() {
  log ""
  log "================================================================================"
  log "JOBN WSL2 LOCAL VERIFICATION SUMMARY"
  log "================================================================================"
  log "Timestamp (UTC)   : $TIMESTAMP"
  log "Repository        : $REPO_DIR"
  log "Isolated Data Dir : $ISOLATED_DATA_DIR"
  log "Summary Log       : $SUMMARY_LOG"
  log "--------------------------------------------------------------------------------"
  printf '%-48s | %-8s | %s\n' "Check" "Status" "Details" | tee -a "$SUMMARY_LOG"
  printf '%-48s-+-%-8s-+-%s\n' "------------------------------------------------" "--------" "------------------------------" | tee -a "$SUMMARY_LOG"

  local has_fail=0
  local has_blocked=0
  local i
  for i in "${!RESULT_NAMES[@]}"; do
    printf '%-48s | %-8s | %s\n' "${RESULT_NAMES[$i]}" "${RESULT_STATUSES[$i]}" "${RESULT_DETAILS[$i]}" | tee -a "$SUMMARY_LOG"
    case "${RESULT_STATUSES[$i]}" in
      FAIL) has_fail=1 ;;
      BLOCKED) has_blocked=1 ;;
    esac
  done

  log "--------------------------------------------------------------------------------"
  OVERALL_EXIT="$(overall_exit_code "$has_fail" "$has_blocked")"
  if [[ "$has_fail" -eq 1 ]]; then
    log "OVERALL VERDICT: FAIL"
  elif [[ "$has_blocked" -eq 1 ]]; then
    log "OVERALL VERDICT: BLOCKED (see BLOCKED items above)"
  else
    log "OVERALL VERDICT: PASS"
  fi
  log "================================================================================"
  log ""
  log "MANUAL BROWSER E2E CHECKLIST (WSL2 / Windows 11)"
  log "--------------------------------------------------------------------------------"
  log "1. Start JOBN with isolated data (in separate terminals or background):"
  log "   export JOBN_DATA_DIR=\"$ISOLATED_DATA_DIR\""
  log "   export JOBN_OLLAMA_URL=\"$OLLAMA_URL\""
  log "   uv run --project apps/api uvicorn jobn_api.main:app --host 127.0.0.1 --port 8000"
  log "   pnpm --filter web start -H 127.0.0.1 -p 3000"
  log "2. Open http://127.0.0.1:3000 in browser and verify:"
  log "   [ ] CV-first onboarding: upload synthetic CV -> review/edit extracted facts -> save profile & preferences (no raw JSON)."
  log "   [ ] Job discovery (/jobs): add public Greenhouse/Lever/Ashby source -> sync -> verify real jobs & official URLs."
  log "   [ ] AI matching (/matches): generate matches -> verify explainable score, evidence coverage vs compatibility, unknowns."
  log "   [ ] ATS documents (/documents): tailor CV & cover letter -> verify against original CV -> copy/export -> master profile intact."
  log "   [ ] Application Assistant (/applications): prepare -> confirm sensitive answers -> approve locally -> open official URL without submission -> verify Prepared / Approved / Opened externally states."
  log "   [ ] SQLCipher & persistence: lock storage -> reload -> unlock -> verify profile, jobs, matches, documents, applications persist."
  log "================================================================================"
}

log "=== JOBN Windows 11 / WSL2 Local Verification ==="
log "Repo directory    : $REPO_DIR"
log "Isolated data dir : $ISOLATED_DATA_DIR"
log "Summary log       : $SUMMARY_LOG"

if [[ ! -d "$REPO_DIR/.git" ]]; then
  record_result "Repository check" "FAIL" "$REPO_DIR is not a git repository"
  print_summary_and_checklist
  exit 1
fi

cd "$REPO_DIR"

# 1. Verify branch & working tree
CURRENT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$CURRENT_BRANCH" != "$EXPECTED_BRANCH" ]]; then
  record_result "Git branch ($EXPECTED_BRANCH)" "FAIL" "On branch '$CURRENT_BRANCH'"
  print_summary_and_checklist
  exit 1
fi
record_result "Git branch ($EXPECTED_BRANCH)" "PASS" "$CURRENT_BRANCH"

TRACKED_DIRTY="$(git status --short --untracked-files=no)"
if [[ -n "$TRACKED_DIRTY" ]]; then
  record_result "Git working tree" "FAIL" "Tracked modifications present; aborting to protect local changes"
  log "$TRACKED_DIRTY"
  print_summary_and_checklist
  exit 1
fi
UNTRACKED_FILES="$(git status --short)"
if [[ -n "$UNTRACKED_FILES" ]]; then
  log "WARNING: Untracked files present in working tree (not blocking):"
  log "$UNTRACKED_FILES"
  record_result "Git working tree" "PASS" "Clean tracked tree (untracked files present)"
else
  record_result "Git working tree" "PASS" "Clean"
fi

# 2. Fast-forward update
if git fetch origin "$EXPECTED_BRANCH" >>"$SUMMARY_LOG" 2>&1 && git merge --ff-only "origin/$EXPECTED_BRANCH" >>"$SUMMARY_LOG" 2>&1; then
  record_result "Git fast-forward update" "PASS" "Merged origin/$EXPECTED_BRANCH"
else
  record_result "Git fast-forward update" "FAIL" "git fetch/merge --ff-only failed (see $SUMMARY_LOG)"
  print_summary_and_checklist
  exit 1
fi

# 3. Verify exact HEAD
ACTUAL_HEAD="$(git rev-parse HEAD)"
REMOTE_HEAD="$(git rev-parse "origin/$EXPECTED_BRANCH")"
if [[ "$ACTUAL_HEAD" != "$REMOTE_HEAD" ]]; then
  record_result "HEAD matches origin/$EXPECTED_BRANCH" "FAIL" "HEAD=$ACTUAL_HEAD != origin=$REMOTE_HEAD"
  print_summary_and_checklist
  exit 1
fi
if [[ -n "$EXPECTED_SHA" ]] && [[ "$ACTUAL_HEAD" != "$EXPECTED_SHA" ]]; then
  record_result "HEAD matches expected SHA" "FAIL" "HEAD=$ACTUAL_HEAD != expected=$EXPECTED_SHA"
  print_summary_and_checklist
  exit 1
fi
record_result "Exact HEAD verification" "PASS" "$ACTUAL_HEAD"

# 4. Isolated data directory check
record_result "Isolated JOBN_DATA_DIR" "PASS" "$ISOLATED_DATA_DIR (.local/ untouched)"

# 5 & 6. Check Ollama availability and required models (no auto-pull!)
OLLAMA_READY=0
MODELS_READY=0
EMBED_MODEL="nomic-embed-text:latest"
TAGS_JSON=""

if TAGS_JSON="$(curl -fsS "$OLLAMA_URL/api/tags" 2>/dev/null)"; then
  OLLAMA_READY=1
  AVAILABLE_MODELS="$(python3 -c "
import json, sys
data = json.loads(sys.argv[1])
names = [m.get('name', '') for m in data.get('models', []) if isinstance(m, dict)]
print(', '.join(names) if names else '(none)')
" "$TAGS_JSON" 2>/dev/null || echo "(parse error)")"
  record_result "Ollama availability ($OLLAMA_URL)" "PASS" "Models: $AVAILABLE_MODELS"

  HAS_QWEN=0
  HAS_EMBED=0
  if python3 -c "
import json, sys
data = json.loads(sys.argv[1])
names = [m.get('name', '') for m in data.get('models', []) if isinstance(m, dict)]
sys.exit(0 if any(n == 'qwen3:1.7b' for n in names) else 1)
" "$TAGS_JSON" 2>/dev/null; then
    HAS_QWEN=1
  fi

  EMBED_DETECTED="$(python3 -c "
import json, sys
data = json.loads(sys.argv[1])
names = [m.get('name', '') for m in data.get('models', []) if isinstance(m, dict)]
for candidate in ('nomic-embed-text:latest', 'nomic-embed-text'):
    if candidate in names:
        print(candidate)
        sys.exit(0)
sys.exit(1)
" "$TAGS_JSON" 2>/dev/null || true)"
  if [[ -n "$EMBED_DETECTED" ]]; then
    HAS_EMBED=1
    EMBED_MODEL="$EMBED_DETECTED"
  fi

  if [[ "$HAS_QWEN" -eq 1 && "$HAS_EMBED" -eq 1 ]]; then
    MODELS_READY=1
    record_result "Required models (qwen3:1.7b, nomic-embed-text)" "PASS" "Found qwen3:1.7b and $EMBED_MODEL"
  else
    MISSING_MSG=""
    [[ "$HAS_QWEN" -eq 0 ]] && MISSING_MSG+="qwen3:1.7b "
    [[ "$HAS_EMBED" -eq 0 ]] && MISSING_MSG+="nomic-embed-text "
    record_result "Required models (qwen3:1.7b, nomic-embed-text)" "BLOCKED" "Missing: ${MISSING_MSG% } (run manual 'ollama pull' — auto-pull disabled)"
    log "MANUAL ACTION REQUIRED (auto-pull is disabled):"
    [[ "$HAS_QWEN" -eq 0 ]] && log "  ollama pull qwen3:1.7b"
    [[ "$HAS_EMBED" -eq 0 ]] && log "  ollama pull nomic-embed-text"
  fi
else
  record_result "Ollama availability ($OLLAMA_URL)" "BLOCKED" "Ollama is not reachable at $OLLAMA_URL"
  record_result "Required models (qwen3:1.7b, nomic-embed-text)" "BLOCKED" "Ollama unavailable"
fi

# 7 & 8. Sequential live Ollama integration tests + /api/embed probe + unload checks
OLLAMA_TESTS=(
  "apps/api/tests/test_ollama.py::test_live_ollama_and_sequential_queue"
  "apps/api/tests/test_extraction.py::test_live_local_ollama_structured_extraction_and_unload"
  "apps/api/tests/test_document_assisted_generation.py::test_live_local_qwen_assisted_generation_and_unload"
  "apps/api/tests/test_application_assisted_generation.py::test_live_local_ollama_qwen_application_assistance_and_unload"
)

if [[ "$OLLAMA_READY" -eq 1 && "$MODELS_READY" -eq 1 ]]; then
  export RUN_OLLAMA_INTEGRATION=1
  export OLLAMA_URL

  for node_id in "${OLLAMA_TESTS[@]}"; do
    short_name="${node_id##*::}"
    log "Running sequentially: $node_id"
    t0=$(date +%s)
    if uv run --project apps/api pytest -c apps/api/pyproject.toml "$node_id" -rs >>"$SUMMARY_LOG" 2>&1; then
      t1=$(date +%s)
      record_result "Ollama test: $short_name" "PASS" "$((t1 - t0))s"
    else
      t1=$(date +%s)
      record_result "Ollama test: $short_name" "FAIL" "$((t1 - t0))s (see $SUMMARY_LOG)"
    fi
    check_ollama_unloaded "$short_name"
  done

  log "Running /api/embed probe for $EMBED_MODEL with keep_alive=0"
  t0=$(date +%s)
  if curl -fsS -X POST "$OLLAMA_URL/api/embed" \
    -H 'Content-Type: application/json' \
    -d "{\"model\":\"$EMBED_MODEL\",\"input\":\"python fastapi sqlcipher\",\"truncate\":true,\"keep_alive\":\"0\"}" >>"$SUMMARY_LOG" 2>&1; then
    t1=$(date +%s)
    record_result "Ollama /api/embed ($EMBED_MODEL)" "PASS" "$((t1 - t0))s"
  else
    t1=$(date +%s)
    record_result "Ollama /api/embed ($EMBED_MODEL)" "FAIL" "$((t1 - t0))s (see $SUMMARY_LOG)"
  fi
  check_ollama_unloaded "embed probe"
else
  for node_id in "${OLLAMA_TESTS[@]}"; do
    short_name="${node_id##*::}"
    record_result "Ollama test: $short_name" "BLOCKED" "Ollama or required models unavailable"
  done
  record_result "Ollama /api/embed ($EMBED_MODEL)" "BLOCKED" "Ollama or required models unavailable"
fi

# 9. Start backend and frontend (isolated data dir, clean trap cleanup)
if port_in_use "$API_PORT"; then
  record_result "Backend startup (127.0.0.1:$API_PORT)" "FAIL" "Port $API_PORT already in use; refusing to touch unrelated process"
else
  log "Starting backend on $API_HOST:$API_PORT with JOBN_DATA_DIR=$ISOLATED_DATA_DIR"
  t0=$(date +%s)
  setsid env JOBN_DATA_DIR="$ISOLATED_DATA_DIR" JOBN_OLLAMA_URL="$OLLAMA_URL" \
    uv run --project apps/api uvicorn jobn_api.main:app --host "$API_HOST" --port "$API_PORT" \
    >"$ISOLATED_DATA_DIR/api.log" 2>&1 &
  API_PID=$!

  api_ready=0
  for _ in $(seq 1 45); do
    if curl -fsS "http://$API_HOST:$API_PORT/health" >/dev/null 2>&1; then
      api_ready=1
      break
    fi
    sleep 1
  done
  t1=$(date +%s)
  if [[ "$api_ready" -eq 1 ]]; then
    record_result "Backend startup (127.0.0.1:$API_PORT)" "PASS" "Ready in $((t1 - t0))s (PID $API_PID)"
  else
    record_result "Backend startup (127.0.0.1:$API_PORT)" "FAIL" "Not ready within 45s (see $ISOLATED_DATA_DIR/api.log)"
  fi
fi

if port_in_use "$WEB_PORT"; then
  record_result "Frontend startup (127.0.0.1:$WEB_PORT)" "FAIL" "Port $WEB_PORT already in use; refusing to touch unrelated process"
else
  if [[ "$USE_DEV" -eq 1 ]]; then
    log "Starting frontend in dev mode on $WEB_HOST:$WEB_PORT"
    t0=$(date +%s)
    setsid env CI=true pnpm --filter web dev >"$ISOLATED_DATA_DIR/web.log" 2>&1 &
    WEB_PID=$!
  else
    if [[ "$NO_BUILD" -eq 0 ]]; then
      log "Building frontend (pnpm --filter web build)..."
      bt0=$(date +%s)
      if CI=true pnpm --filter web build >>"$SUMMARY_LOG" 2>&1; then
        bt1=$(date +%s)
        record_result "Frontend build (pnpm --filter web build)" "PASS" "$((bt1 - bt0))s"
      else
        bt1=$(date +%s)
        record_result "Frontend build (pnpm --filter web build)" "FAIL" "$((bt1 - bt0))s (see $SUMMARY_LOG)"
      fi
    else
      record_result "Frontend build (--no-build)" "PASS" "Skipped by --no-build"
    fi

    log "Starting frontend (pnpm --filter web start -H $WEB_HOST -p $WEB_PORT)"
    t0=$(date +%s)
    setsid env CI=true JOBN_WEB_HOST="$WEB_HOST" JOBN_WEB_PORT="$WEB_PORT" \
      pnpm --filter web start -H "$WEB_HOST" -p "$WEB_PORT" >"$ISOLATED_DATA_DIR/web.log" 2>&1 &
    WEB_PID=$!
  fi

  web_ready=0
  web_exited=0
  for _ in $(seq 1 45); do
    if [[ -n "$WEB_PID" ]] && ! kill -0 "$WEB_PID" 2>/dev/null; then
      web_exited=1
      break
    fi
    code="$(curl -sS -o /dev/null -w '%{http_code}' "http://$WEB_HOST:$WEB_PORT/" 2>/dev/null || true)"
    if [[ "$code" == "200" ]]; then
      web_ready=1
      break
    fi
    sleep 1
  done
  t1=$(date +%s)
  if [[ "$web_ready" -eq 1 ]]; then
    record_result "Frontend startup (127.0.0.1:$WEB_PORT)" "PASS" "Ready in $((t1 - t0))s (PID $WEB_PID)"
  elif [[ "$web_exited" -eq 1 ]]; then
    record_result "Frontend startup (127.0.0.1:$WEB_PORT)" "FAIL" "Frontend process exited before becoming ready (see $ISOLATED_DATA_DIR/web.log)"
  else
    record_result "Frontend startup (127.0.0.1:$WEB_PORT)" "FAIL" "Not ready within 45s (see $ISOLATED_DATA_DIR/web.log)"
  fi
fi

# 10. Verify /health and all 5 routes return HTTP 200
health_code="$(curl -sS -o /dev/null -w '%{http_code}' "http://$API_HOST:$API_PORT/health" 2>/dev/null || true)"
if [[ "$health_code" == "200" ]]; then
  record_result "HTTP 200: /health" "PASS" "HTTP $health_code"
else
  record_result "HTTP 200: /health" "FAIL" "HTTP ${health_code:-000}"
fi

for route in "/" "/jobs" "/matches" "/documents" "/applications" "/settings"; do
  route_code="$(curl -sS -o /dev/null -w '%{http_code}' "http://$WEB_HOST:$WEB_PORT$route" 2>/dev/null || true)"
  if [[ "$route_code" == "200" ]]; then
    record_result "HTTP 200: $route" "PASS" "HTTP $route_code"
  else
    record_result "HTTP 200: $route" "FAIL" "HTTP ${route_code:-000}"
  fi
done

# 11. Measure RSS memory consumption (ps -o rss= for backend & frontend + free -m)
API_RSS_KB=0
WEB_RSS_KB=0
[[ -n "$API_PID" ]] && API_RSS_KB="$(tree_rss_kb "$API_PID")"
[[ -n "$WEB_PID" ]] && WEB_RSS_KB="$(tree_rss_kb "$WEB_PID")"
API_RSS_MB="$(python3 -c "print(f'{int($API_RSS_KB)/1024:.1f}')")"
WEB_RSS_MB="$(python3 -c "print(f'{int($WEB_RSS_KB)/1024:.1f}')")"

log ""
log "--- Memory Snapshot (free -m & process tree RSS) ---"
free -m | tee -a "$SUMMARY_LOG"
log "Backend RSS : ${API_RSS_KB} KB (${API_RSS_MB} MB)"
log "Frontend RSS: ${WEB_RSS_KB} KB (${WEB_RSS_MB} MB)"
record_result "Memory RSS measurement" "PASS" "Backend ${API_RSS_MB} MB, Frontend ${WEB_RSS_MB} MB"

# 12. Structured PASS/FAIL/BLOCKED summary table & manual browser E2E checklist
print_summary_and_checklist
exit "$OVERALL_EXIT"
