# MISSION-07A — Evidence-Backed Voice Briefings

## Status

- **Cloud implementation**: `PASS`
- **Live ElevenLabs external synthesis**: `PENDING_EXTERNAL_VERIFICATION`
- **Local accessibility / physical audio / hardware verification**: `PENDING_LOCAL_VERIFICATION`
- **Branch**: `feat/m07-elevenlabs-voice-briefing`
- **Base (`origin/main`)**: `0ffb83d697c4f8a6b5747df7fa3fa1b8b2ecb93e`
- **PR**: Open against `main` (`Merged: NO`)

---

## Mission Boundary

MISSION-07A implements strictly read-only, privacy-minimized, evidence-backed voice briefings for JOBN career workflows following the core product rule:

> **JOBN prepares. The user decides and submits.**

Exact end-to-end pipeline:

```text
verified evidence → minimized deterministic transcript → explicit consent → ElevenLabs TTS → user playback
```

Explicit scope exclusions preserved across all checkpoints:

- Basic JOBN usage never requires ElevenLabs, an external API key, cloud AI, a wallet, or payment.
- **No Vonage / telephony (M07B)**: zero telephony clients, SMS/WhatsApp/outbound-call code, webhooks, or credentials exist in M07A.
- **No conversational voice agent**: zero microphone capture, STT, WebRTC, ElevenLabs Agent, or autonomous dialogue exists.
- **No autonomous career action**: voice briefings never approve documents/applications, open employer URLs, fill forms, or submit job applications.

---

## Checkpoints A–F Summary

### Checkpoint A — Deterministic Evidence-Backed Briefing Builder
- **Commit**: `bc06e32545b4bd8c906e40ac9ef06fd54fbbe73c` (`feat(voice): add deterministic evidence briefings`)
- **Delivered**: `docs/missions/MISSION-07.md`, `apps/api/jobn_api/voice_briefing.py`, `apps/api/tests/test_voice_briefing.py`.
- **Summary**: 100% deterministic transcript generator for `match` and `application` workflows in `en`, `es`, and `zh` (`<= 2000` chars), strict `extra="forbid"` input DTOs, untrusted-text markup/control-character sanitization, defense-in-depth PII redaction, and M04/M06 semantic boundary preservation (zero LLM, zero network, zero filesystem I/O).
- **Verified results**: Ruff PASS; `test_voice_briefing.py`: `18 passed in 0.39s`; full backend regression: `288 passed, 4 skipped, 1 warning in 269.10s`.

### Checkpoint B — Optional ElevenLabs TTS Client
- **Commit**: `9c1108713389cb96773fd6fa61bde4ecf76381eb` (`feat(voice): add optional ElevenLabs TTS client`)
- **Delivered**: `apps/api/jobn_api/elevenlabs_client.py`, `apps/api/tests/test_elevenlabs_client.py`.
- **Summary**: Optional asynchronous `httpx`-only client (`DEFAULT_ELEVENLABS_BASE_URL = "https://api.elevenlabs.io"`, `DEFAULT_ELEVENLABS_MODEL_ID = "eleven_multilingual_v2"`, `DEFAULT_OUTPUT_FORMAT = "mp3_44100_128"`), explicit user authorization gate, validated `VoiceBriefing`-only input, trusted HTTPS host allowlist, `follow_redirects=False`, zero automatic retries, explicit timeouts, validated `audio/mpeg` Content-Type, in-memory `5 MiB` streaming cap (zero disk writes), sanitized exceptions, MockTransport test suite, and opt-in `test_live_elevenlabs_tts_synthesis_opt_in`.
- **Verified results**: Ruff PASS; `test_elevenlabs_client.py`: `77 passed, 1 skipped in 0.66s` (MockTransport PASS; live opt-in skipped without external credentials); full backend regression: `365 passed, 5 skipped, 1 warning in 202.45s`.

