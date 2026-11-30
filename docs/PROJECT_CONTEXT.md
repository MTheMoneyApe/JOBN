# JOBN — Project Context

## Context Metadata

- Project: JOBN
- Repository: MTheMoneyApe/JOBN
- Last updated: 2026-11-29
- Current mission: MISSION-07B — Vonage Voice Delivery — Checkpoints A–E PASS in Cloud on `feat/m07b-vonage-voice-delivery` (backend & frontend integrated, `59` OpenAPI paths, provisional `docs/MISSION-07B-REPORT.md` published; Vonage live call & ElevenLabs live synthesis remain `PENDING_EXTERNAL_VERIFICATION`; PR not opened yet)
- Current branch: `feat/m07b-vonage-voice-delivery`
- Current implementation commit: `dad1659c92528aa2f4e480400f69e130b613d15b` (Checkpoint D; Checkpoint E committed next on `feat/m07b-vonage-voice-delivery`)
- Context version: 18
- Previous context version: 17
- Last updated by: Antigravity
- Model/agent: Antigravity

## Product

Local-first AI career agent for conventional employment, Web3 and freelance work. Basic profile, resume and preference management requires no wallet, payment, external account or cloud AI service.

## Architecture

- IMPLEMENTED: accessible responsive Next.js App Router onboarding connected to the local API.
- IMPLEMENTED: FastAPI/Pydantic API bound to `127.0.0.1`, restricted CORS, trusted local hosts and ephemeral session header.
- IMPLEMENTED: SQLCipher database with scrypt-derived key, Alembic revisions through `0006` on `main`, foreign keys and transactional repositories.
- IMPLEMENTED: encrypted professional profiles, preferences, original resumes, extracted text, skills and traceable facts with pending/confirmed/rejected review.
- IMPLEMENTED: in-memory PDF/DOCX validation and parsing, SHA-256 duplicate detection, compressed-document defenses and upload body limits.
- IMPLEMENTED: deterministic extraction plus optional local Ollama structured extraction, exclusive request sequencing and model unload.
- IMPLEMENTED: encrypted BLOB vector fallback with NumPy cosine similarity.
- IMPLEMENTED: existing Rust/Anchor localnet workspace; no new Solana functionality and no deployment.
- IMPLEMENTED: encrypted M03 job repository, Greenhouse/Lever/Ashby/Superteam/Firecrawl adapters, bounded sync orchestration, authenticated discovery API and accessible Jobs workspace.
- IMPLEMENTED: deterministic explainable M04 matching core, SQLCipher embedding/match persistence, loopback-only local-model clients, authenticated API routes and the `/matches` workspace.
- IMPLEMENTED: encrypted M05 ATS document persistence (`0005`), deterministic evidence-backed resume & cover-letter generation/validation core, approval-gated in-memory UTF-8 TXT & single-column ATS-friendly DOCX export, optional loopback-only local Qwen (`qwen3:1.7b`) wording assistance sharing M04's `LOCAL_MODEL_LOCK` with automatic deterministic fallback, authenticated M05 FastAPI router registered in `main.py`, `/matches` document-preparation link, and `/documents` workspace (delete route, PDF export, external AI, application submission, and M06 intentionally excluded).
- IMPLEMENTED (MISSION-06 merged into `main` via PR [#5](https://github.com/MTheMoneyApe/JOBN/pull/5) at `0ffb83d697c4f8a6b5747df7fa3fa1b8b2ecb93e`): encrypted M06 Application Assistant persistence (`0006` — `applications`, `application_questions`, `application_answers`, `application_events`), `manual_only` submission invariant, approved/current M05 document & match/supersedes lineage integrity (with dedicated M05 canonical document hash compatibility helpers in `application_repository.py` preserving separate M06 packet hashes), closed-job rejection, conservative sensitive-question classification, DB-authoritative `confirmed_fact` & `approved_document` provenance verification, target URL safety validation, strict 8-state human-in-the-loop state machine, safe non-PII audit events, upstream staleness detection/invalidation/recovery, untrusted pasted-question deterministic parsing, strictly evidence-backed deterministic answer drafting, optional loopback-only local Qwen (`qwen3:1.7b`) wording assistance sharing `LOCAL_MODEL_LOCK` with automatic deterministic fallback, authenticated M06 FastAPI router (`application_router.py`, 16 `/api/v1` routes with `Cache-Control: no-store`, strict `extra="forbid"` DTOs, and sanitized error mapping) integrated into `main.py`, accessible `/applications` review workspace (`apps/web/app/applications/page.tsx`) plus minimal `Preparar candidatura` CTAs in `/matches` and `/documents`, and closure report (`docs/MISSION-06-REPORT.md`); real OpenAPI `54` paths & live `uvicorn` + Next.js E2E PASS; no automated submission.
- IMPLEMENTED (MISSION-07A merged into `main` via PR [#6](https://github.com/MTheMoneyApe/JOBN/pull/6) at `45ff764662c50ec55ed0bd4d4782aed4214f1a65`): deterministic evidence-backed multilingual (`en`/`es`/`zh`) voice briefing transcript builder (`voice_briefing.py`) for `match` and `application` workflows, optional asynchronous ElevenLabs TTS client (`elevenlabs_client.py`, `httpx`-only, trusted `https://api.elevenlabs.io` allowlist, zero retries, bounded in-memory MP3 streaming), strictly read-only shared `VoiceBriefingService` (`voice_briefing_service.py`) with SHA-256 reviewed-digest consent binding, process-local duplicate suppression & bounded concurrency (`max_concurrent_syntheses=2`), and graceful transcript fallback, isolated FastAPI router (`voice_router.py`, 3 `/api/v1` routes with `Cache-Control: no-store`, `MAX_VOICE_REQUEST_BYTES=4096`, strict `extra="forbid"` DTOs, sanitized 422s) registered once in `main.py` with explicit opt-in default-disabled configuration (`JOBN_ELEVENLABS_ENABLED=false`, `SecretStr` `ELEVENLABS_API_KEY`, `JOBN_ELEVENLABS_VOICE_ID`, `JOBN_ELEVENLABS_MODEL_ID=eleven_multilingual_v2`, no URL override), shared accessible frontend `VoiceBriefingPanel` (`apps/web/app/_components/voice-briefing-panel.tsx`) integrated into `/matches` cards and selected `/applications` detail, and report (`docs/MISSION-07-REPORT.md`); ElevenLabs live synthesis remains `PENDING_EXTERNAL_VERIFICATION`.
- IMPLEMENTED (MISSION-07B Checkpoints A–E PASS in Cloud on `feat/m07b-vonage-voice-delivery`; final external verification deferred): deterministic phone delivery contract (`voice_delivery.py`: strict E.164 validation, `en->en-US`/`es->es-ES`/`zh->zh-CN` mapping, strict `1500`-char Vonage `talk` limit with zero silent truncation, inline single-action `talk`-only NCCO), optional asynchronous Vonage Voice API client (`vonage_client.py`, `httpx` + `pyjwt[crypto]` RS256 short-lived JWT, fixed `https://api.nexmo.com/v1/calls` endpoint with no URL override/redirects/retries, bounded timeouts, sanitized responses), strictly read-only `VoiceDeliveryService` (`voice_delivery_service.py`) reusing M07A's `VoiceBriefingService` & canonical SHA-256 digest (never reading `profile.phone`, never persisting phone numbers, hashed process-local duplicate/concurrency guards), isolated FastAPI router (`voice_delivery_router.py`, 2 `/api/v1` routes with `Cache-Control: no-store`, `MAX_VOICE_DELIVERY_REQUEST_BYTES=4096`, sanitized 422s) registered once in `main.py` (`59` total OpenAPI paths) with opt-in default-disabled configuration (`JOBN_VONAGE_ENABLED=false`, `VONAGE_APPLICATION_ID`, `SecretStr` `VONAGE_PRIVATE_KEY`, `VONAGE_VIRTUAL_NUMBER`), frontend `Llamada al teléfono` controls inside existing `VoiceBriefingPanel` (manual E.164 input never prefilled/persisted, local `Preparar llamada` preview first, explicit unchecked consent reset on any target/language/digest/phone change, provider disclosure, truthful `Vonage aceptó la solicitud de llamada.` acceptance copy, non-error provider-disabled fallback, zero `globals.css`/`matches`/`applications` edits), and provisional `docs/MISSION-07B-REPORT.md`; no SMS, WhatsApp, IVR, recording, STT, inbound calls, or employer calling.

## Repository Map

- `apps/web`: local onboarding, job discovery/filter/source-health, explainable matching (`/matches`), ATS documents (`/documents`), human-in-the-loop application review (`/applications`), and shared explicit-consent voice playback & phone delivery panel (`app/_components/voice-briefing-panel.tsx`).
- `apps/api/jobn_api`: API, schemas, repositories, public-source adapters/orchestration, parsing, extraction, matching, ATS document generation/validation/export/assistance, M06 application persistence/validation/evidence/service/assisted/client/router (`application_models.py`, `application_validation.py`, `application_repository.py`, `application_evidence.py`, `application_service.py`, `application_assisted.py`, `local_application_client.py`, `application_router.py`), M07A voice briefings (`voice_briefing.py`, `elevenlabs_client.py`, `voice_briefing_service.py`, `voice_router.py`), M07B phone voice delivery (`voice_delivery.py`, `vonage_client.py`, `voice_delivery_service.py`, `voice_delivery_router.py`), storage and Ollama clients.
- `apps/api/migrations`: SQLCipher-compatible Alembic revisions (`0001`–`0006`).
- `apps/api/tests`: backend, storage, security, parsing, extraction, matching, ATS documents, M06 application tests, M07A voice briefing tests, M07B phone delivery tests (`test_voice_delivery.py`, `test_vonage_client.py`, `test_voice_delivery_router.py`, `test_voice_delivery_integration.py`), and real Ollama / opt-in external tests.
- `programs/license-registry`: protected MISSION-01 Anchor program.
- `packages/contracts`, `packages/solana-sdk`, `services/commerce`: existing mission boundaries; unchanged by MISSION-02.
- `scripts`: protected start, stop and full verification lifecycle.
- `docs`: canonical context and mission evidence (including `docs/MISSION-06-REPORT.md`, `docs/MISSION-07-REPORT.md`, `docs/MISSION-07B-REPORT.md`, `docs/missions/MISSION-07.md`, and `docs/missions/MISSION-07B.md`).

## Implemented Missions

- MISSION-01 — Foundation: PASS; branch `main`; final commit `ee74cc4`; PR not recorded. Monorepo, SQLCipher, local Ollama, frontend/API and Anchor foundation verified in Cloud. Windows behavior remains pending locally.
- MISSION-02 — Profile, Resume & Encrypted Storage: implemented and Cloud-verified; implementation commit `dccb9ee`; PR [#1](https://github.com/MTheMoneyApe/JOBN/pull/1) was merged as `c6e0012`. Windows 11/WSL2 and target 8 GB hardware remain pending local verification.
- MISSION-03 — Live Job Discovery & Firecrawl: merged through PR [#2](https://github.com/MTheMoneyApe/JOBN/pull/2) as `ba1770e`; real Greenhouse, Lever, Ashby and keyless Firecrawl requests passed. Superteam remains `PENDING_CREDENTIAL_VERIFICATION`.
- MISSION-04 — Local AI Matching & Explainable Scoring: merged through PR [#3](https://github.com/MTheMoneyApe/JOBN/pull/3) as `3cdd2a8`; Cloud implementation and integration pass. Full verifier and process smoke pass. Real local Ollama inference and target-laptop behavior remain `PENDING_LOCAL_VERIFICATION`.
- MISSION-05 — ATS Documents & Tailoring: merged through PR [#4](https://github.com/MTheMoneyApe/JOBN/pull/4) into `main` as squash commit `517458460c5fdf08b2870b53b11d75445e7bee6e`; persistence (`0005`), deterministic generation/validation, approval-gated TXT/DOCX export, optional local Qwen assistance with shared lock & deterministic fallback, `main.py` router registration, `/matches` entry, and `/documents` UI pass typecheck/lint/build, 210 Python tests, real OpenAPI, and live web+API E2E smoke. Live local Ollama `qwen3:1.7b` inference, Windows 11/WSL2, 8 GB RAM residency, and manual accessibility checks remain `PENDING_LOCAL_VERIFICATION`.
- MISSION-06 — Application Assistant (Human-in-the-loop): merged through PR [#5](https://github.com/MTheMoneyApe/JOBN/pull/5) into `main` as squash commit `0ffb83d697c4f8a6b5747df7fa3fa1b8b2ecb93e`; Checkpoints A–G PASS in Cloud (`270 passed, 4 skipped, 1 warning`, `pnpm typecheck/lint/build` PASS, real `main.app` OpenAPI `54` paths, live `uvicorn` + Next.js E2E PASS, `docs/MISSION-06-REPORT.md` published). Real local Ollama `qwen3:1.7b` inference, `/api/ps` unload, Windows 11/WSL2, 8 GB RAM residency, and manual keyboard/screen-reader accessibility checks remain `PENDING_LOCAL_VERIFICATION`.
- MISSION-07A — Evidence-Backed ElevenLabs Voice Briefings: merged through PR [#6](https://github.com/MTheMoneyApe/JOBN/pull/6) into `main` as squash commit `45ff764662c50ec55ed0bd4d4782aed4214f1a65`; Checkpoints A–F PASS in Cloud (`392 passed, 5 skipped, 1 warning`, `pnpm typecheck/lint/build` PASS, real `main.app` OpenAPI `57` paths on `main`, live `uvicorn` + Next.js E2E PASS, `docs/MISSION-07-REPORT.md` published). Live ElevenLabs synthesis remains `PENDING_EXTERNAL_VERIFICATION`; physical browser audio playback and manual keyboard/screen-reader review remain `PENDING_LOCAL_VERIFICATION`.

## Working Components — PROTECTED

- Encrypted storage and migrations
  - Files: `apps/api/jobn_api/storage.py`, `apps/api/migrations`, `apps/api/tests/test_storage.py`.
  - Stable interface: SQLCipher only; scrypt-derived 256-bit key; manual lock/unlock; active foreign keys; protected M01–M04 baseline ended at Alembic `0004`, M05 advanced to `0005`, and current `main` Alembic head after M06 merge is `0006`; encrypted BLOB vectors.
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
- M04 additive matching modules
  - Files: new `matching_*`, `embedding_client.py`, `local_ai_runtime.py`, `local_requirement_client.py`, Alembic `0004` and M04 tests/docs.
  - Stable interface: deterministic 35/35/20/10 compatibility scoring; separate evidence coverage and hard constraints; confirmed facts only; PII-free canonical representations; encrypted caches; closed-job exclusion; shared sequential local-model lock.
  - Evidence: 40 focused integration tests and the full 67-test Python suite pass, including SQLCipher migration, unchanged legacy vectors DDL, cache invalidation, scoring arithmetic, prompt isolation, authenticated/locked routing and OpenAPI contracts.
  - Explicitly authorized protected integration edits: `main.py`, `test_storage.py`, `test_job_repository.py`, `app/page.tsx` and `app/jobs/page.tsx`; their previous behavior was regression-tested.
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
- M04 routes are registered under `/api/v1/matching` and `/api/v1/profiles/{profile_id}/matches`; they reuse the existing local-session and unlocked-storage dependency.
- M07A voice briefing routes (merged into `main` via PR [#6](https://github.com/MTheMoneyApe/JOBN/pull/6)) are registered once in `main.py` (`POST /api/v1/profiles/{profile_id}/matches/{job_id}/voice-briefing`, `POST /api/v1/profiles/{profile_id}/applications/{application_id}/voice-briefing`, `POST /api/v1/profiles/{profile_id}/voice-briefings/synthesize`), reuse `require_storage`, return `Cache-Control: no-store`, and keep ElevenLabs strictly opt-in and disabled by default (`JOBN_ELEVENLABS_ENABLED=false`, `ELEVENLABS_API_KEY`, `JOBN_ELEVENLABS_VOICE_ID`, `JOBN_ELEVENLABS_MODEL_ID=eleven_multilingual_v2`, no URL override).
- M07B phone voice delivery routes on `feat/m07b-vonage-voice-delivery` are registered once in `main.py` (`POST /api/v1/profiles/{profile_id}/voice-deliveries/preview`, `POST /api/v1/profiles/{profile_id}/voice-deliveries/call`), reuse `require_storage`, return `Cache-Control: no-store`, enforce `MAX_VOICE_DELIVERY_REQUEST_BYTES=4096`, and keep Vonage strictly opt-in and disabled by default (`JOBN_VONAGE_ENABLED=false`, `VONAGE_APPLICATION_ID`, `SecretStr` `VONAGE_PRIVATE_KEY`, `VONAGE_VIRTUAL_NUMBER`, fixed `https://api.nexmo.com/v1/calls`, no URL override).

## Database State

- Current Alembic revision: `0006` on `main` (merged via MISSION-06 PR [#5](https://github.com/MTheMoneyApe/JOBN/pull/5) at `0ffb83d697c4f8a6b5747df7fa3fa1b8b2ecb93e`; unchanged by M07A and M07B Checkpoints A–E); `test_storage.py` and `test_application_storage.py` migration persistence and schema expectations pass.
- Tables: existing M02/M03/M04/M05 tables plus M06 `applications`, `application_questions`, `application_answers`, `application_events`.
- Encryption: SQLCipher using a 256-bit key derived by scrypt (`N=32768`, `r=8`, `p=1`) from local random key material and salt.
- Invariants: foreign keys on; profile UUID unique; resume hash unique per profile; review-state check; dependent profile/match/application data cascades; deleted resume sources become null while source hash remains; deleted M05 documents set M06 document FK to null (`ON DELETE SET NULL`) and trigger staleness; `applications.submission_mode = 'manual_only'` enforced by DB CHECK; `application_events` store safe metadata without PII answer bodies; deleting a job source removes only normalized jobs left with zero source references; legacy `vectors` remains unchanged.

## Security Invariants

- API, web and Ollama bind to loopback in managed scripts; CORS accepts only the configured local web origin.
- PII routes require an in-memory session token and unlocked SQLCipher storage.
- Resume type is determined from actual content. Parsing is in memory; upload limits prevent disk spooling before rejection.
- DOCX archive counts, expansion, ratio, paths, macros and encryption are checked; documents, links, scripts and macros are never executed.
- Resume text is untrusted model data, never instructions. AI output requires Pydantic structure, exact evidence and user confirmation.
- Logs contain request metadata only, not request bodies, profile values, document text, secrets or tokens.
- No Mainnet action, cloud sync or commercial AI integration exists.
- External job descriptions are sanitized untrusted text. Firecrawl never receives profile, CV, facts, database content or encryption material.
- M06 Application Assistant enforces `submission_mode = 'manual_only'` at schema, model, and validation layers; no automated submission exists; only approved/current M05 documents matching `(profile_id, job_id)` and `document_type` can be attached; closed jobs are rejected; sensitive questions cannot be downgraded; `approved`, `opened_external`, and `submitted` each require explicit human confirmation and fresh sources (`approved` means local packet review only; `opened_external` never implies `submitted`).
- M07A Voice Briefings (`voice_briefing.py`, `elevenlabs_client.py`, `voice_briefing_service.py`, `voice_router.py`, integrated in `config.py`/`main.py`, and frontend `apps/web/app/_components/voice-briefing-panel.tsx`) operate read-only on minimized, non-PII, non-sensitive summary metadata (`extra="forbid"`, `<= 2000` chars; never reading `application_questions.prompt` or raw `application_answers.answer_text`, zero DB writes). ElevenLabs is strictly opt-in and disabled by default (`JOBN_ELEVENLABS_ENABLED=false`), masks `ELEVENLABS_API_KEY` via `SecretStr`, degrades missing/invalid config to transcript-only mode without startup network calls, restricts outbound HTTPS strictly to `https://api.elevenlabs.io` (no URL override, no redirects, no automatic retries), requires `explicit_user_authorization=True` bound via server-recomputed SHA-256 `reviewed_transcript_digest`, enforces `Cache-Control: no-store` and `MAX_VOICE_REQUEST_BYTES=4096`, caps streamed MP3 audio in memory (zero disk writes), and never guarantees external anonymization, zero retention, or zero external processing by ElevenLabs. On the frontend, the browser communicates exclusively with `http://127.0.0.1:8000` (zero direct ElevenLabs calls, zero keys in bundle), stores zero transcripts/audio/consent/tokens in `localStorage`/`sessionStorage`/`IndexedDB`/cookies, keeps consent unchecked by default, plays audio only via manual `<audio controls preload="none">` from in-memory `Blob` Object URLs revoked on replace/reset/unmount (no `autoPlay`), and preserves the local transcript on fallback without displaying provider audio attribution. Limitations: duplicate suppression (`409`) and concurrency bounds (`max_concurrent_syntheses=2` -> `429`) are process-local per service instance; JSON base64 audio payloads add ~33% wire/memory overhead relative to raw MP3 bytes (bounded by `DEFAULT_MAX_AUDIO_BYTES = 5 MiB`).
- M07B Vonage Voice Delivery (`voice_delivery.py`, `vonage_client.py`, `voice_delivery_service.py`, `voice_delivery_router.py`, integrated in `config.py`/`main.py`, and frontend phone delivery controls in `apps/web/app/_components/voice-briefing-panel.tsx`) reuses M07A's read-only deterministic briefings & canonical SHA-256 digest (`0` DB writes, never reading `profile.phone`, never persisting user-entered phone numbers in SQLCipher, browser storage, logs, reports, or raw memory sets via SHA-256 hashing). Vonage is strictly opt-in and disabled by default (`JOBN_VONAGE_ENABLED=false`), masks `VONAGE_PRIVATE_KEY` via `SecretStr`, uses maintained `PyJWT` + `cryptography` RS256 short-lived JWTs (no manual crypto), fixes outbound HTTPS strictly to `https://api.nexmo.com/v1/calls` (no URL override, `follow_redirects=False`, zero automatic retries, bounded timeouts), sends strictly inline single-action `talk`-only NCCO (`<= 1500` chars with zero silent truncation; `422 phone_briefing_too_long`), enforces strict server-side E.164 (`\A\+[1-9][0-9]{6,14}\Z`, ASCII-only, no whitespace stripping so newline injection is rejected), requires `explicit_user_authorization=True` and fresh `reviewed_transcript_digest` (`409 stale_briefing_digest`), enforces `Cache-Control: no-store` and `MAX_VOICE_DELIVERY_REQUEST_BYTES=4096`, resets frontend consent on any target/language/transcript/digest/phone change, keeps frontend calls strictly on `http://127.0.0.1:8000` (`0` secrets/provider URLs in bundle), and degrades safely when unconfigured or failing.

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
| Frontend typecheck/lint/build | PASS | `pnpm typecheck`, `pnpm lint`, `pnpm build` PASS (Next.js 15.5.9 compiled in `6.7s`, 0 ESLint errors/warnings); `/applications` 11.7 kB (121 kB first load), `/documents` 5.38 kB (111 kB first load), `/matches` 2.96 kB (113 kB first load), `/jobs` 3.48 kB (109 kB first load), `/` 6.53 kB (112 kB first load) |
| Python lint/tests (M05 baseline on `main`) | PASS | Ruff PASS; `210 passed, 3 skipped, 1 warning in 154.23s` |
| SQLCipher/migrations/restart | PASS | Alembic `0006` on `main`; ordinary SQLite rejection; real M01–M06 migration/persistence/cascade coverage |
| Live Greenhouse/Lever/Ashby | PASS | 500/4/500 normalized from public read-only endpoints |
| Firecrawl v2 Search | PASS | keyless HTTP 200; 3 normalized; exact privacy-boundary test |
| Superteam Agent API | PENDING_CREDENTIAL_VERIFICATION | authorized key absent; no fake request or registration |
| PDF and DOCX ingestion | PASS | Real generated documents accepted; malicious/corrupt inputs rejected |
| Synthetic complete API flow | PASS | profile → documents → facts → preferences → lock/unlock → export → cascade delete |
| Real Ollama MISSION-02 extraction | PASS | `1 passed in 12.14s`; Qwen3 Q4_K_M; `/api/ps` empty |
| MISSION-01 Ollama regression | PASS | `1 passed in 23.37s`; two gathered calls use exclusive generation lock |
| OpenAPI | PASS | Real `main.app` OpenAPI generated (`59` total paths on `feat/m07b-vonage-voice-delivery`: `38` M01–M05 + `16` M06 + `3` M07A + `2` M07B without collision; `57` on `main`) |
| Anchor/SBF/IDL regression | PASS | Cargo check, Anchor 0.32.1 and `anchor build` PASS |
| Windows 11/WSL2 lifecycle and SQLCipher | PENDING_LOCAL_VERIFICATION | Cloud cannot establish Windows filesystem/runtime behavior |
| Target 8 GB RAM Ollama memory release | PENDING_LOCAL_VERIFICATION | Cloud hardware differs from Intel i5/8 GB target |
| Manual keyboard/screen-reader UI pass | PENDING_LOCAL_VERIFICATION | Interactive desktop control unavailable in this chat |
| M04 focused integration tests | PASS | Ruff PASS; `40 passed, 1 warning in 7.42s` |
| M04 SQLCipher `0003` → `0004` | PASS | M01/M02/M03 data and legacy vector BLOB survive; legacy DDL unchanged |
| M04 real Ollama embeddings/Qwen | PENDING_LOCAL_VERIFICATION | Final smoke discovered local model tags, but no live M04 inference was executed or claimed |
| M04 API/UI integration | PASS | Auth/423/OpenAPI regression tests and real-process HTTP smoke pass |
| M05 persistence & integrity tests | PASS | `test_document_storage.py`: 15 passed in 25.20s (lineage, fact integrity, rollback, whitelist) |
| M05 generation & validation tests | PASS | `test_document_generation.py`: 19 passed in 28.56s (determinism, validator, gaps, stability, atomicity, identity safety, wall-clock independence, strict evidence resolution) |
| M05 export tests (Checkpoint D) | PASS | `test_document_export.py`: 54 passed in 29.09s (UTF-8 TXT, ATS-friendly DOCX resume & cover letter, approval gate, stale/superseded rejection, filename safety, OOXML macro/embed/external-rel safety, exact byte SHA-256 metadata, in-memory behavior, failure atomicity, PDF/JSON unsupported rejection) |
| M05 assisted generation synthetic tests (Checkpoint E) | PASS | `test_document_assisted_generation.py`: 43 passed, 1 skipped in 34.06s (loopback-only URL, shared M04/M05 `LOCAL_MODEL_LOCK`, PII minimization, untrusted-job prompt isolation, strict JSON schema, evidence-ID resolution, 12 adversarial hallucination attacks, prompt injection neutralization, deterministic fallback, approval gate, TXT/DOCX export compatibility) |
| M05 isolated router tests (Checkpoint F.1) | PASS | `test_document_router.py`: 11 passed, 1 warning in 14.42s (all 7 routes auth/401/423, deterministic & assisted fallback/success contracts, prompt-injection fallback, staleness/approval 409 gates, match/supersede lineage 409 isolation, TXT/DOCX streaming, Content-Disposition & `Cache-Control: no-store`, unsupported 422, isolated OpenAPI contract) |
| M05 main.app integration & live HTTP smoke (Checkpoint F.2) | PASS | `test_document_api_integration.py` + M01–M04 API integration (`5 passed in 8.14s`); real `main.app` OpenAPI (`38` paths, `7` M05 paths); real loopback `uvicorn` HTTP smoke passed full M05 lifecycle |
| M05 frontend & E2E smoke (Checkpoint F.3) | PASS | `pnpm typecheck`, `pnpm lint`, `pnpm build` PASS; live Next.js production server (`/`, `/jobs`, `/matches`, `/documents` HTTP 200) + live `uvicorn` E2E smoke passed M02 profile → M03 ingest → M04 matching refresh → M05 generate (deterministic & `deterministic_fallback`) → diff → staleness → 409 pre-approval → approve → TXT (316 B) + DOCX (36832 B, reopened via `python-docx`) → 422 PDF / 405 DELETE |
| M05 real local Ollama Qwen assistance | PENDING_LOCAL_VERIFICATION | Local Ollama daemon unreachable in Cloud VM (`127.0.0.1:11434`); opt-in `RUN_OLLAMA_INTEGRATION=1` test implemented and skipped |
| M06 Checkpoint A closure (protected Alembic `0006` tests + full backend suite) | PASS | Commit `95ade59631f754f69c01d582e03e729f9f6c0f0e`: Ruff PASS; targeted storage/job/matching/document/application suite `47 passed in 60.67s`; full backend regression `220 passed, 3 skipped, 1 warning in 181.75s` (all 19 previous `0005` assertion items resolved) |
| M06 Checkpoint B deterministic packet & answer engine | PASS | Commit `4abf9b26d17bc267776e06d565adc2d493f2ce7b`: Ruff PASS; `test_application_storage.py` (10) + `test_application_service.py` (8): `18 passed in 25.87s`; full backend regression `228 passed, 3 skipped, 1 warning in 193.78s` |
| M06 Checkpoint C synthetic/mock Qwen assistance tests | PASS | Commit `1bbc14396f01210faad985e31fd229dce3cf0e59`: Ruff PASS; `test_application_assisted_generation.py`: `32 passed, 1 skipped in 37.52s`; M06 A+B+C suite: `50 passed, 1 skipped in 60.33s`; full backend regression: `260 passed, 4 skipped, 1 warning in 219.08s` |
| M06 Checkpoint D isolated API router | PASS | Commit `26106ea199b2631b34747a1b98e63765920f2d86`: Ruff PASS; `test_application_router.py`: `6 passed, 1 warning in 12.40s` (all 16 `/api/v1` routes auth/401/423, `Cache-Control: no-store`, strict `extra="forbid"` DTOs, sanitized error mapping, cross-application isolation, deterministic/assisted/fallback contracts, sensitive/explicit-confirmation/staleness/approval/opened/submitted/withdraw flows, zero DELETE/submit/employer HTTP, isolated OpenAPI contract, failure atomicity, M01–M05 immutability); M06 A+B+C+D suite: `56 passed, 1 skipped, 1 warning in 75.16s`; full backend regression: `266 passed, 4 skipped, 1 warning in 239.68s` |
| M06 Checkpoint E protected backend integration & M05→M06 hash bridge | PASS | Commit `2275420a807b1f785e678519db34b586706f1046`: Ruff PASS; `test_application_main_integration.py`: `4 passed, 1 warning in 7.40s` (`main.py` minimal `+8/-0` wiring, shared `storage`/`LOCAL_MODEL_LOCK`, real `main.app` OpenAPI `54` paths = `38` M01–M05 + `16` M06, exact parity between `ApplicationRepository` M05 document hash helpers and protected M05 `collect_candidate_evidence`/`collect_job_requirements`, real M02→M03→M05 generate/approve→M06 create `201` + offline fallback + lifecycle, real profile/job/M06-links staleness & cross-entity `409` rejections); M06 A+B+C+D+E suite: `60 passed, 1 skipped, 1 warning in 86.67s`; M01–M05 API regression (`test_api.py` + `test_document_api_integration.py`): `3 passed, 1 warning in 6.95s`; full backend regression: `270 passed, 4 skipped, 1 warning in 248.93s`; live loopback `uvicorn jobn_api.main:app` HTTP smoke PASS |
| M06 Checkpoint F frontend `/applications` & live E2E | PASS | Commit `0f3d905ae850b4fc25a09c28477c1a467c612e8b`: `pnpm typecheck`, `pnpm lint`, `pnpm build` PASS (`/applications` 11.6 kB / 117 kB first load, `/documents` 5.38 kB / 111 kB, `/matches` 2.89 kB / 108 kB; zero `globals.css` or `apps/api/**` edits); full backend regression `270 passed, 4 skipped, 1 warning in 265.67s`; real-process E2E (`uvicorn jobn_api.main:app` + live Next.js `next start`) PASS |
| M06 Checkpoint G final audit, report & PR closure | PASS | Full `origin/main...HEAD` diff audit (24 files including `docs/MISSION-06-REPORT.md`), zero scope creep, zero M01–M05 production edits, zero forbidden automation/PII logging; final Ruff PASS; final full backend regression `270 passed, 4 skipped, 1 warning in 245.99s`; final `pnpm typecheck`/`lint`/`build` PASS (`4.2s`); final real-process `uvicorn` + Next.js E2E PASS (`/` `/jobs` `/matches` `/documents` `/applications` HTTP 200, full M02→M06 lifecycle, `0` uvicorn error lines); `git diff --check` PASS; PR [#5](https://github.com/MTheMoneyApe/JOBN/pull/5) MERGED into `main` as squash commit `0ffb83d697c4f8a6b5747df7fa3fa1b8b2ecb93e` |
| M06 real local Ollama `qwen3:1.7b` assistance & `/api/ps` unload | PENDING_LOCAL_VERIFICATION | Opt-in `RUN_OLLAMA_INTEGRATION=1` test (`test_live_local_ollama_qwen_application_assistance_and_unload`) skipped by default in Cloud; MockTransport PASS does not claim real local Qwen inference or 8 GB RAM residency |
| M07A Checkpoints A–F (ElevenLabs Voice Briefings) | PASS | Merged into `main` via PR [#6](https://github.com/MTheMoneyApe/JOBN/pull/6) as squash commit `45ff764662c50ec55ed0bd4d4782aed4214f1a65`; Cloud implementation PASS (`392 passed, 5 skipped, 1 warning`, Ruff PASS, `pnpm typecheck`/`lint`/`build` PASS, live `uvicorn` + Next.js E2E PASS, `docs/MISSION-07-REPORT.md` published) |
| M07A live ElevenLabs external TTS synthesis | PENDING_EXTERNAL_VERIFICATION | Opt-in test `test_live_elevenlabs_tts_synthesis_opt_in` skipped (deferred until final combined external verification with real credentials) |
| M07B Checkpoint A deterministic phone delivery contract | PASS | Commit `48456363c09099c12f7cdc987834f97851c60637`: Ruff PASS; `test_voice_delivery.py`: `45 passed in 0.36s` (strict E.164, `en->en-US`/`es->es-ES`/`zh->zh-CN`, 1500-char limit without truncation, `talk`-only NCCO, zero network/SDK/filesystem imports) |
| M07B Checkpoint B optional Vonage Voice client (MockTransport) | PASS | Commit `dbc5e0d8bdebae7065ddd00182685e8d8b38536c`: added `pyjwt[crypto]>=2.9,<3` (`pyjwt==2.15.1`, `cryptography==50.0.2`); Ruff PASS; `test_voice_delivery.py` + `test_vonage_client.py`: `62 passed, 1 skipped in 1.80s` (RS256 JWT verified against public key, fixed `https://api.nexmo.com/v1/calls`, `to`/`from`/inline `talk` NCCO, 302/401/403/404/422/429/5xx/timeout/invalid JSON, secret masking) |
| M07B Checkpoint C isolated phone delivery service & router | PASS | Commit `d4de594179e8c8ba515a02e9dd5bacf08d427c76`: Ruff PASS; `test_voice_delivery.py` + `test_vonage_client.py` + `test_voice_delivery_router.py`: `68 passed, 1 skipped, 1 warning in 11.28s` (`preview` + `call` routes, 401/423/403/404/409 stale & duplicate/413/422 invalid phone & >1500/429 concurrency, provider fallback, zero DB writes, hashed in-flight keys) |
| M07B Checkpoint D production backend integration (`config.py` + `main.py`) | PASS | Commit `dad1659c92528aa2f4e480400f69e130b613d15b`: Ruff PASS; targeted `test_voice_delivery_integration.py` + `test_voice_integration.py`: `8 passed, 1 warning in 12.72s` (`59` exact OpenAPI paths = `38` M01–M05 + `16` M06 + `3` M07A + `2` M07B); real loopback `uvicorn` smoke (`JOBN_VONAGE_ENABLED=false`): `openapi=59`, `digest_parity=True`, `fallback=provider_unconfigured`, `app_unchanged=True`, `UVICORN_ERROR_LINES=0`; full backend regression `463 passed, 6 skipped, 1 warning in 301.91s` |
| M07B Checkpoint E frontend phone delivery controls & provisional report | PASS | Branch `feat/m07b-vonage-voice-delivery`: extended `apps/web/app/_components/voice-briefing-panel.tsx` (zero `globals.css`, `matches/page.tsx`, `applications/page.tsx`, or backend edits) and published provisional `docs/MISSION-07B-REPORT.md`; Ruff PASS; `pnpm typecheck`/`lint`/`build` PASS (Next.js 15.5.9 compiled in `6.7s`); source & `.next/static` audits `0` forbidden matches; real-process `uvicorn` + Next.js E2E smoke PASS (`/` `/jobs` `/matches` `/documents` `/applications` HTTP 200, `openapi=59`, `m07a_fallback=provider_unconfigured`, `m07b_fallback=provider_unconfigured`, `m07b_chars={'es': 268, 'en': 243, 'zh': 105}`, `app_before_eq_after=True`, `0` uvicorn error lines); full backend regression `463 passed, 6 skipped, 1 warning in 314.77s` |
| M07B live Vonage outbound voice call | PENDING_EXTERNAL_VERIFICATION | Opt-in test `test_live_vonage_voice_call_opt_in` skipped (deferred until final combined external verification with real credentials and user-provided test phone number) |

## Known Issues

- Anchor macros emit known upstream `unexpected cfg` warnings; Cargo/Anchor builds pass.
- FastAPI `0.165.0` / Starlette `1.10.0` `TestClient` emits one upstream `StarletteDeprecationWarning` (`Using 'httpx' with 'starlette.testclient' is deprecated; install 'httpx2' instead.`) because `apps/api/pyproject.toml` pins `httpx>=0.28,<1` (`0.29.0` installed); warning is intentionally left unsuppressed and tests pass.
- The current UI edits the core profile fields directly; all extended profile fields are supported by the validated API schema, while richer repeated-item editors can be added only in a later authorized refinement.
- Firecrawl keyless availability is service-controlled; `JOBN_FIRECRAWL_API_KEY` remains supported when required.
- M05 PDF export is intentionally unsupported (explicitly raises `UnsupportedExportFormatError`); only UTF-8 TXT and single-column ATS-friendly DOCX exports are implemented.
- M07A/M07B voice duplicate suppression (`409`) and concurrency caps (`max_concurrent_syntheses=2` / `max_concurrent_calls=2` -> `429`) are process-local per service instance; M07A JSON base64 audio delivery incurs ~33% encoding overhead over raw MP3 bytes (bounded by `5 MiB` raw audio cap).
- Existing protected `apps/web/app/globals.css` declares `:where(a, button, input, textarea):focus-visible` without listing `select` or `audio`; the M07A/M07B voice panel leaves `globals.css` untouched, so `<select>` and `<audio controls>` rely on browser-native focus indicators until a future authorized CSS refinement.

## Pending Local Verification

- Run start/stop, SQLCipher persistence/permissions and deletion flow in Windows 11 + WSL2.
- Confirm Qwen3 inference speed, peak memory and empty `ollama ps` on the target 8 GB laptop.
- Perform physical browser audio playback, phone reception, keyboard-only, mobile-device and screen-reader usability checks (including `/applications` and `/matches` + `/applications` voice briefing & phone delivery controls).
- Run real `nomic-embed-text` and optional Qwen matching, unload/residency and performance checks on the target laptop.
- Run live local `qwen3:1.7b` M05 assisted document generation (`RUN_OLLAMA_INTEGRATION=1`) and verify `/api/ps` model unload on a local machine with Ollama running.
- Run live local `qwen3:1.7b` M06 assisted application answer generation (`RUN_OLLAMA_INTEGRATION=1`) and verify `/api/ps` is empty after inference on an 8 GB RAM target laptop.
- Combined External Verification (`PENDING_EXTERNAL_VERIFICATION`, deferred to final phase): execute opt-in live ElevenLabs TTS synthesis (`test_live_elevenlabs_tts_synthesis_opt_in`) and opt-in live Vonage outbound call (`test_live_vonage_voice_call_opt_in`) only with explicit user permission, real credentials, and a user-provided test phone number.

## Current Mission Boundary

MISSION-04 (`3cdd2a8c6a3124c28c7f61a45d7a5b04aa318622`), MISSION-05 (`517458460c5fdf08b2870b53b11d75445e7bee6e`), MISSION-06 (PR [#5](https://github.com/MTheMoneyApe/JOBN/pull/5), `0ffb83d697c4f8a6b5747df7fa3fa1b8b2ecb93e`), and MISSION-07A (PR [#6](https://github.com/MTheMoneyApe/JOBN/pull/6), `45ff764662c50ec55ed0bd4d4782aed4214f1a65`) are merged into `main`. **MISSION-07B Checkpoints A–E are PASS in Cloud on branch `feat/m07b-vonage-voice-delivery` and PR [#7](https://github.com/MTheMoneyApe/JOBN/pull/7) is OPEN against `main`** (backend & frontend integrated with `59` exact OpenAPI paths, `pnpm typecheck`/`lint`/`build` PASS, `0` forbidden source/bundle matches, real-process `uvicorn` + Next.js E2E PASS with `app_before_eq_after=True`, Ruff PASS, `463 passed, 6 skipped, 1 warning`, provisional `docs/MISSION-07B-REPORT.md` published). Both **Vonage live call** and **ElevenLabs live synthesis** remain `PENDING_EXTERNAL_VERIFICATION` until the combined External Verification phase; physical audio playback, manual keyboard/screen-reader accessibility checks, real local `qwen3:1.7b` inference, `/api/ps` unload, Windows 11/WSL2, and 8 GB RAM residency remain `PENDING_LOCAL_VERIFICATION`. Automated external submission, employer calling, SMS/WhatsApp, IVR, and call recording are permanently excluded.

## Public Product Positioning

JOBN is a **local-first AI career agent** for job discovery, evidence-backed matching, tailored application preparation, human-reviewed application assistance, and optional voice briefings/phone delivery. The public product promise is **Discover → Match → Prepare → Review → Apply** with **JOBN does the heavy lifting. You make the decisions.**

Solana is an optional payment/licensing direction only; career data remains off-chain. The current Anchor `license-registry` is a scaffold and production SOL/USDC checkout/licensing is not claimed as complete.

## Next Mission

Complete the final combined External Verification phase only when real provider credentials and an explicitly supplied user test number are available: run live ElevenLabs synthesis and live Vonage outbound calling, update `docs/MISSION-07-REPORT.md` and `docs/MISSION-07B-REPORT.md`, refresh PR #7 with literal safe results, and merge only after those checks are reviewed.
