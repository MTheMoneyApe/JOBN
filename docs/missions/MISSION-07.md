# MISSION-07 — Evidence-Backed Voice Briefings

## Goal

Provide concise, evidence-backed, privacy-minimized voice briefings for JOBN career workflows so users can listen to verified match compatibility summaries and human-in-the-loop application status updates without compromising local-first privacy or human control.

Basic JOBN usage never requires ElevenLabs, Vonage, an external API key, cloud AI, a wallet, or payment.

---

## Architecture

```text
Verified JOBN Evidence (M04 Match / M06 Application metadata)
  -> Minimized Structured Briefing Payload (no PII, no raw answers)
  -> Deterministic Transcript Builder (voice_briefing.py, EN / ES / ZH)
  -> Future Optional TTS Provider (ElevenLabs in M07A; fallback to transcript)
  -> Explicit User-Initiated Playback
```

Core design rules:

- The transcript builder is **100% deterministic** (no LLM, no Ollama/Qwen, no network calls, no random values, no non-deterministic timestamps).
- Identical inputs always produce identical transcripts.
- Only two briefing kinds are in scope for M07A: `match` and `application`.
- Supported deterministic transcript languages: English (`en`), Spanish (`es`), and Simplified Chinese (`zh`).

---

## Privacy Boundary

Voice briefings operate on **minimized text only**:

- Never include email addresses, phone numbers, physical addresses, personal URLs, full candidate names, full resumes, raw profile JSON, or private salary expectations.
- Never include sensitive/legal/EEO application answers (sponsorship, citizenship, visa status, disability, veteran status, ethnicity, gender, age, religion, health, or demographic responses), even after user confirmation. Only safe aggregate counts (e.g., number of sensitive questions still requiring input) may be summarized.
- Input DTOs reject unexpected fields (`extra="forbid"`), and defense-in-depth PII sanitization checks the final transcript.
- External job titles/companies and untrusted strings are treated strictly as inert data, bounded in length, stripped of control characters/markup, and never parsed to invent new candidate skills or facts.

---

## Scope Boundaries

### M07A — Evidence-Backed Voice Briefings & Optional ElevenLabs Playback

- Deterministic evidence-backed transcript generation (`match` and `application`).
- Later (Checkpoints B–E): optional ElevenLabs TTS synthesis and user-initiated in-browser audio playback with graceful fallback when unconfigured or unreachable.

### M07B — Future Vonage Voice Delivery (Out of Scope for M07A)

- Outbound/inbound telephony or Vonage voice delivery is deferred to a separate future mission/track (M07B). No Vonage client, credentials, webhooks, or phone calls exist in M07A.

---

## Human Boundary

> **JOBN prepares. The user decides and submits.**

- Voice briefings are strictly read-only informational summaries.
- Voice playback **never** approves a document, approves an application packet, opens an employer URL, fills a form, or submits a job application.
- Match compatibility scores are always framed as compatibility scores — never hiring probability or likelihood of being hired.
- Skill gaps are always framed as missing verified evidence — never assertions that the candidate lacks a skill.
- Application lifecycle wording strictly preserves M06 boundaries:
  - `approved` explicitly states local approval only and that nothing has been submitted.
  - `opened_external` explicitly states that opening the employer page does not confirm a submission.
  - `submitted` explicitly states that the user marked submission manually.

---

## Checkpoint Plan

- **Checkpoint A — Deterministic Evidence-Backed Voice Briefing Builder**
  - Create `docs/missions/MISSION-07.md`, `apps/api/jobn_api/voice_briefing.py`, and `apps/api/tests/test_voice_briefing.py`.
  - Zero network calls, zero ElevenLabs code/config, zero edits to existing files.
- **Checkpoint B — Optional ElevenLabs TTS Client**
  - Additive ElevenLabs client with explicit privacy/bounding guards, timeout/error handling, MockTransport unit tests, and opt-in external verification test (`PENDING_EXTERNAL_VERIFICATION` without authorized credentials).
- **Checkpoint C — Isolated Voice Briefing API Router**
  - Dependency-injected FastAPI router gated by `require_storage` with `Cache-Control: no-store`, sanitized errors, and contract tests on an isolated `FastAPI()` app.
- **Checkpoint D — Protected Backend Integration**
  - Minimal explicitly authorized registration in `main.py` (and `config.py` if explicitly authorized), real `main.app` OpenAPI verification, and loopback HTTP smoke.
- **Checkpoint E — Frontend Voice Briefing Playback**
  - Explicit user-initiated playback controls in authorized frontend views with accessible transcript fallback and zero persistent browser storage of PII/tokens.
- **Checkpoint F — Final Audit, Verification, Report & PR Closure**
  - Full diff audit, `docs/MISSION-07-REPORT.md`, `docs/PROJECT_CONTEXT.md` synchronization, final regressions, and PR creation without automatic merge.

---

## Status Terminology

Every checkpoint and mission report must record literal results using only:

- `PASS` — verified directly in the target environment.
- `FAIL` — executed and failed verification.
- `BLOCKED` — cannot proceed cleanly without explicit authorization or resolving a real conflict.
- `PENDING_EXTERNAL_VERIFICATION` — requires live external third-party credentials/services (e.g., live ElevenLabs API key) unavailable in the test environment.
- `PENDING_LOCAL_VERIFICATION` — requires target local hardware/OS/manual verification (e.g., Windows 11/WSL2, 8 GB RAM, live Ollama, manual screen-reader/audio accessibility review).