### Checkpoint C — Isolated Voice Briefing API Router & Read-Only Service
- **Commit**: `026bf27ad46f9b2cf4724b22871e1731cd373d1e` (`feat(voice): add isolated voice briefing API router`)
- **Delivered**: `apps/api/jobn_api/voice_briefing_service.py`, `apps/api/jobn_api/voice_router.py`, `apps/api/tests/test_voice_router.py`.
- **Summary**: Strictly read-only `VoiceBriefingService` (never reading `application_questions.prompt` or `application_answers.answer_text`, zero DB writes), SHA-256 `reviewed_transcript_digest` consent binding, process-local duplicate suppression (`409`) and concurrency limit (`max_concurrent_syntheses=2` -> `429`), graceful `transcript_fallback` on provider unconfigured/error, and dependency-injected router exposing 3 `/api/v1` routes with `require_storage`, `Cache-Control: no-store`, `MAX_VOICE_REQUEST_BYTES=4096`, strict `extra="forbid"` DTOs, and sanitized errors.
- **Verified results**: Ruff PASS; `test_voice_router.py`: `22 passed, 1 warning in 29.21s`; full backend regression: `387 passed, 5 skipped, 1 warning in 252.48s`.

### Checkpoint D — Protected Backend Integration
- **Commit**: `820e2e1a81a48dbf66a54864b7f4cf70714976ef` (`feat(voice): integrate optional voice briefings into JOBN API`)
- **Delivered**: Minimal protected integration in `apps/api/jobn_api/config.py` (`+40`) and `apps/api/jobn_api/main.py` (`+41 / -1`), plus `apps/api/tests/test_voice_integration.py` and `docs/PROJECT_CONTEXT.md`.
- **Summary**: Opt-in default-disabled settings (`JOBN_ELEVENLABS_ENABLED=false`, `SecretStr` `ELEVENLABS_API_KEY`, `JOBN_ELEVENLABS_VOICE_ID`, `JOBN_ELEVENLABS_MODEL_ID=eleven_multilingual_v2`, no URL override), safe degradation to transcript-only mode on missing/invalid config without startup network calls, and single registration of the 3 voice routes on `main.app` (`57` total OpenAPI paths = `38` M01–M05 + `16` M06 + `3` M07A).
- **Verified results**: Ruff PASS; `test_voice_integration.py`: `5 passed, 1 warning in 8.29s`; live loopback `uvicorn` smoke PASS; full backend regression: `392 passed, 5 skipped, 1 warning in 310.90s`.

### Checkpoint E — Frontend Voice Briefing Playback
- **Commit**: `c8c9ffd77db42f8cba106f98dc2420faa7c0fb8c` (`feat(voice): add evidence-backed voice playback controls`)
- **Delivered**: `apps/web/app/_components/voice-briefing-panel.tsx` (`+545`), minimal integrations in `apps/web/app/matches/page.tsx` (`+3 / -1`) and `apps/web/app/applications/page.tsx` (`+16`, detail view only), and `docs/PROJECT_CONTEXT.md`.
- **Summary**: Shared accessible `"use client"` `VoiceBriefingPanel` reusing existing `globals.css` classes (zero `globals.css` or backend edits), local deterministic transcript first, EN/ES/ZH selector (default `es`, zero browser storage), explicit unchecked consent checkbox gating synthesis, minimal digest-bound synth request, `409 stale_briefing_digest` / duplicate / concurrency / `401` / `423` handling, in-memory Base64 → `Uint8Array` → `Blob` → `URL.createObjectURL` playback via native `<audio controls preload="none">` (no `autoPlay`) with `URL.revokeObjectURL` cleanup, and transcript-only fallback without provider audio attribution.
- **Verified results**: `pnpm typecheck`/`lint`/`build` PASS; static source & `.next/static` bundle audit `0` forbidden matches; mocked Base64→Blob contract PASS (`32` bytes `audio/mpeg`); live `uvicorn` + Next.js E2E PASS; full backend regression: `392 passed, 5 skipped, 1 warning in 273.54s`.

