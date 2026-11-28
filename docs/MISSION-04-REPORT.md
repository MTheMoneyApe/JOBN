# MISSION-04 Report — Local AI Matching & Explainable Scoring

Date: 2026-11-28
Branch: feat/m04-ai-matching
Base: ba1770ea9d11b8b66b20c545eab3b1c0052ff020
Implementation commit: 2c923f2 (feat(matching): add local explainable job matching)
Integration commit: c96e933 (feat(matching): integrate local matching workspace)
Pull request: [#3](https://github.com/MTheMoneyApe/JOBN/pull/3) — open, not merged
Agent/model: Codex — GPT-5
Algorithm: m04-v1
Status: **CLOUD PASS / LOCAL MODEL AND TARGET HARDWARE VERIFICATION PENDING**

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

## Integration completed under explicit authorization

- Registered the additive matching router in the existing FastAPI assembly using the
  existing `require_storage` dependency.
- Instantiated the matching repository/service against the existing SQLCipher storage
  and configured the loopback-only embedding client from the existing Ollama URL.
- Added the separate `/matches` workspace and minimal navigation links without changing
  global CSS or existing page behavior.
- Updated only the protected `0003` migration expectations to `0004` and added the M04
  tables to the existing schema assertion. No assertion was removed or weakened.

Protected files modified under the exact authorization supplied for this continuation:

- `apps/api/jobn_api/main.py`
- `apps/api/tests/test_storage.py`
- `apps/api/tests/test_job_repository.py`
- `apps/web/app/page.tsx`
- `apps/web/app/jobs/page.tsx`

## Verification

    Ruff: All checks passed!
    Integration-focused: 40 passed, 1 warning in 7.42s
    Full Python suite: 67 passed, 2 skipped, 1 warning in 9.92s
    scripts/verify.sh: exit 0
    git diff --check: PASS

Coverage includes exact arithmetic, full/partial/missing skills, experience
above/below/unknown, normalized score and coverage, preference match/conflict,
hard-block/unknown states, prompt injection, PII and fact-state exclusion, provenance,
closed jobs, invalid vectors, corrupted BLOB, invalidation, encrypted cascades,
rollback, router contract and sequential local models.

The migration test upgrades a real SQLCipher connection from 0003 to 0004 after
inserting M01/M02/M03 data. Profile, job and legacy vector BLOB survive; the exact
legacy vectors DDL is unchanged. Ordinary SQLite still cannot read the database.

Frontend typecheck, ESLint and the production build pass. The production build includes
`/matches` (2.78 kB, 108 kB first load). Cargo check, Anchor 0.32.1 and Anchor build pass
with the existing upstream cfg warnings.

The real-process smoke returned HTTP 200 for `/health`, authenticated matching status,
profiles, jobs, job sources, profile matches, `/`, `/jobs` and `/matches`. Authentication,
locked storage (423), matching OpenAPI paths and unchanged legacy routes have dedicated
regression coverage.

## Real local-model status

- Official Ollama embedding documentation was checked on 2026-11-28.
- The final process smoke found a loopback Ollama service and the status endpoint found
  installed `nomic-embed-text:latest`; `/api/ps` was empty afterward.
- No live M04 embedding inference or live Qwen requirement extraction was executed in
  this continuation, so neither synthetic transports nor model discovery are reported
  as real inference evidence.
- Real nomic-embed-text:latest: **PENDING_LOCAL_VERIFICATION**.
- Real Qwen extraction: **PENDING_LOCAL_VERIFICATION**.
- Real unload/residency on 8 GB hardware: **PENDING_LOCAL_VERIFICATION**.
- Synthetic transports test contracts but are not claimed as live evidence.

## Regression result

Merged M03 baseline before changes:

    41 passed, 2 skipped, 1 warning in 6.41s
    scripts/verify.sh exit 0

After the explicitly authorized expectation updates and wiring, the complete M01–M04
verifier exits 0. Existing profile, resume, fact, job-discovery, SQLCipher and Anchor
behavior remains covered and passing. No protected component outside the five exact
authorized files was modified.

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
| Real Ollama embedding/Qwen inference | PENDING_LOCAL_VERIFICATION |
| Protected test expectation updates | PASS — explicitly authorized |
| Router registration and security | PASS — explicitly authorized |
| Matching frontend | PASS |
| Full verification exit 0 | PASS |
| Windows 11 / 8 GB behavior | PENDING_LOCAL_VERIFICATION |

MISSION-05 tailoring/application behavior was not implemented.
