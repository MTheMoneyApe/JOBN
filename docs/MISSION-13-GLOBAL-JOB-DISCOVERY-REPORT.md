# MISSION-13 — Global Job Discovery Report

- **Mission:** `M13` — Global Job Discovery
- **Date:** `2026-12-25`
- **Branch:** `cursor/m13-global-job-discovery-7fd5` (branched from `develop`)
- **Implementation commit:** `84d8734a3eab99955e7f88c7b3eeec850ca0e6dd`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, production Next.js builds, extension tests, and Tauri `cargo test`. Live Superteam synchronization remains `PENDING_CREDENTIAL_VERIFICATION` because no authorized `JOBN_SUPERTEAM_API_KEY` is present. Physical Windows 11 `/jobs` checks remain `PENDING_LOCAL_VERIFICATION`.

---

## 1. Executive Summary

MISSION-13 extends local-first job discovery with sanitized RSS/Atom feeds, an explicit Superteam opt-in in `/jobs`, per-source scheduled sync that stays off by default, and paginated/filterable job listing. Feed URLs are treated as untrusted: XML with DTDs or entities is rejected, HTML is stripped to text, and loopback/private/link-local/metadata destinations are blocked. Scheduled sync never runs unless the user enables it for a source, and it skips cleanly when SQLCipher storage is locked.

---

## 2. Delivered Scope

### RSS / Atom adapter (`apps/api/`)

- `RssAtomAdapter` parses RSS 2.0 and Atom feeds into normalized jobs.
- XXE-safe parsing: payloads containing `<!DOCTYPE` or `<!ENTITY` are rejected before parse; `lxml` is configured with `resolve_entities=False`, `no_network=True`, and `load_dtd=False`.
- Response size limit (`2 MiB`), timeout (`15s`), and bounded redirects.
- SSRF checks reject non-HTTP(S) URLs, credentials in URLs, loopback, private, link-local, metadata, and hostnames that resolve to non-global addresses. Redirect targets are re-validated.
- Titles, descriptions, and categories are sanitized to plain text. Intra-feed duplicates are dropped by canonical URL/GUID and content hash.
- Sources `rss` and `atom` are registered beside Greenhouse, Lever, Ashby, and Superteam.

### Superteam UI (`/jobs`)

- Superteam is an explicit opt-in Web3 source in the provider selector.
- `GET /api/v1/job-providers` reports whether `JOBN_SUPERTEAM_API_KEY` is configured and never returns the secret.
- Unconfigured Superteam sync fails with a credential error and does not invent listings.

### Opt-in scheduled sync

- Alembic `0007` adds `sync_interval_minutes` (default `0`), `last_scheduled_sync_at`, `last_scheduled_status`, and `last_scheduled_error` on `job_sources`.
- In-process scheduler ticks only sources with a user-enabled interval.
- Enabling a schedule requires `X-JOBN-Confirm: enable-scheduled-sync`.
- Locked SQLCipher storage causes a clean skip with no error recorded as a source failure.
- Manual sync remains available at any time; interval `0` turns scheduling off.

### Pagination and filtering

- `GET /api/v1/jobs` without `limit`/`offset` still returns a JSON list (legacy callers/tests).
- With `limit` and/or `offset`, the API returns `{items, total, limit, offset, has_more}`.
- Existing filters (`text`, `source`, `location`, `workplace_type`, and the other M03 filters) apply to both shapes.
- `/jobs` uses page size 20, previous/next controls, and source/text/location/remote filters.

---

## 3. Security Guardrails

- `X-JOBN-Session` remains required on job discovery routes; unauthenticated requests return `401`.
- Feed content is untrusted data. `/jobs` continues to render descriptions through `formatJobDescription` with zero `dangerouslySetInnerHTML`.
- Secrets stay out of source configuration, provider status, logs, and frontend bundles.
- No unsolicited background network activity: scheduled sync is opt-in per source and disabled by default.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`557 passed, 7 skipped, 2 warnings`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`10/10`) |
| `next build` standalone | PASS (`9/9`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`9/9`, `Static export audit passed`) |
| Extension typecheck / build / tests | PASS (`7/7`) |
| `cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml` | PASS (`4 passed`) |

Covered automated cases include RSS and Atom parsing, malformed XML/XXE rejection, SSRF private-IP rejection, XSS/untrusted content sanitization, Superteam opt-in and unconfigured state, scheduled sync off-by-default / opt-in / locked-storage skip, pagination and filters, and `401` without session.

---

## 5. Pending Local Verification

- Add a real public RSS/Atom feed on Windows 11, sync it, and confirm sanitized listings plus official links.
- Confirm Superteam UI guidance when `JOBN_SUPERTEAM_API_KEY` is absent, and live Superteam sync only with an authorized key.
- Enable a per-source schedule, lock SQLCipher, confirm the scheduler skips, unlock, and confirm a later tick can sync.
- Page through more than one page of local jobs and apply source/text/remote filters.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