### Checkpoint F — Final Audit, Live Provider Status, Report & PR Closure
- **Scope**: Full `origin/main...HEAD` diff audit (zero production edits during Checkpoint F), security/privacy/human-boundary/no-Vonage/no-voice-agent/frontend/secret audits, final Ruff, full backend pytest regression, final frontend `typecheck`/`lint`/`build`, final real-process `uvicorn` + Next.js E2E smoke, `docs/MISSION-07-REPORT.md`, `docs/PROJECT_CONTEXT.md` closure update, and PR creation against `main` without auto-merge.
- **Live ElevenLabs external status**: `PENDING_EXTERNAL_VERIFICATION` — environment check confirmed `ELEVENLABS_API_KEY=missing`, `JOBN_ELEVENLABS_VOICE_ID=missing`, `RUN_ELEVENLABS_INTEGRATION=missing_or_not_1`, `ELEVENLABS_LIVE_AUTHORIZED=missing_or_not_1` (`JOBN_ELEVENLABS_MODEL_ID=default(eleven_multilingual_v2)`). Opt-in live test `test_live_elevenlabs_tts_synthesis_opt_in` was not executed; MockTransport PASS is not claimed as live external synthesis.

---

## Privacy Architecture

- **Minimized transcript only**: External TTS synthesis accepts ONLY a validated `VoiceBriefing` produced deterministically from safe aggregate match/application metadata (`<= 2000` chars, `contains_sensitive_data=False`).
- **Strict exclusion of candidate PII & sensitive answers**: Voice briefings never transmit or include candidate full name, email address, phone number, physical address, personal URLs, raw CV/resume text, cover letters, raw profile JSON, private salary numbers, sponsorship/visa answers, EEO/legal/demographic answers, or employer credentials.
- **Database-level minimization**: `voice_briefing_service.py` never selects `application_questions.prompt` or raw `application_answers.answer_text` (only safe boolean presence and aggregate counts). Local staleness hash helpers read profile fields and confirmed facts solely in memory to compute SHA-256 digests and never emit them; candidate display name is extracted strictly in memory for defense-in-depth redaction if an untrusted title mentions it.
- **Server-side secrets only**: `ELEVENLABS_API_KEY` is wrapped in Pydantic `SecretStr` in `config.py`, never exposed to the browser, never bundled in `apps/web/.next/static`, and never logged (`0` `print`/`logger` statements across M07A voice modules).
- **Network & cache isolation**: The frontend communicates exclusively with local `http://127.0.0.1:8000` (`0` direct browser calls to `api.elevenlabs.io`). Every voice route and error response returns `Cache-Control: no-store`. Zero browser persistence (`localStorage`, `sessionStorage`, `IndexedDB`, `document.cookie`) is used for transcripts, audio, consent, language, or session tokens.

---

## Consent Architecture

1. **Local review first**: Users first invoke the strictly local deterministic briefing endpoint (`POST /api/v1/profiles/{profile_id}/matches/{job_id}/voice-briefing` or `/applications/{application_id}/voice-briefing`). Zero external network calls occur in this step.
2. **Explicit disclosure & unchecked opt-in**: Only when `external_tts_available === true` does the UI display the external transfer disclosure (`external_synthesis_disclosure`) and an unchecked consent checkbox (`Autorizo enviar este resumen minimizado a ElevenLabs para generar audio.`). The synthesis button remains disabled until checked.
3. **SHA-256 digest binding**: `POST /api/v1/profiles/{profile_id}/voice-briefings/synthesize` never accepts arbitrary client text or scores; it requires `explicit_user_authorization=true` and `reviewed_transcript_digest` (64-hex SHA-256). The server deterministically rebuilds the current briefing from SQLCipher and verifies exact digest equality before any outbound call.
4. **Stale digest protection**: If underlying profile, job, match, document, or application data changed after review, the backend returns `409 stale_briefing_digest`; the frontend clears the stale briefing, consent, and audio without automatic retries and prompts the user to prepare a fresh transcript.
5. **Abuse & double-click controls**: Process-local duplicate suppression rejects identical in-flight synthesis (`409 duplicate_synthesis_in_progress`), bounded concurrency caps simultaneous syntheses (`max_concurrent_syntheses=2` -> `429 synthesis_concurrency_limit_reached`), and request bodies are bounded by `MAX_VOICE_REQUEST_BYTES=4096`.

