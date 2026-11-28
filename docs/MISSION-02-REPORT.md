# MISSION-02 Report — Profile, Resume & Encrypted Storage

## Result

- Mission state: **IMPLEMENTED / CLOUD PASS / PENDING LOCAL WINDOWS VERIFICATION**
- Branch: `feat/m02-profile-resume`
- Base commit: `ee74cc49b9e1d65002b40fa151a780a6da523529`
- Final implementation commit: `dccb9ee` (`feat(profile): implement encrypted profiles and resume ingestion`)
- Pull Request: [#1 — MISSION-02 — Professional Profile, Resume Ingestion & Encrypted Storage](https://github.com/MTheMoneyApe/JOBN/pull/1), open and not merged
- Agent/model: Codex — GPT-5
- Context: `docs/PROJECT_CONTEXT.md` version 2
- MISSION-03 functionality: **none implemented**

MISSION-02 is not described as fully verified on the target laptop. Cloud-verifiable acceptance criteria pass; Windows 11/WSL2, physical 8 GB memory behavior and manual assistive-technology checks remain `PENDING_LOCAL_VERIFICATION`.

## MISSION-01 verification before changes

The branch was created from verified `origin/main`/`ee74cc4`. Before functional changes:

```text
UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/verify.sh
Frontend typecheck/lint/build: PASS
Ruff: PASS
Python: 2 passed, 1 skipped
Cargo check: PASS
anchor-cli 0.32.1
anchor build: PASS (known upstream cfg warnings)
```

The verified SQLCipher, Ollama, API/status, frontend, lifecycle and Anchor components were registered as PROTECTED in context version 1 before implementation.

## Implementation

### Identity and privacy

- Pydantic schemas cover all required profile and preference fields, UUID public IDs and validated URLs/email.
- Transactional repository provides profile/preferences/resume/fact CRUD, activation, export and cascade deletion.
- Facts retain source resume, excerpt, locator, content hash, method and review state. AI/manual facts start `pending`; only explicit confirm routes produce `confirmed`.
- Deletes require explicit per-resource confirmation headers. Export warns that JSON contains plaintext PII.
- Manual storage lock/unlock returns HTTP 423 for protected routes while locked.

### Encrypted storage and migrations

- The MISSION-01 SQLCipher/scrypt contract remains intact; no plaintext SQLite fallback exists.
- Alembic revision `0001` adopts/preserves the foundation schema and revision `0002` adds M02 tables and indexes.
- SQLAlchemy uses the already unlocked SQLCipher connection and relinquishes its wrapper without closing the owned connection.
- Original documents and extracted text are BLOB/TEXT values inside the encrypted database.
- Foreign keys and transactional cascade behavior are enabled and tested.

### Resume ingestion

- Actual PDF/DOCX content is detected by magic bytes, independent of the filename extension.
- PDF parsing uses strict pypdf mode, page/text limits and explicit no-text status.
- DOCX parsing limits archive count, expanded bytes, compression ratio and text size; rejects traversal, macros, encrypted archives and malformed packages.
- SHA-256 detects duplicate resumes per profile.
- Upload body middleware rejects oversized bodies before multipart parsing can spill PII to a temporary file; accepted documents remain memory-spooled.
- Files and extracted content are never executed, followed or sent externally.

### Extraction

- Deterministic email extraction and manual facts work without Ollama.
- Optional Qwen3 extraction uses local structured JSON mode, disables model thinking output, validates with Pydantic and rejects facts without exact source evidence.
- Resume content is delimited as untrusted data and explicitly cannot supply instructions.
- A single extraction lock covers availability, inference and unload, complementing the protected MISSION-01 generation lock.
- Text and available-memory safety limits prevent unsuitable local inference.
- Installed model evidence: `qwen3:1.7b` is 2.0B Q4_K_M; `nomic-embed-text:latest` is 137M F16; both report Apache-2.0.

### Frontend

- Responsive Spanish onboarding uses real backend routes only.
- Includes real system/storage/Ollama/RAM state, profile create/edit, PDF/DOCX upload, extracted-text review, deterministic/Ollama extraction, fact JSON correction, confirm/reject/delete, full job-preference inputs, export, lock/unlock and deletion.
- Uses semantic forms, visible labels, native constraints, native progress, focus transfer between steps, polite/assertive status regions and mobile target sizing.
- Ollama absence is visible but does not disable manual or deterministic flows.

## Protected MISSION-01 components modified

| Component | Files | Technical reason | Compatibility and regression evidence |
|---|---|---|---|
| SQLCipher storage | `storage.py`, storage tests | Reproducible Alembic migrations and transactional M02 repository required an unlocked shared connection | SQLCipher/scrypt paths unchanged; ordinary SQLite rejection, foreign keys, vectors, restart and migration tests pass |
| Ollama client | `ollama.py`, Ollama tests | M02 requires structured JSON and disabled thinking output | Existing positional `infer(model, prompt)`, async lock and `keep_alive: 0` preserved; M1 live two-call regression passed |
| Local API/status | `main.py` | New authenticated CRUD, privacy and ingestion routes | `/health`, `/api/session`, `/api/status` schemas preserved; smoke and auth tests pass |
| Frontend foundation | `apps/web/app` | M02 explicitly requires onboarding and identity management | Real status remains visible; typecheck, lint, build and HTTP smoke pass |

No protected Anchor, lifecycle-script, package-boundary or Solana implementation file was changed.

## Dependencies added

Only required API packages were added:

- Alembic `>=1.14,<2` (resolved 1.20.1)
- email-validator `>=2.2,<3` (resolved 2.4.0)
- pypdf `>=5,<7` (resolved 6.21.4)
- python-docx `>=1.1,<2` (resolved 1.2.0)
- python-multipart `>=0.0.20,<1` (resolved 0.0.34)

SQLAlchemy, lxml and related packages are transitive. No frontend dependency was added.

## Files created

- `AGENTS.md`
- `apps/api/alembic.ini`
- `apps/api/jobn_api/extraction.py`
- `apps/api/jobn_api/models.py`
- `apps/api/jobn_api/repository.py`
- `apps/api/jobn_api/resume_parser.py`
- `apps/api/migrations/env.py`
- `apps/api/migrations/script.py.mako`
- `apps/api/migrations/versions/0001_foundation.py`
- `apps/api/migrations/versions/0002_profiles_resumes.py`
- `apps/api/tests/test_api.py`
- `apps/api/tests/test_extraction.py`
- `apps/api/tests/test_models.py`
- `apps/api/tests/test_resume_parser.py`
- `docs/MISSION-02-REPORT.md`
- `docs/PROJECT_CONTEXT.md`

## Files modified

- `.env.example`
- `README.md`
- `apps/api/jobn_api/config.py`
- `apps/api/jobn_api/main.py`
- `apps/api/jobn_api/ollama.py`
- `apps/api/jobn_api/storage.py`
- `apps/api/pyproject.toml`
- `apps/api/tests/test_storage.py`
- `apps/web/app/globals.css`
- `apps/web/app/layout.tsx`
- `apps/web/app/page.tsx`
- `uv.lock`

## Final verification evidence

### Full repository verifier

Command:

```bash
UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/verify.sh
```

Literal summaries:

```text
Frontend typecheck: PASS
Frontend lint: PASS
Next.js 15.5.9 production build: Compiled successfully
Route /: 6.46 kB; First Load JS 108 kB
Ruff: All checks passed!
Python: 20 passed, 2 skipped, 1 warning in 3.06s
Cargo: Finished dev profile
anchor-cli 0.32.1
Anchor: Finished release profile; Finished test profile
Exit code: 0
```

The Python warning is an upstream Starlette TestClient/httpx deprecation. Anchor emits previously known upstream `unexpected cfg` warnings. Neither is a test failure.

### Live Ollama regression and extraction

```text
MISSION-01 sequential live test: 1 passed in 23.37s
MISSION-02 structured extraction: 1 passed in 12.14s
GET /api/ps after inference: {"models":[]}
```

The structured extraction produced at least one source-supported, pending fact using the real local Qwen3 model.

### Smoke and OpenAPI

```text
GET http://127.0.0.1:8000/health -> {"status":"ok"}
GET http://127.0.0.1:3000 -> HTTP 200; rendered JOBN onboarding text
OpenAPI jq assertion for M02 paths/requestBody -> true
Ollama tags -> qwen3:1.7b Q4_K_M; nomic-embed-text:latest F16
```

Interactive shared-desktop control was unavailable. A headless Chromium screenshot attempt did not complete in the environment and is not counted as evidence.

### Security evidence

- Conventional `sqlite3` access raises `DatabaseError`.
- Alembic reports head `0002`; encrypted data survives lock/reopen.
- Synthetic integration flow verifies HTTP 401, HTTP 423, CORS denial, size-limit HTTP 413 and cascade deletion.
- API logs contain no occurrence of the synthetic email fixture.
- Diff scan found no common private-key or cloud-secret pattern.
- `git diff --check`: PASS.

## Test scope

Backend/security coverage includes profile create/edit/validation, unsafe URLs, preferences, real PDF/DOCX import, invalid magic, corruption, size limits, archive bomb ratio, traversal, macro rejection, duplicates, deterministic extraction, structured/invalid AI JSON, unsupported evidence rejection, injection boundaries, Ollama absence, sequential requests, unload, migrations, encryption, restart, auth, CORS, locked access, export and associated deletion.

Frontend verification includes TypeScript, ESLint, production build and served-page smoke. Manual keyboard, mobile hardware and screen-reader use remain pending locally.

## Acceptance matrix

| Criterion | Status | Evidence |
|---|---|---|
| Start without wallet | PASS | No wallet/account dependency or UI gate |
| Create profile manually | PASS | UI and authenticated API flow |
| Import real PDF | PASS | pypdf-generated valid PDF through API |
| Import real DOCX | PASS | python-docx-generated valid DOCX through API |
| Reject invalid documents | PASS | magic/corrupt/archive security tests |
| Detect duplicate resumes | PASS | SHA-256 conflict returns 409 |
| Encrypt original at rest | PASS | original BLOB inside SQLCipher; ordinary SQLite rejected |
| Review extracted data | PASS | UI text/fact review and API retrieval |
| Correct extracted data | PASS | PATCH returns edited fact to pending |
| Retain source traceability | PASS | resume/excerpt/locator/hash/method persisted |
| Never auto-confirm AI facts | PASS | extraction tests assert pending |
| Persist preferences | PASS | PUT/get/export integration evidence |
| Survive application restart | PASS | SQLCipher lock/new-instance reopen test |
| Locked storage prevents PII access | PASS | protected route returns 423 |
| Ordinary SQLite cannot read DB | PASS | explicit `DatabaseError` test |
| Manual mode works without Ollama | PASS | deterministic/manual tests do not call Ollama |
| Real Ollama extraction | PASS | real Qwen3 opt-in integration test |
| No concurrent model execution | PASS | extraction/generation locks; maximum active probe = 1 |
| Export profile | PASS | plaintext warning and complete JSON integration test |
| Delete JOBN-managed data | PASS | confirmations and profile cascade verified |
| PII absent from logs | PASS | no body logging; synthetic fixture absent from logs |
| Temporary files do not leak PII | PASS | bounded in-memory multipart spool and in-memory parsers |
| Cloud tests pass | PASS | full verifier exit 0 |
| Frontend builds | PASS | Next.js production build |
| Documentation accurate | PASS | README, report and context reflect commands above |
| AGENTS.md accurate | PASS | root map created from verified state |
| PROJECT_CONTEXT accurate | PASS | context version 2 |
| M01 components protected | PASS | inherited and modified tables documented |
| Context updated after M02 | PASS | current-state snapshot version 2 |

Acceptance count: **29 PASS, 0 FAIL, 0 BLOCKED**.

Additional platform verification: **3 PENDING_LOCAL_VERIFICATION** (Windows/WSL2 lifecycle and SQLCipher semantics; target 8 GB Ollama performance/memory release; manual keyboard/mobile/screen-reader usability).

## Remaining risks and blockers

- No code blocker remains for Cloud execution.
- Windows filesystem permission semantics and WSL2 lifecycle must be run on the target laptop.
- Cloud success does not establish acceptable inference latency or peak RAM on the Intel i5/8 GB target.
- Automated accessibility/build checks do not replace a keyboard and screen-reader pass.
- The UI exposes direct editing for core profile fields. The API already validates all extended profile structures; richer repeated work/education/project editors remain a future authorized refinement, not a hidden operational claim.

## Pull Request and mission boundary

The branch is pushed and PR [#1](https://github.com/MTheMoneyApe/JOBN/pull/1), titled **MISSION-02 — Professional Profile, Resume Ingestion & Encrypted Storage**, is open. It was not merged automatically. MISSION-03 was not started.
