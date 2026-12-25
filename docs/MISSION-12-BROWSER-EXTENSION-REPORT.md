# MISSION-12 — Browser Extension (Manifest V3 HITL) Report

- **Mission:** `M12` — Browser Extension (Manifest V3 HITL)
- **Date:** `2026-12-25`
- **Branch:** `cursor/m12-browser-extension-9de1` (branched from `develop`)
- **Implementation commit:** `7b10985a145911ea17686339f0f807e7c1757f1e`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, production Next.js builds, extension unit tests, and Tauri `cargo test`. Manual unpacked-extension loading and live LinkedIn/Indeed/Wellfound/Greenhouse/Lever/Ashby portal checks in Chrome/Edge/Brave on Windows 11 remain `PENDING_LOCAL_VERIFICATION`.

---

## 1. Executive Summary

MISSION-12 adds a Manifest V3 browser extension that talks only to the loopback JOBN API. Job capture and form assist run only after an explicit user click. The user previews and edits captured jobs before they are stored in SQLCipher. Form assist can copy or fill a single field only after confirmation. JOBN never auto-submits, never clicks Apply/Submit, never logs in, never bypasses CAPTCHA/MFA, and never scrapes in the background.

---

## 2. Delivered Scope

### Extension (`apps/extension/`)

- Manifest V3 (`activeTab`, `scripting`, `storage`; host permissions limited to `http://127.0.0.1/*` and `http://localhost/*`).
- No declared content scripts: the content script is injected only after a popup click (`chrome.scripting.executeScript`).
- Popup UX for loopback connection status, optional desktop session token, job preview/edit, and per-field copy or confirmed fill.
- Session tokens live in `chrome.storage.session`. Only the non-secret loopback base URL is stored in `chrome.storage.local`.
- Webpage text is treated as untrusted: extraction uses `textContent` / JSON-LD parsing, popup rendering uses `textContent`, and sources are audited for `innerHTML`.

### Backend (`apps/api/`)

- `POST /api/v1/jobs/capture` — session + unlocked storage; sanitizes untrusted text; validates http/https URLs; deduplicates by canonical URL; persists `provenance_state=browser_user_captured`.
- `GET /api/v1/extension/applications` — lists locally approved / opened-externally packages.
- `POST /api/v1/extension/form-assist` — returns field suggestions from an approved package; `auto_submit` is always `false`; sponsorship, legal, salary, and other sensitive labels are `manual_only` with no suggested value.
- CORS allows `chrome-extension://` IDs matching `[a-p]{32}` while keeping explicit web/Tauri origins and rejecting employer-page origins.
- Desktop origin middleware accepts the same extension origins so a configured loopback sidecar can be used with a pasted session token (`/api/session` remains disabled in desktop mode).

---

## 3. Security Guardrails

- Strict HITL: zero auto-submit, zero Submit/Apply clicks, zero auto-login, zero CAPTCHA/MFA bypass, zero background scraping.
- Loopback-only API base URLs (`127.0.0.1` / `localhost`, `http` only).
- Untrusted job descriptions and form labels are sanitized before persistence or matching.
- Sensitive/manual-only questions are never auto-filled by the extension.
- No CVs, passphrases, or profile payloads in `chrome.storage` or `localStorage`.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`542 passed, 7 skipped, 1 warning`) |
| `apps/api/tests/test_job_capture.py` + `test_extension_assist.py` | PASS (`11 passed`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`10/10`) |
| `next build` standalone | PASS (`9/9`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`9/9`, `Static export audit passed`) |
| Extension `tsc --noEmit` / build / `node --test` | PASS (`7/7`) |
| `cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml` | PASS (`4 passed`) |

Covered automated cases include capture sanitization and XSS stripping, URL validation, deduplicated persistence, `401` without session, `423` locked storage, extra-field rejection, form-assist manual-only gating, submit-control exclusion, loopback URL validation, MV3 permission audit, and Chrome extension CORS.

---

## 5. Pending Local Verification

- Load the unpacked extension (`apps/extension/dist`) in Chrome, Edge, and Brave on Windows 11.
- Capture a live job posting, preview/edit, and save it into local JOBN.
- Open an application form, inspect fields, copy/fill one confirmed field, and confirm Submit is never clicked by JOBN.
- Confirm the popup reports a stopped API and locked SQLCipher storage.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
