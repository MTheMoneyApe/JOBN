# MISSION-03 Report — Live Job Discovery & Firecrawl

Date: 2026-11-28  
Branch: `feat/m03-live-job-discovery`  
Base: `c6e001285d33eb2eec2a62f6184b2100badc38e8`  
Implementation commit: `d73c699`  
Pull request: [#2](https://github.com/MTheMoneyApe/JOBN/pull/2) — open, not merged  
Agent/model: Codex — GPT-5  
Status: **PASS in Cloud with explicitly pending local/credential checks**

## Delivered

- SQLCipher/Alembic `0003` job sources, normalized jobs, multi-source references and observable sync runs.
- Deterministic source-ID then exact-canonical-URL deduplication; no title-only merge.
- Active source-reference reconciliation, closed/disappeared history and reappearance reopening.
- Greenhouse, global/EU Lever and Ashby public adapters with bounded results, sanitization, timeouts, three bounded attempts, exponential backoff, explicit 429 errors and JOBN user-agent.
- Credential-gated Superteam Agent API adapter. It never registers an agent automatically.
- Firecrawl v2 Search adapter using only explicit query, location, remote choice and limit.
- Authenticated/unlocked `/api/v1` source, sync, discovery, job filter/detail and sync-run routes.
- Jobs workspace with source health, local filters, provenance, original/apply links, explicit Firecrawl disclosure and visible failures.
- Transactional source deletion removes normalized jobs only when their final provenance
  reference is removed; shared multi-source jobs remain until their last source is deleted.

## Real read-only evidence

Executed from Cloud on 2026-11-28. Full third-party payloads and secret values were not recorded.

| Source | Endpoint/source | HTTP | Observed and normalized | Status |
|---|---|---:|---:|---|
| Greenhouse | public Job Board API, board `anthropic` | 200 | 500 (bounded) | PASS |
| Lever | public Postings API, site `binance` | 200 | 4 | PASS |
| Ashby | public Job Posting API, board `openai` | 200 | 500 (bounded) | PASS |
| Firecrawl | `POST https://api.firecrawl.dev/v2/search`, keyless, limit 3 | 200 | 3 | PASS |
| Superteam | `/api/agents/listings/live` | not called | 0 | PENDING_CREDENTIAL_VERIFICATION |

The first live Lever attempt exposed a real millisecond-Unix timestamp validation bug.
The adapter now converts numeric timestamps to UTC ISO-8601, a regression test covers it,
and the repeated live request normalized all four observed listings.

## Privacy and security evidence

- Firecrawl request unit test asserts the exact outbound JSON and absence of `email`, `phone`, `resume`, `profile` and a sample name.
- UI requires a user-submitted form and warns that public search fields leave the device.
- API additionally requires `X-JOBN-Confirm: external-search`, local session authentication and unlocked SQLCipher.
- Generic source configuration rejects keys containing key/secret/token; credentials come only from environment settings.
- External HTML is converted to plain text while script/style/iframe/object content is suppressed.
- No secret or personal test data was committed.

## Literal verification results

`UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/verify.sh` exited `0`:

```text
Frontend typecheck: PASS
ESLint: PASS
Next.js 15.5.9 production build: PASS
Routes: /, /_not-found, /jobs
Ruff: All checks passed!
Python: 41 passed, 2 skipped, 1 warning in 6.26s
Cargo check: PASS
anchor-cli 0.32.1
Anchor build/test: PASS
```

The one Python warning is the existing Starlette TestClient/httpx deprecation. Anchor
emits the existing upstream `unexpected cfg` warnings; commands exit successfully.
`git diff --check` passed.

Real process smoke after `scripts/start.sh`:

```text
GET /health                         200 {"status":"ok"}
GET /api/v1/jobs (local session)   200 []
GET http://127.0.0.1:3000/jobs     200
```

`scripts/stop.sh` then stopped the JOBN-managed processes.

Focused real SQLCipher repository result:

```text
11 passed in 2.74s
```

It covers source CRUD, sync runs, real insertion/update SQL, deterministic dedupe,
multi-source references, filters, zero-result disappearance, close/reopen behavior and
transaction rollback. It also covers single-source orphan removal, preservation of a
shared job after the first source deletion, final removal after the second deletion, and
rollback of the source/ref cascade when orphan cleanup fails. `PRAGMA foreign_key_check`
remains empty. The encrypted storage suite still proves ordinary SQLite cannot read the
database.

## Acceptance matrix

| Criterion | Status | Evidence |
|---|---|---|
| M01/M02 regressions | PASS | full verification exit 0 |
| Greenhouse/Lever/Ashby real public sources | PASS | live evidence table |
| Superteam honest credential state | PENDING_CREDENTIAL_VERIFICATION | adapter exists; key absent |
| Firecrawl real Search | PASS | keyless v2 search, HTTP 200, 3 normalized |
| Firecrawl optional/privacy boundary | PASS | direct adapters independent; exact payload test |
| Normalization/dedupe/provenance/freshness | PASS | focused tests and SQLCipher operations |
| Partial source failure isolation | PASS | bounded-concurrency service test |
| Local filters and original links | PASS | API tests and `/jobs` production build |
| Matching score absent | PASS | no matching/embedding/compatibility behavior added |
| Windows 11/WSL2 lifecycle | PENDING_LOCAL_VERIFICATION | Cloud is Linux |
| Manual keyboard/screen-reader pass | PENDING_LOCAL_VERIFICATION | requires interactive local pass |

## Protected components

Modified only where integration required: `main.py`, Alembic `0003`, the existing web
shell/CSS and M03 files. M01/M02 storage derivation, profile/resume/fact repository,
resume parsing, Ollama sequencing, scripts and Anchor program were preserved and pass.

## Blockers and boundary

- Superteam live verification needs an authorized `JOBN_SUPERTEAM_API_KEY`.
- Windows/WSL2 and assistive-technology checks remain local verification items.
- No MISSION-04 matching, embeddings, scoring, tailoring or applications were implemented.
