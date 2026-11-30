# MISSION-07B — Vonage Voice Delivery (Provisional Report: Checkpoints A–E)

## Status

- **Cloud implementation (Checkpoints A–E)**: `PASS`
- **Vonage live outbound call**: `PENDING_EXTERNAL_VERIFICATION`
- **ElevenLabs live synthesis (M07A)**: `PENDING_EXTERNAL_VERIFICATION`
- **Local manual accessibility / physical audio / hardware verification**: `PENDING_LOCAL_VERIFICATION`
- **Branch**: `feat/m07b-vonage-voice-delivery`
- **Base (`origin/main`)**: `45ff764662c50ec55ed0bd4d4782aed4214f1a65` (MISSION-07A merged via PR #6)
- **PR**: Not opened yet (deferred until final combined External Verification checkpoint)

---

## Architecture

```text
reviewed JOBN deterministic briefing
  -> explicit phone input (manual E.164, temporary UI state only)
  -> local delivery preview (100% local, zero provider calls, 1500-char check)
  -> digest validation (authoritative SQLCipher re-resolution + SHA-256 comparison)
  -> explicit user consent (unchecked by default, reset on any target/language/digest/phone change)
  -> optional Vonage outbound call (POST https://api.nexmo.com/v1/calls, inline talk NCCO)
```

Provider separation preserved:

- **ElevenLabs (M07A)**: `briefing -> in-app audio playback` (in-memory Base64 → Blob `<audio controls>`).
- **Vonage (M07B)**: `same deterministic M07A briefing -> outbound phone delivery` via inline `talk` NCCO.
- ElevenLabs is not part of the phone call flow, avoiding any upload of private briefing audio to public hosting.
- Basic JOBN usage never requires Vonage, ElevenLabs, external credentials, cloud AI, a wallet, or payment.

---

## Privacy

- **Zero phone persistence**: The destination phone number is typed manually by the user into temporary React state (`autoComplete="off"`). JOBN never reads or prefills `profile.phone` and never stores the phone number in SQLCipher, `localStorage`, `sessionStorage`, `IndexedDB`, cookies, analytics, logs, responses, or reports. Process-local in-flight duplicate suppression hashes `(transcript_digest, phone_number)` with SHA-256 so raw phone numbers are never retained in memory sets.
- **Strict transfer minimization**: When live calls are eventually authorized, Vonage receives **only**:
  - the strict E.164 destination phone number explicitly entered by the user;
  - the server-configured Vonage source virtual number;
  - the reviewed minimized deterministic M07A transcript (`<= 1500` chars, never silently truncated);
  - the deterministic BCP-47 language tag (`en -> en-US`, `es -> es-ES`, `zh -> zh-CN`).
- **Never transferred**: candidate full name, email, physical address, `profile.phone`, raw CV, cover letter, raw profile JSON, raw application answers, sponsorship/visa answers, EEO/legal answers, employer credentials, or employer phone numbers.
- **Server-side secrets & browser isolation**: `VONAGE_PRIVATE_KEY` is wrapped in Pydantic `SecretStr` on the backend only, signed via maintained `PyJWT` + `cryptography` RS256 short-lived JWTs (zero manual cryptography), and never exposed in logs or frontend bundles. The frontend communicates exclusively with `http://127.0.0.1:8000` (`0` direct browser calls to `api.nexmo.com` or `api.elevenlabs.io`). All voice delivery routes enforce `Cache-Control: no-store` and `MAX_VOICE_DELIVERY_REQUEST_BYTES = 4096`.

---

## Human Boundary

> **JOBN prepares. The user decides and submits.**

- **Strictly read-only**: `VoiceDeliveryService` reuses M07A's read-only `VoiceBriefingService` and performs zero SQLCipher writes (`0` mutations across all 11 tables verified in tests and `app_before == app_after` in live `uvicorn` E2E).
- **No employer communication**: Calls can target only the E.164 number manually entered by the user; JOBN never contacts employers or alters application state (`prepare-review`, `approve`, `mark-opened`, `mark-submitted`, `withdraw` cannot be invoked by voice flows).
- **Single-action `talk` NCCO only**: Forbidden actions (`record`, `input`, `connect`, `stream`, `conversation`), IVR, STT, microphone capture, WebSockets, inbound calls, SMS, and WhatsApp are strictly excluded.
- **1500-character safeguard**: Transcripts exceeding `1500` characters are never silently truncated after review; JOBN preserves the M07A digest, returns `422 phone_briefing_too_long`, and directs the user to in-app audio.
- **Truthful acceptance state**: HTTP success from Vonage displays only `Vonage aceptó la solicitud de llamada.` — never claiming the call was answered or completed.

---

## Checkpoints A–E Summary (Literal Results)

### Checkpoint A — Spec + Deterministic Delivery Contract
- **Status**: `PASS`
- **Commit**: `48456363c09099c12f7cdc987834f97851c60637` (`feat(voice): add deterministic phone delivery contract`)
- **Files**: `docs/missions/MISSION-07B.md`, `apps/api/jobn_api/voice_delivery.py`, `apps/api/tests/test_voice_delivery.py`
- **Verification**: Ruff `All checks passed!`; `test_voice_delivery.py`: `45 passed in 0.36s` (strict ASCII E.164 rejecting malformed/newline/URL/multi-number inputs without echoing, deterministic EN/ES/ZH BCP-47 mapping, exact 1500-char boundary without truncation, `talk`-only NCCO, zero network/SDK/filesystem imports).

### Checkpoint B — Optional Vonage Voice Client (MockTransport)
- **Status**: `PASS`
- **Commit**: `dbc5e0d8bdebae7065ddd00182685e8d8b38536c` (`feat(voice): add optional Vonage voice client`)
- **Files**: `apps/api/jobn_api/vonage_client.py`, `apps/api/tests/test_vonage_client.py`, `apps/api/pyproject.toml`, `uv.lock`
- **Dependency**: Added `pyjwt[crypto]>=2.9,<3` (`pyjwt==2.15.1`, `cryptography==50.0.2`) for standard RS256 JWT signing (zero manual crypto).
- **Verification**: Ruff `All checks passed!`; `test_voice_delivery.py` + `test_vonage_client.py`: `62 passed, 1 skipped in 1.80s` (`test_live_vonage_voice_call_opt_in` skipped; verified fixed `https://api.nexmo.com/v1/calls`, RS256 Bearer JWT verified against ephemeral public key, `to`/`from`/inline `talk` NCCO, 302/401/403/404/422/429/5xx/timeout/connection/invalid JSON, single-attempt no-retry policy, secret masking).

### Checkpoint C — Isolated Phone Delivery Service & Router
- **Status**: `PASS`
- **Commit**: `d4de594179e8c8ba515a02e9dd5bacf08d427c76` (`feat(voice): add isolated phone delivery api`)
- **Files**: `apps/api/jobn_api/voice_delivery_service.py`, `apps/api/jobn_api/voice_delivery_router.py`, `apps/api/tests/test_voice_delivery_router.py`
- **Verification**: Ruff `All checks passed!`; A+B+C suite: `68 passed, 1 skipped, 1 warning in 11.28s` (`POST /api/v1/profiles/{profile_id}/voice-deliveries/preview` & `/call`, `401`/`423`/`403`/`404`/`409` stale & duplicate/`413`/`422` invalid phone & `phone_briefing_too_long`/`429` concurrency, `Cache-Control: no-store`, provider fallback, hashed in-flight keys, zero SQLCipher writes, zero raw sensitive fields).

### Checkpoint D — Protected Backend Integration
- **Status**: `PASS`
- **Commit**: `dad1659c92528aa2f4e480400f69e130b613d15b` (`feat(voice): integrate optional phone delivery into JOBN API`)
- **Files**: `apps/api/jobn_api/config.py`, `apps/api/jobn_api/main.py`, `apps/api/tests/test_voice_delivery_integration.py`, `apps/api/tests/test_voice_integration.py` (authorized 1-line OpenAPI count update `57 -> 59`), `docs/PROJECT_CONTEXT.md`
- **Verification**:
  - Ruff: `All checks passed!`
  - Targeted integration (`test_voice_delivery_integration.py` + `test_voice_integration.py`): `8 passed, 1 warning in 12.72s` (`59` exact OpenAPI paths = `38` M01–M05 + `16` M06 + `3` M07A + `2` M07B)
  - Real loopback `uvicorn` smoke (`JOBN_VONAGE_ENABLED=false`, zero credentials): `CHD_UVICORN_SMOKE_PASS: openapi=59 digest_parity=True fallback=provider_unconfigured app_unchanged=True`, `UVICORN_ERROR_LINES: 0`
  - Full backend regression: `463 passed, 6 skipped, 1 warning in 301.91s (0:05:01)`

### Checkpoint E — Frontend Phone Delivery Controls
- **Status**: `PASS`
- **Files**: `apps/web/app/_components/voice-briefing-panel.tsx`, `docs/MISSION-07B-REPORT.md`, `docs/PROJECT_CONTEXT.md` (zero edits to `matches/page.tsx`, `applications/page.tsx`, `globals.css`, or backend production files)
- **Verification**:
  - Ruff: `All checks passed!`
  - `pnpm --dir apps/web typecheck`: `$ tsc --noEmit` PASS
  - `pnpm --dir apps/web lint`: `$ eslint .` PASS (`0` errors, `0` warnings)
  - `pnpm --dir apps/web build`: Next.js `15.5.9`, `Compiled successfully in 6.7s` (`/` `6.53 kB` / `112 kB`, `/jobs` `3.48 kB` / `109 kB`, `/matches` `2.96 kB` / `113 kB`, `/documents` `5.38 kB` / `111 kB`, `/applications` `11.7 kB` / `121 kB`)
  - Frontend source & built bundle audit: `SECTION15_SOURCE_MATCHES=0`, `SECTION15_BUNDLE_MATCHES=0`; all `fetch()` calls target exclusively `http://127.0.0.1:8000`
  - Real-process E2E smoke (`uvicorn jobn_api.main:app` + `next start`, both providers disabled, temp SQLCipher): `NEXT_PAGES: {'/': 200, '/jobs': 200, '/matches': 200, '/documents': 200, '/applications': 200}`, `CHE_E2E_SMOKE_PASS: openapi=59 m07a_fallback=provider_unconfigured m07b_fallback=provider_unconfigured m07b_chars={'es': 268, 'en': 243, 'zh': 105} app_before_eq_after=True`, `UVICORN_ERROR_LINES: 0`
  - Full backend regression: `463 passed, 6 skipped, 1 warning in 314.77s (0:05:14)`

---

## External Verification (Deferred Deliberately)

Both external voice integrations remain **`PENDING_EXTERNAL_VERIFICATION`** by design and will be verified together in a single dedicated final External Verification phase when credentials and an explicit user-provided test phone number are supplied:

1. **ElevenLabs (M07A)**: `RUN_ELEVENLABS_INTEGRATION=1`, `ELEVENLABS_LIVE_AUTHORIZED=1`, `ELEVENLABS_API_KEY`, `JOBN_ELEVENLABS_VOICE_ID` (and optional `JOBN_ELEVENLABS_MODEL_ID`, default `eleven_multilingual_v2`).
2. **Vonage (M07B)**: `RUN_VONAGE_INTEGRATION=1`, `VONAGE_LIVE_AUTHORIZED=1`, `VONAGE_APPLICATION_ID`, `VONAGE_PRIVATE_KEY`, `VONAGE_VIRTUAL_NUMBER`, and an explicitly provided E.164 `VONAGE_TEST_TO_NUMBER`.

After live verification passes, both `docs/MISSION-07-REPORT.md` and `docs/MISSION-07B-REPORT.md` will be updated with literal safe metadata to close `PENDING_EXTERNAL_VERIFICATION`.

---

## Pending Local Verification

- Physical browser audio playback and phone reception check on user hardware.
- Manual keyboard-only navigation and screen-reader usability review of `/matches` and `/applications` voice briefing & phone delivery controls (including existing protected `globals.css` `:focus-visible` note for `<select>` and `<audio>`).
- Pre-existing target-hardware checks: Windows 11 + WSL2 start/stop & SQLCipher lifecycle, 8 GB RAM target laptop residency, and live local Ollama (`qwen3:1.7b` / `nomic-embed-text`) inference & `/api/ps` unload.
