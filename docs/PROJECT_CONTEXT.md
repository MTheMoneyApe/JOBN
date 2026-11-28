# JOBN — Project Context

## Context Metadata

- Project: JOBN
- Repository: MTheMoneyApe/JOBN
- Last updated: 2026-11-28
- Current mission: MISSION-03 — Live Job Discovery & Firecrawl (CLOUD IMPLEMENTED)
- Current branch: `feat/m03-live-job-discovery`
- Current implementation commit: `d73c699` (`feat(discovery): add live job sources and Firecrawl`)
- Context version: 3
- Previous context version: 2.1
- Last updated by: Codex — GPT-5
- Model/agent: Codex — GPT-5

## Product

Local-first AI career agent for conventional employment, Web3 and freelance work. Basic profile, resume and preference management requires no wallet, payment, external account or cloud AI service.

## Architecture

- IMPLEMENTED: accessible responsive Next.js App Router onboarding connected to the local API.
- IMPLEMENTED: FastAPI/Pydantic API bound to `127.0.0.1`, restricted CORS, trusted local hosts and ephemeral session header.
- IMPLEMENTED: SQLCipher database with scrypt-derived key, Alembic revisions `0001`/`0002`, foreign keys and transactional repositories.
- IMPLEMENTED: encrypted professional profiles, preferences, original resumes, extracted text, skills and traceable facts with pending/confirmed/rejected review.
- IMPLEMENTED: in-memory PDF/DOCX validation and parsing, SHA-256 duplicate detection, compressed-document defenses and upload body limits.
- IMPLEMENTED: deterministic extraction plus optional local Ollama structured extraction, exclusive request sequencing and model unload.
- IMPLEMENTED: encrypted BLOB vector fallback with NumPy cosine similarity.
- IMPLEMENTED: existing Rust/Anchor localnet workspace; no new Solana functionality and no deployment.
- IMPLEMENTED: encrypted M03 job repository, Greenhouse/Lever/Ashby/Superteam/Firecrawl adapters, bounded sync orchestration, authenticated discovery API and accessible Jobs workspace.

## Repository Map

- `apps/web`: local onboarding plus job discovery/filter/source-health workspace.
- `apps/api/jobn_api`: API, schemas, repositories, public-source adapters/orchestration, parsing, extraction, storage and Ollama client.
- `apps/api/migrations`: SQLCipher-compatible Alembic revisions.
- `apps/api/tests`: backend, storage, security, parsing, extraction and real Ollama opt-in tests.
- `programs/license-registry`: protected MISSION-01 Anchor program.
- `packages/contracts`, `packages/solana-sdk`, `services/commerce`: existing mission boundaries; unchanged by MISSION-02.
- `scripts`: protected start, stop and full verification lifecycle.
- `docs`: canonical context and mission evidence.

## Implemented Missions