---

## Human-Control Guarantees

- **Strictly read-only**: Voice endpoints and `VoiceBriefingService` execute zero SQL write statements (`0` `INSERT`/`UPDATE`/`DELETE`/`CREATE TABLE`/`ALTER TABLE`) and never invoke M06 mutation methods (`prepare_review`, `approve_application`, `mark_opened`, `mark_submitted`, `withdraw_application`).
- **Verified E2E immutability**: Real-process `uvicorn` E2E verified `app_before == app_after` (`True`) across `es`/`en`/`zh` briefing preparation and synthesis fallback.
- **Preserved M04 & M06 semantics**:
  - Match scores are framed strictly as compatibility scores (never hiring probability).
  - Skill gaps are framed strictly as missing verified evidence.
  - Application wording preserves `approved` = local review only (`not submitted`), `opened_external` = user opened external URL (`not submitted`), and `submitted` = manual user assertion.
  - Native `<audio controls preload="none">` requires manual user playback (`no autoPlay`).

---

## External Provider Disclosure

- **Provider**: ElevenLabs (`https://api.elevenlabs.io/v1/text-to-speech/{voice_id}`), strictly optional and disabled by default (`JOBN_ELEVENLABS_ENABLED=false`).
- **Model & format**: Default `eleven_multilingual_v2` (configurable via `JOBN_ELEVENLABS_MODEL_ID` within the audited multilingual allowlist) and `mp3_44100_128`.
- **Transferred data**: Only the user-reviewed minimized deterministic transcript text (and model/format parameters) is sent to ElevenLabs after explicit consent. JOBN does not promise zero retention or zero external processing by ElevenLabs; the UI discloses this clearly prior to authorization.
- **Graceful degradation**: When ElevenLabs is disabled, misconfigured, unreachable, times out, returns an error, or exceeds the `5 MiB` audio cap, the backend returns `status: "transcript_fallback"` (`audio_generated: false`) with the local transcript intact, and the UI displays the transcript without provider audio attribution.

---

## Tests & Verification Evidence (Literal Results)

| Verification Check | Status | Literal Result |
|---|---|---|
| Ruff (`uv run --project apps/api ruff check apps/api/`) | `PASS` | `All checks passed!` |
| Full backend regression (`pytest -c apps/api/pyproject.toml -q`) | `PASS` | `392 passed, 5 skipped, 1 warning in 293.59s (0:04:53)` |
| Frontend typecheck (`pnpm --dir apps/web typecheck`) | `PASS` | `$ tsc --noEmit` exit `0` |
| Frontend lint (`pnpm --dir apps/web lint`) | `PASS` | `$ eslint .` exit `0` (`0` errors, `0` warnings) |
| Frontend production build (`pnpm --dir apps/web build`) | `PASS` | Next.js `15.5.9`, `Compiled successfully in 4.1s`; `/` `6.53 kB` (`112 kB`), `/jobs` `3.48 kB` (`109 kB`), `/matches` `2.96 kB` (`111 kB`), `/documents` `5.38 kB` (`111 kB`), `/applications` `11.7 kB` (`120 kB`) |
| Real `main.app` OpenAPI schema | `PASS` | `57` total paths (`38` M01–M05 + `16` M06 + `3` M07A voice paths), `0` collisions |
| Real-process E2E (`uvicorn jobn_api.main:app` + `next start`, ElevenLabs disabled, temp SQLCipher, no employer network) | `PASS` | `NEXT_PAGES: {'/': 200, '/jobs': 200, '/matches': 200, '/documents': 200, '/applications': 200}`; `match_chars={'es': 267, 'en': 247, 'zh': 132}`, `app_chars={'es': 276, 'en': 251, 'zh': 113}`, `fallback=provider_unconfigured`, `app_before_eq_after=True`, `UVICORN_ERROR_LINES: 0` |
| Static security / frontend / bundle audit | `PASS` | `FRONTEND_FORBIDDEN_MATCHES=0`, `BUNDLE_FORBIDDEN_MATCHES=0`, `BACKEND_MUTATION_MATCHES=0`, `VOICE_BACKEND_LOG_MATCHES=0` |
| No-Vonage & No-voice-agent audit | `PASS` | `VONAGE_CODE_MATCHES=0`, `VOICE_AGENT_MATCHES=0` (docs mention M07B solely as future out-of-scope track) |
| Secret audit (`rg -n "sk_[A-Za-z0-9]{16,}\|xi-api-key" apps/ docs/`) | `PASS` | Only 2 benign header references (`elevenlabs_client.py:543`, `test_elevenlabs_client.py:172`); `0` real credentials |
| Git hygiene & mergeability | `PASS` | `git diff --check` exit `0`; `MERGE_CLEAN=YES` against `origin/main` (`0ffb83d697c4f8a6b5747df7fa3fa1b8b2ecb93e`) |
| Live ElevenLabs external synthesis (`test_live_elevenlabs_tts_synthesis_opt_in`) | `PENDING_EXTERNAL_VERIFICATION` | Not executed (`ELEVENLABS_API_KEY=missing`, `JOBN_ELEVENLABS_VOICE_ID=missing`, opt-in flags unset) |

