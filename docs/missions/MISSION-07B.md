# MISSION-07B — Vonage Voice Delivery

## Goal

Extend JOBN's local-first, evidence-backed voice briefings (MISSION-07A) with optional outbound phone voice delivery via the Vonage Voice API so users can explicitly request a read-only spoken briefing call to their own phone number.

Basic JOBN usage never requires Vonage, ElevenLabs, external credentials, cloud AI, a wallet, or payment.

---

## Architecture

```text
JOBN Authoritative Evidence (M04 Match / M06 Application metadata)
  -> Existing Deterministic M07A Briefing (voice_briefing.py, EN / ES / ZH)
  -> Local Phone Delivery Preview (exact transcript, M07A digest, 1500-char check)
  -> User Manually Enters E.164 Phone Number & Explicit Consent
  -> Vonage Voice API (POST https://api.nexmo.com/v1/calls, inline NCCO talk)
  -> Outbound Call to User's Own Phone
```

Separation of voice providers:

- **ElevenLabs (M07A)**: `briefing -> in-app audio playback` (in-memory MP3 blob).
- **Vonage (M07B)**: `same deterministic briefing -> phone delivery` (inline NCCO `talk` action).
- ElevenLabs is **not** part of the phone call flow, avoiding any need to upload MP3 audio to public hosting.

---

## Privacy Boundary

Vonage receives **only**:

- the destination phone number typed manually by the user for that request;
- the server-configured Vonage source virtual number;
- the minimized deterministic briefing transcript the user reviewed;
- the deterministic BCP-47 language tag for TTS (`en-US`, `es-ES`, `zh-CN`).

Never read, prefill, store, persist, or send:

- `profile.phone` (never auto-read or prefilled into the phone input);
- user-entered phone numbers in SQLCipher, `localStorage`, `sessionStorage`, `IndexedDB`, cookies, analytics, or logs;
- candidate full name, email, physical address, raw CV, cover letter, raw profile JSON, raw application answers, sponsorship/visa answers, EEO/legal answers, employer credentials, or employer phone numbers.

This feature can **only** call the phone number explicitly typed by the user.

---

## Human Boundary

> **JOBN prepares. The user decides and submits.**

Phone voice delivery is strictly **read-only**. A call never:

- approves documents or application packets;
- opens an employer site;
- marks an application submitted or withdrawn;
- contacts employers;
- mutates application state or SQLCipher records.

---

## Provider & Payload Constraints

- Fixed endpoint: `POST https://api.nexmo.com/v1/calls` (no configurable URL override, no redirects, no automatic retries).
- Inline NCCO strictly limited to a single `talk` action:
  ```json
  [
    {
      "action": "talk",
      "text": "<reviewed minimized briefing>",
      "language": "<BCP-47>"
    }
  ]
  ```
- Forbidden NCCO actions and features: `record`, `input`, `connect`, `stream`, `conversation`, IVR, STT, microphone capture, WebSockets, inbound calls, SMS, WhatsApp, and Vonage Messages.
- **Character limit**: Maximum `1500` characters (`MAX_PHONE_BRIEFING_CHARS = 1500`). Transcripts exceeding `1500` characters are **never** silently truncated after review; JOBN rejects the call safely with `phone_briefing_too_long` while preserving the M07A digest and keeping in-app audio available.
- **Language mapping** (deterministic, no inference or re-translation):
  - `en` -> `en-US`
  - `es` -> `es-ES`
  - `zh` -> `zh-CN`
- **Phone format**: Strict E.164 validated server-side (`^\+[1-9][0-9]{6,14}$`, ASCII digits only, e.g. `+34600123456`). Rejects letters, spaces, extensions, URLs, multiple numbers, and newline/control injection.
- **Consent & Digest Binding**:
  - Step 1 (`preview`): 100% local deterministic preview returning the exact transcript, M07A SHA-256 `transcript_digest`, language, BCP-47 mapping, `max_characters` / length status, provider disclosure, and availability flag.
  - Step 2 (`call`): Requires `explicit_user_authorization=true` and `reviewed_transcript_digest`. Backend re-resolves authoritative evidence, rebuilds the briefing, verifies constant-time digest equality (`409 stale_briefing_digest` on mismatch), verifies `<= 1500` chars (`422 phone_briefing_too_long`), and only then invokes Vonage.
- **Truthful Call Result**: HTTP acceptance from Vonage confirms only that Vonage accepted/created the call request — never that the call was answered or completed.

---

## Checkpoint Plan

- **Checkpoint A — Spec & Deterministic Delivery Contract**: `docs/missions/MISSION-07B.md`, `apps/api/jobn_api/voice_delivery.py`, `apps/api/tests/test_voice_delivery.py`.
- **Checkpoint B — Optional Vonage Voice Client (MockTransport)**: `apps/api/jobn_api/vonage_client.py`, `apps/api/tests/test_vonage_client.py`, and minimal RS256 JWT dependency (`pyjwt[crypto]`) if required.
- **Checkpoint C — Isolated Phone Delivery Service & Router**: `apps/api/jobn_api/voice_delivery_service.py`, `apps/api/jobn_api/voice_delivery_router.py`, `apps/api/tests/test_voice_delivery_router.py`.
- **Checkpoint D — Protected Backend Integration**: minimal opt-in default-disabled settings in `config.py`, single router wiring in `main.py`, `apps/api/tests/test_voice_delivery_integration.py`, real `uvicorn` smoke, and `docs/PROJECT_CONTEXT.md`.
- **Checkpoint E — Frontend Phone Delivery Controls**: minimal additions in `apps/web/app/_components/voice-briefing-panel.tsx` (no `globals.css`, no `profile.phone` autofill, no browser persistence), bundle audit, live E2E smoke, and provisional report.
- **Final Combined External Verification (Deferred)**: Live ElevenLabs synthesis + live Vonage outbound test call with explicitly provided credentials and user-provided test number.