- MISSION-01 — Foundation: PASS; branch `main`; final commit `ee74cc4`; PR not recorded. Monorepo, SQLCipher, local Ollama, frontend/API and Anchor foundation verified in Cloud. Windows behavior remains pending locally.
- MISSION-02 — Profile, Resume & Encrypted Storage: implemented and Cloud-verified; implementation commit `dccb9ee`; PR [#1](https://github.com/MTheMoneyApe/JOBN/pull/1) was merged as `c6e0012`. Windows 11/WSL2 and target 8 GB hardware remain pending local verification.
- MISSION-03 — Live Job Discovery & Firecrawl: Cloud-implemented and verified on `feat/m03-live-job-discovery`; real Greenhouse, Lever, Ashby and keyless Firecrawl requests passed. Superteam is `PENDING_CREDENTIAL_VERIFICATION`; PR [#2](https://github.com/MTheMoneyApe/JOBN/pull/2) is open and unmerged.

## Working Components — PROTECTED

- Encrypted storage and migrations
  - Files: `apps/api/jobn_api/storage.py`, `apps/api/migrations`, `apps/api/tests/test_storage.py`.
  - Stable interface: SQLCipher only; scrypt-derived 256-bit key; manual lock/unlock; active foreign keys; Alembic head `0003` on the checkpoint branch; encrypted BLOB vectors.
  - Evidence: ordinary `sqlite3` rejects the file; migration/restart tests pass.
- Professional identity repository
  - Files: `apps/api/jobn_api/models.py`, `repository.py`, revisions `0001`/`0002`.
  - Stable interface: UUID public IDs, UTC timestamps, transactional CRUD, cascading profile deletion, traceable facts and explicit review states.
  - Evidence: synthetic end-to-end API flow and validation tests pass.
- Resume ingestion
  - Files: `apps/api/jobn_api/resume_parser.py`, upload middleware in `main.py`.
  - Stable interface: genuine PDF/DOCX by magic/content, configurable 10 MB default, originals and extracted text stored only inside SQLCipher, no PII temporary files.
  - Evidence: real generated PDF/DOCX imports plus corrupt, extension, oversize, traversal, macro and compression-bomb tests pass.
- Ollama sequential extraction
  - Files: `apps/api/jobn_api/ollama.py`, `extraction.py`, related tests.
  - Stable interface: loopback HTTP, one exclusive extraction unit, JSON mode, evidence validation, pending-only facts, `keep_alive: 0`, explicit unload.
  - Evidence: real Qwen3 extraction passed; `/api/ps` returned `{"models":[]}`; concurrent probe observed maximum one inference.
- Local API security
  - File: `apps/api/jobn_api/main.py`.
  - Stable interface: legacy MISSION-01 routes preserved; `/api/v1` PII routes require `X-JOBN-Session` and unlocked storage; destructive routes require explicit confirmation.
  - Evidence: unauthorized, locked-storage, untrusted-origin and TrustedHost behavior covered; OpenAPI schema validated.
- Frontend onboarding
  - Files: `apps/web/app`.
  - Stable interface: real API only; explicit loading/error/success; profile, resume review, fact correction/review, preferences and privacy controls.
  - Evidence: typecheck, ESLint, production build and HTTP smoke pass.
- Live job discovery
  - Files: `job_models.py`, `job_adapters.py`, `job_repository.py`, `job_discovery.py`, Alembic `0003`, `/jobs`.
  - Stable interface: normalized encrypted jobs; deterministic source-ID/canonical-URL dedupe; active-reference freshness; orphan-free transactional source deletion; bounded concurrency/retries; explicit external search.
  - Evidence: real public ATS and Firecrawl requests, 20 focused adapter/service/repository tests, authenticated API tests and production UI build.
- Service lifecycle and Anchor workspace
  - Files: `scripts`, `Anchor.toml`, root `Cargo.toml`, `programs/license-registry`.
  - Stable interface: JOBN-managed loopback processes; Anchor 0.32.1; localnet only; no Mainnet deployment.
  - Evidence: start/stop smoke, Cargo check and `anchor build` pass.

## Stable Contracts

- `GET /health` returns `{"status":"ok"}`.
- `GET /api/session` returns an ephemeral local session token.
- `GET /api/status` requires `X-JOBN-Session` and preserves the MISSION-01 system-status schema.
- Storage controls: `GET /api/v1/storage/status`, `POST /api/v1/storage/lock`, `POST /api/v1/storage/unlock`.
- Profiles: `/api/v1/profiles`, `/api/v1/profiles/{profile_id}`, and `/export` with POST/GET/PATCH/DELETE as documented by OpenAPI.
- Preferences: GET/PUT `/api/v1/profiles/{profile_id}/preferences`.
- Resumes: import/list under profiles; get/delete/activate/extract under `/api/v1/resumes/{resume_id}`.
- Facts: list/create under profiles; patch/delete/confirm/reject under `/api/v1/facts/{fact_id}`.
- Deletes require `X-JOBN-Confirm` values `delete-profile`, `delete-resume` or `delete-fact`.
- Jobs: `/api/v1/job-sources`, `/sync`, `/api/v1/jobs/discover`, `/discover/firecrawl`, `/api/v1/jobs`, `/api/v1/jobs/{job_id}`, `/api/v1/job-sync-runs`.
- Firecrawl discovery additionally requires `X-JOBN-Confirm: external-search` and accepts only explicit public discovery fields.
- SQLCipher material and data live under ignored `.local/`; no plaintext database fallback exists.
- Ollama defaults to `http://127.0.0.1:11434`; assisted model is `qwen3:1.7b`; requests are sequential and unloaded.

## Database State

- Current Alembic revision: `0003` on the M03 checkpoint branch.
- Tables: existing M02 tables plus M03 `job_sources`, `jobs`, `job_source_refs`, `job_sync_runs`.
- Encryption: SQLCipher using a 256-bit key derived by scrypt (`N=32768`, `r=8`, `p=1`) from local random key material and salt.
- Invariants: foreign keys on; profile UUID unique; resume hash unique per profile; review-state check; dependent profile data cascades; deleted resume sources become null while source hash remains; deleting a job source removes only normalized jobs left with zero source references.

## Security Invariants

- API, web and Ollama bind to loopback in managed scripts; CORS accepts only the configured local web origin.
- PII routes require an in-memory session token and unlocked SQLCipher storage.
- Resume type is determined from actual content. Parsing is in memory; upload limits prevent disk spooling before rejection.
- DOCX archive counts, expansion, ratio, paths, macros and encryption are checked; documents, links, scripts and macros are never executed.
- Resume text is untrusted model data, never instructions. AI output requires Pydantic structure, exact evidence and user confirmation.
- Logs contain request metadata only, not request bodies, profile values, document text, secrets or tokens.
- No Mainnet action, cloud sync or commercial AI integration exists.
- External job descriptions are sanitized untrusted text. Firecrawl never receives profile, CV, facts, database content or encryption material.

## Verified Commands

```bash
UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/verify.sh
UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/start.sh
RUN_OLLAMA_INTEGRATION=1 OLLAMA_URL=http://127.0.0.1:11434 UV_CACHE_DIR=/tmp/jobn-uv-cache \
  uv run --project apps/api pytest -c apps/api/pyproject.toml apps/api/tests/test_ollama.py -q
RUN_OLLAMA_INTEGRATION=1 OLLAMA_URL=http://127.0.0.1:11434 UV_CACHE_DIR=/tmp/jobn-uv-cache \
  uv run --project apps/api pytest -c apps/api/pyproject.toml \
  apps/api/tests/test_extraction.py::test_live_local_ollama_structured_extraction_and_unload -q
curl http://127.0.0.1:11434/api/ps
./scripts/stop.sh
```

## Verification Status

| Area | Status | Evidence |
|---|---|---|
| Frontend typecheck/lint/build | PASS | Next.js production build; `/jobs` 3.46 kB, 109 kB first load |
| Python lint/tests | PASS | Ruff PASS; `41 passed, 2 skipped, 1 warning in 6.26s` |
| SQLCipher/migrations/restart | PASS | Alembic `0003`; ordinary SQLite rejection; real job CRUD/reconciliation/source-deletion rollback |
| Live Greenhouse/Lever/Ashby | PASS | 500/4/500 normalized from public read-only endpoints |
| Firecrawl v2 Search | PASS | keyless HTTP 200; 3 normalized; exact privacy-boundary test |
| Superteam Agent API | PENDING_CREDENTIAL_VERIFICATION | authorized key absent; no fake request or registration |
| PDF and DOCX ingestion | PASS | Real generated documents accepted; malicious/corrupt inputs rejected |
| Synthetic complete API flow | PASS | profile → documents → facts → preferences → lock/unlock → export → cascade delete |
| Real Ollama MISSION-02 extraction | PASS | `1 passed in 12.14s`; Qwen3 Q4_K_M; `/api/ps` empty |
| MISSION-01 Ollama regression | PASS | `1 passed in 23.37s`; two gathered calls use exclusive generation lock |
| OpenAPI | PASS | Schema generated; M02 request bodies/routes present |
| Anchor/SBF/IDL regression | PASS | Cargo check, Anchor 0.32.1 and `anchor build` PASS |
| Windows 11/WSL2 lifecycle and SQLCipher | PENDING_LOCAL_VERIFICATION | Cloud cannot establish Windows filesystem/runtime behavior |
| Target 8 GB RAM Ollama memory release | PENDING_LOCAL_VERIFICATION | Cloud hardware differs from Intel i5/8 GB target |
| Manual keyboard/screen-reader UI pass | PENDING_LOCAL_VERIFICATION | Interactive desktop control unavailable in this chat |

## Known Issues

- Anchor macros emit known upstream `unexpected cfg` warnings; Cargo/Anchor builds pass.
- FastAPI TestClient emits one upstream Starlette/httpx deprecation warning; tests pass.
- The current UI edits the core profile fields directly; all extended profile fields are supported by the validated API schema, while richer repeated-item editors can be added only in a later authorized refinement.
- Firecrawl keyless availability is service-controlled; `JOBN_FIRECRAWL_API_KEY` remains supported when required.

## Pending Local Verification

- Run start/stop, SQLCipher persistence/permissions and deletion flow in Windows 11 + WSL2.
- Confirm Qwen3 inference speed, peak memory and empty `ollama ps` on the target 8 GB laptop.
- Perform keyboard-only, mobile-device and screen-reader usability checks.

## Current Mission Boundary

MISSION-03 Cloud implementation is complete. Superteam and Windows items retain explicit pending statuses. Matching, embeddings, scores, tailoring and applications remain prohibited and were not implemented.

## Next Mission

Review the unmerged MISSION-03 pull request and complete pending authorized/local verification. Do not begin MISSION-04 without a new validated mission.