---

## Pending Verification

### `PENDING_EXTERNAL_VERIFICATION`
- Execute opt-in live ElevenLabs TTS synthesis test (`test_live_elevenlabs_tts_synthesis_opt_in`) and an explicitly authorized `JOBN_ELEVENLABS_ENABLED=true` smoke against `https://api.elevenlabs.io` with real credentials (`RUN_ELEVENLABS_INTEGRATION=1`, `ELEVENLABS_LIVE_AUTHORIZED=1`, `ELEVENLABS_API_KEY`, `JOBN_ELEVENLABS_VOICE_ID`) to verify real MP3 byte delivery and `VoiceBriefingSynthesisResult` compatibility end-to-end.

### `PENDING_LOCAL_VERIFICATION`
- Physical speaker/headphone audio playback verification in a real desktop/mobile browser.
- Manual keyboard-only navigation and screen-reader usability review of `/matches` and `/applications` voice controls (alongside existing `/applications`, `/documents`, `/matches` accessibility checks).
- Pre-existing target-hardware checks unrelated to ElevenLabs cloud synthesis: Windows 11 + WSL2 start/stop & SQLCipher lifecycle, 8 GB RAM target laptop residency, and live local Ollama (`qwen3:1.7b` / `nomic-embed-text`) inference & `/api/ps` unload.

---

## Known Limitations

- **JSON Base64 payload overhead**: Returning audio bytes inside `VoiceBriefingSynthesisResult` JSON adds ~33% wire and memory overhead relative to raw MP3 bytes (bounded by `DEFAULT_MAX_AUDIO_BYTES = 5 MiB`).
- **Process-local concurrency and duplicate guards**: In-flight duplicate suppression (`409`) and concurrency limiting (`max_concurrent_syntheses=2` -> `429`) are enforced per `VoiceBriefingService` process instance.
- **Custom `:focus-visible` styling for `<select>` and `<audio>`**: Existing protected `apps/web/app/globals.css` declares `:where(a, button, input, textarea):focus-visible` without listing `select` or `audio`; `globals.css` remained untouched in M07A, so `<select>` and `<audio controls>` rely on browser-native focus rings until a future authorized CSS refinement.
- **Upstream test-client warning**: FastAPI `0.165.0` / Starlette `1.10.0` `TestClient` emits one upstream `StarletteDeprecationWarning` (`httpx` vs `httpx2`); left unsuppressed and all tests pass.

---

## Final State

- **MISSION-07A Cloud implementation**: `PASS`
- **Live ElevenLabs synthesis**: `PENDING_EXTERNAL_VERIFICATION`
- **Local accessibility / audio / hardware**: `PENDING_LOCAL_VERIFICATION`
- **PR**: Open (`feat/m07-elevenlabs-voice-briefing` → `main`)
- **Merged**: `NO`
