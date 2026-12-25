# MISSION-18 — Email Integration (IMAP/SMTP/OAuth HITL) & Live Voice/Comms Report

- **Mission:** `M18` — Email & Voice Integration
- **Date:** `2026-12-25`
- **Branch:** `cursor/m18-email-voice-comms-2312` (branched from `develop`)
- **Implementation commit:** `7ff40d77d5c75aa810678dd78d0eafa902cc5b21`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, mocked IMAP/SMTP/OAuth and ElevenLabs/Vonage transports, and production Next.js builds. Physical Windows 11 `/communications` checks plus live IMAP/SMTP/OAuth and live ElevenLabs/Vonage BYOK remain `PENDING_LOCAL_VERIFICATION`. JOBN never auto-sends email, SMS, or outbound calls.

---

## 1. Executive Summary

MISSION-18 adds a local-first `/communications` workspace. Email accounts, OAuth tokens, inbound recruiter messages, HITL drafts, optional BYOK ElevenLabs/Vonage configs, and voice-prep sessions live encrypted in SQLCipher on loopback. Outbound mail requires a draft and an explicit user confirmation. Voice and SMS remain prep-only in this workspace: unconfigured providers fall back to deterministic offline text, and the one-time license does not include unlimited cloud voice or communications.

---

## 2. Delivered Scope

### Encrypted persistence (`0011`)

- Alembic `0011` adds `email_accounts`, `email_messages`, `email_drafts`, `comms_provider_configs`, and `voice_sessions`.
- Account rows store IMAP/SMTP/OAuth configuration. API responses return masked secrets only.
- Drafts use `draft` / `approved` / `sent` / `failed` / `canceled` and may link to an M16 `application_id`.
- `upgrade()` and `downgrade()` are reversible for this additive revision.

### HITL email

- TLS is mandatory for IMAP and SMTP. Host validation rejects loopback, private, and metadata destinations.
- Inbound sync is manual and opt-in (`explicit_sync=true`). Sync never sends mail.
- Subjects, bodies, and headers are untrusted data. HTML is reduced to plain text.
- Application-link suggestions do not mutate application state. Linking is an explicit user action.
- `approve-and-send` requires `explicit_confirmation=true`. Missing confirmation returns `400`. Sending a canceled or already-sent draft returns `409`.

### Optional BYOK voice/comms

- ElevenLabs and Vonage keys are user-supplied, stored in SQLCipher, and masked in API/UI.
- Status checks report `not_configured`, `configured`, or `error`.
- Interview-prep and TTS sessions use ElevenLabs only after explicit authorization and otherwise keep a text transcript.
- Vonage sessions prepare voice/SMS alert text and do not place calls or send SMS.

### `/communications` workspace

- Navigation entry **Comunicaciones**.
- Account add/delete, masked secrets, SQLCipher badge, sanitized inbox, HITL outbox with a two-step send confirmation, and optional BYOK voice/comms panels.
- Text is rendered as React text nodes. No `dangerouslySetInnerHTML`.

---

## 3. Security Guardrails

- All communications routes require `X-JOBN-Session` and unlocked SQLCipher (`401` / `423`).
- Account and provider deletes require `X-JOBN-Confirm`.
- Secrets are never returned in plaintext and are omitted from logs.
- Pytest uses fake transports and `MockTransport`; it does not make live paid provider calls.
- `submission_mode` remains `manual_only`.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`600 passed, 7 skipped, 2 warnings`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`11/11`) |
| `next build` standalone | PASS (`11/11`, includes `/communications`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`11/11`, `communications/index.html` present) |

Covered automated cases include Alembic `0010` → `0011` upgrade and reversible downgrade, secret masking, TLS/host rejection, HITL send enforcement, mocked IMAP/SMTP/OAuth2 and ElevenLabs/Vonage flows, prompt-injection sanitization, and offline fallback.

---

## 5. Pending Local Verification

- On Windows 11, open `/communications` and complete the HITL email checklist with a test mailbox.
- Confirm live IMAP/SMTP or OAuth sync and a confirmed send.
- Configure optional ElevenLabs and Vonage BYOK keys, inspect status, and run an interview-prep session.
- Confirm offline text fallback when keys are absent.
- Lock/unlock SQLCipher and confirm accounts, messages, drafts, and sessions persist.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
