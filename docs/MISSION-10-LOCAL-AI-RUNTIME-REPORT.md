# MISSION-10 — Local AI Runtime & Ollama Management Report

- **Mission:** `M10` — Local AI Runtime & Ollama Management
- **Date:** `2026-12-25`
- **Branch:** `cursor/m10-local-ai-runtime-5e8b` (branched from `develop` at `82bd9ef`)
- **Implementation commit:** `b4bef056a86fd94514c6524e388d40b9778a60a7`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used `httpx.MockTransport` and local process checks. Live Ollama pull/cancel on the physical Windows 11 / Intel i5-1135G7 / 8 GB RAM laptop remains `PENDING_LOCAL_VERIFICATION`. Mock success is not `LIVE_VERIFIED`.

---

## 1. Executive Summary

MISSION-10 adds a loopback-only local AI runtime so JOBN can detect Ollama, explain installation, recommend the 8 GB sequential profile, and download only the approved models after an explicit user click. Inference and `/api/pull` share `LOCAL_MODEL_LOCK`. Deterministic fallbacks remain available when Ollama is absent, stopped, or failing. JOBN never auto-pulls models on startup or status checks (`auto_pull: false`) and never runs an installer.

---

## 2. Delivered Scope

### Backend

- `apps/api/jobn_api/ollama_runtime.py`: runtime service for reachability, `/api/version`, `/api/tags`, `/api/ps`, host RAM, recommendation, install guidance, explicit pulls, NDJSON progress, and cancellation.
- `apps/api/jobn_api/ollama_runtime_router.py`: authenticated routes registered in `main.py` behind `require_session` and usable while encrypted storage is locked:
  - `GET /api/v1/local-ai/status`
  - `GET /api/v1/local-ai/install-guidance`
  - `POST /api/v1/local-ai/pulls` → `202` / `422` / `409` / `503`
  - `GET /api/v1/local-ai/pulls/{pull_id}`
  - `POST /api/v1/local-ai/pulls/{pull_id}/cancel`
- Loopback validation on `OllamaClient`, `Settings.ollama_url`, and the runtime service (`127.0.0.1`, `localhost`, `::1`; HTTP only).
- `extract_with_ollama` now acquires shared `LOCAL_MODEL_LOCK` instead of a private extraction lock. `EXTRACTION_LOCK` remains as an alias of `LOCAL_MODEL_LOCK`.
- Pulls hold `LOCAL_MODEL_LOCK` for the in-flight download and return `409` when inference or another pull already holds it.
- Allowlist: `qwen3:1.7b`, `nomic-embed-text:latest`.
- Guardrails reported by status: `sequential: true`, `keep_alive: 0`, `auto_pull: false`, `deterministic_fallback_available: true`.

### Frontend

- `apps/web/app/_components/local-ai-panel.tsx` integrated into the Dashboard **Estado local** card.
- Shows Ollama status, RAM recommendation, required/installed/running models, install guidance when Ollama is absent, explicit **Descargar** buttons, polling progress, **Cancelar descarga**, and deterministic-fallback copy.
- No new top-level Next.js routes. Web `standalone` and `JOBN_DESKTOP_EXPORT=1` static export both remain 8/8.

---

## 3. Security & Hardware Guardrails

- Ollama HTTP is loopback-only. Non-loopback URLs are rejected before any request.
- Status, guidance, and startup never call `/api/pull`.
- Pullable models are restricted to the approved allowlist.
- Sequential 8 GB profile: one local model operation at a time via `LOCAL_MODEL_LOCK`; inference/embed calls keep `keep_alive: 0`.
- Tight memory (`total < 6 GiB` or `available < 2 GiB`) recommends pure deterministic mode.
- Session token stays in the `X-JOBN-Session` header. No tokens or secrets are written to `localStorage`/`sessionStorage`.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`521 passed, 7 skipped, 1 warning`) |
| `apps/api/tests/test_ollama_runtime.py` | PASS (MockTransport coverage; live opt-in skipped) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`10/10`) |
| `next build` standalone | PASS (`8/8`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`8/8`, `Static export audit passed`) |
| `cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml` | PASS (`4 passed`) |

Covered mock cases include reachable/unreachable Ollama, missing models, RAM recommendations, `422` disallowed model, non-loopback rejection, NDJSON progress, cancellation, `409` lock contention, `401` without session, zero `/api/pull` on read endpoints, storage-locked access, and extraction mutual exclusion with `LOCAL_MODEL_LOCK`.

---

## 5. Pending Local Verification

- Physical Windows 11 8 GB RAM live Ollama detection, explicit pull, progress, and cancel.
- Confirm `/api/ps` returns no loaded models after sequential inference with `keep_alive: 0`.
- Confirm peak RAM while Tauri + sidecar + `qwen3:1.7b` run together.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
