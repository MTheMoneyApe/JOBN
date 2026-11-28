# MISSION-04 Report — Local AI Matching & Explainable Scoring

Date: 2026-11-28
Branch: feat/m04-ai-matching
Base: ba1770ea9d11b8b66b20c545eab3b1c0052ff020
Implementation commit: 2c923f2 (feat(matching): add local explainable job matching)
Agent/model: Codex — GPT-5
Algorithm: m04-v1
Status: **PARTIAL / BLOCKED ON PROTECTED INTEGRATION**

## Implemented additively

- Alembic 0004 with encrypted model, profile/job embedding, requirement analysis and
  match tables. The legacy vectors table is untouched.
- Deterministic canonical representations and SHA-256 content hashes.
- Candidate representation excludes name/email/phone and reads only confirmed facts.
- Deterministic requirement extraction with exact evidence lines and explicit years.
- Exact 35/35/20/10 scoring, available/unknown states, normalized score and independent
  evidence coverage.
- Evidence-backed skill matches/gaps; deterministic experience and preference scoring.
- Separate PASS/FAIL/UNKNOWN hard constraints and eligible/blocked/needs_review state.
- Firecrawl provenance preservation and closed-job exclusion.
- Loopback-only Ollama /api/embed client using input, truncate, dynamic response
  dimensions and keep_alive 0.
- Optional loopback Qwen structured extraction with untrusted-description delimiters,
  Pydantic validation and exact-excerpt verification.
- One M04 local-model lock shared by embeddings and Qwen.
- Bounded batches (100), encrypted cache and selective content/model invalidation.
- Additive, tested APIRouter for status, refresh, list and detail.

The score says explicitly that it is compatibility, not a hiring probability or
guarantee. No action occurs at the reference threshold of 75.

## Focused verification

    Ruff: All checks passed!
    M04 focused: 25 passed, 1 warning in 2.47s

Coverage includes exact arithmetic, full/partial/missing skills, experience
above/below/unknown, normalized score and coverage, preference match/conflict,
hard-block/unknown states, prompt injection, PII and fact-state exclusion, provenance,
closed jobs, invalid vectors, corrupted BLOB, invalidation, encrypted cascades,
rollback, router contract and sequential local models.

The migration test upgrades a real SQLCipher connection from 0003 to 0004 after
inserting M01/M02/M03 data. Profile, job and legacy vector BLOB survive; the exact
legacy vectors DDL is unchanged. Ordinary SQLite still cannot read the database.

## Real local-model status

- Official Ollama embedding documentation was checked on 2026-11-28.
- Cloud probe to 127.0.0.1:11434/api/tags returned no connection (HTTP 000); Ollama CLI
  is absent.
- Real nomic-embed-text:latest: **PENDING_LOCAL_VERIFICATION**.
- Real Qwen extraction: **PENDING_LOCAL_VERIFICATION**.
- Real unload/residency on 8 GB hardware: **PENDING_LOCAL_VERIFICATION**.
- Synthetic transports test contracts but are not claimed as live evidence.

## Regression result and protected blocker

Merged M03 baseline before changes:

    41 passed, 2 skipped, 1 warning in 6.41s
    scripts/verify.sh exit 0

With 0004, frontend typecheck/lint/build and Ruff pass. Python executable tests pass, but
the full suite exits 1 because protected tests hard-code revision 0003:

    1 failed, 54 passed, 2 skipped, 1 warning, 11 errors in 8.36s

Exact protected files:

1. apps/api/tests/test_storage.py
   - Minimal change: expected Alembic head 0003 to 0004 and add new table names.
2. apps/api/tests/test_job_repository.py
   - Minimal change: shared fixture expected head 0003 to 0004.

These tests are protected by PROJECT_CONTEXT and were not edited. No application
behavior change is required.

## Protected API/UI integration blockers

1. Protected local API assembly: apps/api/jobn_api/main.py.
   An APIRouter cannot become reachable without registration and the existing
   session/unlocked-storage dependencies. Minimal conceptual change: instantiate the
   additive repository/service with existing storage/settings and include the router
   using require_storage. Protect with auth, locked-storage and OpenAPI regression tests.

2. Protected frontend: apps/web/app/jobs/page.tsx and navigation in app/page.tsx.
   A real matching workspace cannot call an unregistered backend. After API
   authorization, add a separate page and one navigation link with build/smoke tests.

No protected component was modified.

## Acceptance status

| Area | Status |
|---|---|
| M03 merge state corrected | PASS |
| Local deterministic matching core | PASS |
| Pending/rejected facts and PII exclusion | PASS |
| Additive SQLCipher 0004 / legacy vectors unchanged | PASS |
| Embedding cache and invalidation | PASS |
| Semantic/skills/experience/preferences math | PASS |
| Hard constraints and evidence coverage | PASS |
| Prompt-injection isolation | PASS |
| Reduced mode without Qwen | PASS |
| Real Ollama embedding/Qwen | PENDING_LOCAL_VERIFICATION |
| Protected test expectation updates | BLOCKED |
| Router registration | BLOCKED |
| Matching frontend | BLOCKED |
| Full verification exit 0 | BLOCKED |
| Windows 11 / 8 GB behavior | PENDING_LOCAL_VERIFICATION |

MISSION-05 tailoring/application behavior was not implemented.
