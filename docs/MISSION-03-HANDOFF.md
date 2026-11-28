# MISSION-03 Handoff — Live Job Discovery & Firecrawl

## Active continuation checkpoint (uncommitted)

After commit `b50602d`, continuation added but has **not yet committed or integrated**:

- optional settings and `.env.example` names for Firecrawl and Superteam credentials;
- `apps/api/jobn_api/job_repository.py` with source CRUD, secret-key rejection in generic configuration, sync-run records, transactional ingestion, conservative source-ID/canonical-URL deduplication, disappearance-to-closed reconciliation, filters and job retrieval;
- repository code has passed Ruff formatting/check;
- focused migration/adapter regression currently reports `5 passed in 1.37s`.

This repository layer still needs dedicated tests and its ingestion SQL must be exercised before being trusted. It is not connected to `main.py`; no Firecrawl/Superteam adapter, orchestration, API or UI has been added yet. Inspect `git diff` first and do not claim this active checkpoint as verified functionality.

## Resume here

This is an intentional checkpoint for another implementation agent. Read, in order:

1. `AGENTS.md`
2. `docs/PROJECT_CONTEXT.md`
3. `docs/missions/MISSION-03.md`
4. this file

Do not reconstruct M01/M02 from chat. Do not start M04.

## Git state at checkpoint

- Repository: `MTheMoneyApe/JOBN`
- Branch: `feat/m03-live-job-discovery`
- Base: `c6e001285d33eb2eec2a62f6184b2100badc38e8` (`origin/main`, merged M02)
- Intended checkpoint commit: `chore(mission-03): checkpoint discovery foundation`
- M03 PR: not opened
- M02 PR #1: merged into `main`

## Verified baseline

Before M03 changes, `UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/verify.sh` passed:

- frontend typecheck, ESLint and Next.js build: PASS;
- Ruff: PASS;
- Python: `20 passed, 2 skipped, 1 warning in 3.07s`;
- Cargo check, Anchor 0.32.1 and `anchor build`: PASS;
- only the already documented Starlette deprecation and Anchor cfg warnings appeared.

## Implemented in this checkpoint

- Durable exact mission specification: `docs/missions/MISSION-03.md`.
- Alembic `0003` with encrypted-storage tables:
  - `job_sources`;
  - `jobs`;
  - `job_source_refs`;
  - `job_sync_runs`.
- Validated source/job/request/response schemas in `job_models.py`.
- Explicit adapter interface and initial deterministic adapters in `job_adapters.py`:
  - Greenhouse public Job Board API;
  - Lever public Postings API;
  - Ashby public Job Postings API.
- Plain-text HTML sanitization that suppresses script/style/iframe/object content.
- HTTP(S)-only canonical URL handling, payload hashing and deterministic workplace classification.
- Bounded adapter result count (500) and explicit timeout/network/HTTP 429 error types.
- Synthetic Greenhouse normalization, HTML safety and canonical URL tests.
- Storage migration test updated to require Alembic head `0003` and M03 tables.

Checkpoint verification after these changes:

```text
Ruff: All checks passed!
Python: 22 passed, 2 skipped, 1 warning in 3.77s
```

## Deliberately not implemented yet

- No job repository/persistence or deterministic deduplication service.
- No source CRUD, sync, discover, filter or sync-run API routes.
- No Firecrawl client or real Firecrawl request.
- No Superteam adapter or credential-state reporting.
- No live Greenhouse, Lever or Ashby verification request.
- No disappearance/closed-job freshness reconciliation.
- No Jobs frontend workspace.
- No M03 report, final context version 3, implementation commit, push or PR.
- No matching, embeddings, compatibility score, tailoring or M04 behavior.

Therefore MISSION-03 status is **PARTIAL / NOT ACCEPTED**. Do not describe any external adapter as live-verified.

## Required next implementation sequence

1. Inspect the checkpoint diff and preserve all M01/M02 protected contracts.
2. Add repository operations for source CRUD, jobs, source refs, sync runs and filters.
3. Implement canonical deduplication conservatively: source+external ID first, then exact canonical application/job URL; never title similarity alone.
4. Implement sync orchestration with limited concurrency, bounded retry/backoff, partial-failure isolation and closed/disappeared reconciliation.
5. Add Firecrawl v2 through current official documentation. Its request schema must contain only explicit public search fields; never read or serialize profile/resume/fact data.
6. Add Superteam Agent API support gated by an environment key. Never auto-register and never fake success.
7. Extend `/api/v1` with authenticated, unlocked-storage routes from the mission specification and validate OpenAPI.
8. Use the mandatory modern-web-guidance skill before implementing the Jobs UI.
9. Run real read-only ATS requests and Firecrawl Search where network/key permit; record endpoints, HTTP result and bounded counts, never full payloads or secrets.
10. Add all required unit/security/integration tests, full `scripts/verify.sh`, `git diff --check`, M03 report and PROJECT_CONTEXT version 3.
11. Commit with `feat(discovery): add live job sources and Firecrawl`, push, open the specified PR, and do not merge it.

## Security invariants for continuation

- SQLCipher only; never persist jobs in plaintext SQLite.
- Firecrawl may receive only user-entered public discovery terms/location/remote preference/public URLs.
- Never send name, email, phone, CV, CV text, facts, profile, notes, application data, database content or encryption material externally.
- External HTML and descriptions are untrusted content and must never execute.
- Secrets belong only in environment/config-specific secret fields, never generic JSON or Git.
- One source failure must not erase or block successful results from other sources.

## Files changed at checkpoint

- Added `docs/missions/MISSION-03.md`.
- Added `docs/MISSION-03-HANDOFF.md`.
- Added `apps/api/migrations/versions/0003_job_discovery.py`.
- Added `apps/api/jobn_api/job_models.py`.
- Added `apps/api/jobn_api/job_adapters.py`.
- Added `apps/api/tests/test_job_adapters.py`.
- Modified `apps/api/tests/test_storage.py` only to verify revision `0003` and new tables.
- Modified `docs/PROJECT_CONTEXT.md` only for this in-progress checkpoint.
