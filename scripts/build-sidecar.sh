#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SPEC_PATH="${ROOT_DIR}/apps/api/packaging/jobn_api.spec"
DIST_DIR="${ROOT_DIR}/apps/api/dist"
WORK_DIR="${ROOT_DIR}/apps/api/build"
STAGE_DIR="${ROOT_DIR}/apps/desktop/src-tauri/resources/jobn-api"

STAGE_DESKTOP=0
for arg in "$@"; do
  case "$arg" in
    --stage-desktop)
      STAGE_DESKTOP=1
      ;;
    *)
      echo "Unknown argument: $arg" >&2
      echo "Usage: $0 [--stage-desktop]" >&2
      exit 2
      ;;
  esac
done

rm -rf "${DIST_DIR}/jobn-api" "${WORK_DIR}/jobn-api"

uv run --project "${ROOT_DIR}/apps/api" pyinstaller \
  --noconfirm \
  --clean \
  --distpath "${DIST_DIR}" \
  --workpath "${WORK_DIR}" \
  "${SPEC_PATH}"

if [[ ! -x "${DIST_DIR}/jobn-api/jobn-api" ]]; then
  echo "Expected sidecar executable not found at ${DIST_DIR}/jobn-api/jobn-api" >&2
  exit 1
fi

echo "Built sidecar onedir bundle at ${DIST_DIR}/jobn-api"

if [[ "${STAGE_DESKTOP}" -eq 1 ]]; then
  rm -rf "${STAGE_DIR}"
  mkdir -p "$(dirname "${STAGE_DIR}")"
  cp -R "${DIST_DIR}/jobn-api" "${STAGE_DIR}"
  echo "Staged sidecar bundle to ${STAGE_DIR}"
fi
