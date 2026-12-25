# MISSION-14 — Advanced Semantic Matching Report

- **Mission:** `M14` — Advanced Semantic Matching
- **Date:** `2026-12-25`
- **Branch:** `cursor/m14-advanced-semantic-matching-d38d` (branched from `develop`)
- **Implementation commit:** `e1a8ac04a6cb1c8fa1b52f79706c1323702e8895`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, production Next.js builds, extension tests, and Tauri `cargo test`. Live `nomic-embed-text:latest` embeddings on target Windows 11 / 8 GB hardware remain `PENDING_LOCAL_VERIFICATION`. Deterministic fallback without Ollama is `CLOUD_VERIFIED`. MockTransport coverage does not claim live Ollama inference.

---

## 1. Executive Summary

MISSION-14 extends local-first matching with input fingerprints, automatic stale detection, batch recalculation of stale and newly discovered jobs, advanced `/matches` filtering/sorting/pagination, and deterministic evidence-backed recommendations. Compatibility scores remain explainable and keep the explicit disclaimer **Compatibility score, not a hiring probability or guarantee.** JOBN never invents missing skills or inflates experience. When Ollama is absent, scoring stays fully deterministic. Optional embeddings continue to use `nomic-embed-text:latest`, `LOCAL_MODEL_LOCK`, `keep_alive: 0`, and `auto_pull: false`.

---

## 2. Delivered Scope

### Staleness detection and batch recalculation

- Alembic `0008` adds `preferences_content_hash` and `input_fingerprint` on `job_matches`.
- Match fingerprints cover confirmed profile/evidence text, stored preferences, job representation, and algorithm version.
- Listing annotates each latest match as `stale` when profile facts, evidence, preferences, or job content change.
- `GET /api/v1/profiles/{profile_id}/matches/overview` reports `stale_count`, `new_count`, and current counts.
- `POST /api/v1/profiles/{profile_id}/matches/recalculate` recomputes only stale and unmatched open jobs, up to the existing batch limit of 100.
- `/matches` shows stale/new counts and a 1-click **Recalcular coincidencias obsoletas/nuevas** control.

### Filtering, sorting, and pagination

- `GET /api/v1/profiles/{profile_id}/matches` accepts `min_score` (alias of `minimum_score`), `eligibility`, `source`, `remote`, `location`, `stale_only`, `q`, and `sort` (`score_desc`, `coverage_desc`, `newest`).
- `limit`/`offset` return `{items,total,limit,offset,has_more}`.
- Unpaginated callers still receive a JSON list.
- `/matches` adds filters, sort, and previous/next pagination.

### Evidence-backed recommendations

- Each match includes structured recommendations: verified strengths, exact unverified gaps, hard-constraint blockers, and concrete next steps.
- Overview includes a concise top-opportunities summary for current eligible matches.
- Gap copy states that JOBN will never invent a missing skill; the user may review profile evidence only if they genuinely have the skill.
- Blocked matches recommend skipping or correcting preference/job data rather than fabricating eligibility.

---

## 3. Security Guardrails

- `X-JOBN-Session` remains required; unauthenticated matching routes return `401`.
- Locked SQLCipher storage returns `423`.
- Optional embeddings stay loopback-only, sequential on `LOCAL_MODEL_LOCK`, unloaded with `keep_alive: 0`, and never auto-pulled.
- Recommendations restate confirmed match evidence only (`invented_skills` is always empty).
- The honesty disclaimer is preserved in engine explanations, list payloads, overview, and `/matches`.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`566 passed, 7 skipped, 2 warnings`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`10/10`) |
| `next build` standalone | PASS (`9/9`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`9/9`, `Static export audit passed`) |
| Extension typecheck / build / tests | PASS (`7/7`) |
| `cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml` | PASS (`4 passed`) |

Covered automated cases include profile/preference/confirmed-fact staleness, batch recalculation of stale and new jobs, deterministic fallback without Ollama, `LOCAL_MODEL_LOCK` / `keep_alive: 0` / no auto-pull, filters/sorting/pagination with legacy list compatibility, recommendation honesty, `401` without session, and `423` on locked storage.

---

## 5. Pending Local Verification

- On Windows 11, change confirmed profile skills or preferences and confirm `/matches` marks existing results stale.
- Recalculate stale/new matches with Ollama absent and confirm deterministic scores plus unknown semantic evidence.
- Opt in to local `nomic-embed-text:latest`, recalculate, and confirm sequential embeddings plus empty `/api/ps` after unload.
- Filter, sort, and paginate `/matches` with more than one page of local results.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
