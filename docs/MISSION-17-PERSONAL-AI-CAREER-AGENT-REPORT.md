# MISSION-17 — Personal AI Career Agent Report

- **Mission:** `M17` — Personal AI Career Agent
- **Date:** `2026-12-25`
- **Branch:** `cursor/m17-personal-career-agent-53b7` (branched from `develop`)
- **Implementation commit:** `4ab42b5f9db5041979329fcb1bc20c1079197065`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, MockTransport for optional local Ollama, and production Next.js builds. Physical Windows 11 `/agent` checks and live `qwen3:1.7b` inference remain `PENDING_LOCAL_VERIFICATION`. JOBN never auto-submits applications and never sends career data to a cloud AI service.

---

## 1. Executive Summary

MISSION-17 adds a local-first conversational career agent at `/agent`. Threads, messages, and user-owned career memories live encrypted in SQLCipher on loopback. Answers are grounded only in confirmed local evidence and return structured `grounded_sources`. Deterministic mode works fully offline. Optional local Ollama uses `LOCAL_MODEL_LOCK`, `keep_alive: 0`, and `auto_pull: false`, and falls back cleanly when Ollama is stopped, unavailable, or times out.

---

## 2. Delivered Scope

### Encrypted persistence (`0010`)

- Alembic `0010` adds `career_agent_threads`, `career_agent_messages`, and `career_agent_memories`.
- Messages store role, content, generation mode, and structured `grounded_sources` JSON.
- Memories store category, key, value, source, and timestamps, unique per profile/category/key.
- `upgrade()` and `downgrade()` are reversible for this additive revision. Earlier encrypted-storage revisions remain intentionally non-downgradable.

### Evidence-grounded engine

- Context assembler reads confirmed profile/CV evidence, skills, saved jobs, match analyses, ATS documents, application stages/interviews/reminders/notes, and explicit career memories.
- Pending or rejected facts are excluded.
- Job descriptions, company text, notes, memories, and user messages are framed as untrusted data.
- Deterministic mode answers application prioritization, overdue follow-ups, interview prep, skill gaps, ATS readiness, and memory recall with citations.
- Optional Ollama enhancement validates JSON `source_ids` against assembled evidence and falls back on error, timeout, or ungrounded output.

### API and `/agent` workspace

- Authenticated CRUD for threads, messages, and memories, including confirmed delete of a thread, a memory, or all memories.
- `/agent` provides multi-thread chat, source citation badges, honest runtime badges (`Local Deterministic` / `Local Ollama`), quick-action chips, and an encrypted memory side panel.
- Text is rendered as React text nodes. No `dangerouslySetInnerHTML`.

---

## 3. Security Guardrails

- All career-agent routes require `X-JOBN-Session` and unlocked SQLCipher (`401` / `423`).
- Destructive deletes require `X-JOBN-Confirm`.
- `submission_mode` remains `manual_only`. The agent refuses auto-submit requests.
- Optional Ollama stays loopback-only, sequential, and never auto-pulls models.
- Career data is not sent to any external cloud service by default.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`586 passed, 7 skipped, 2 warnings`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`10/10`) |
| `next build` standalone | PASS (`10/10`, includes `/agent`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`10/10`, `agent/index.html` present) |

Covered automated cases include Alembic `0009` → `0010` upgrade and reversible downgrade, thread/message/memory CRUD, confirmation gates, evidence citations, pending-fact exclusion, prompt-injection neutralization, `LOCAL_MODEL_LOCK` + `keep_alive: 0` + no auto-pull, deterministic fallback when Ollama is offline or times out, and rejection of ungrounded model output.

---

## 5. Pending Local Verification

- On Windows 11, open `/agent`, create threads, and confirm follow-up, interview, skill-gap, ATS, and memory answers cite local records.
- Create, edit, and delete encrypted memories; confirm delete/clear requires confirmation.
- Stop Ollama and confirm deterministic answers still work.
- With local `qwen3:1.7b`, enable optional Ollama, confirm sequential lock usage, `keep_alive: 0`, no auto-pull, and empty `/api/ps` after the call.
- Lock/unlock SQLCipher and confirm threads and memories persist.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
