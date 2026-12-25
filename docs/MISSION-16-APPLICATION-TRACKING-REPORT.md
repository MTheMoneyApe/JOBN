# MISSION-16 — Application Tracking Report

- **Mission:** `M16` — Application Tracking
- **Date:** `2026-12-25`
- **Branch:** `cursor/m16-application-tracking-32c2` (branched from `develop`)
- **Implementation commit:** `68c74865d2307167d814c2dc9ad09b97c6b02f05`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, production Next.js builds, extension tests, and Tauri `cargo test`. Physical Windows 11 `/applications` pipeline, reminder, and notes checks remain `PENDING_LOCAL_VERIFICATION`. Follow-up reminders are local HITL records only; JOBN never sends email or messages.

---

## 1. Executive Summary

MISSION-16 adds post-submission application tracking on top of the existing M06 human-in-the-loop packet workflow. The original eight M06 states and `submission_mode = manual_only` remain unchanged. After a user marks an application as submitted, JOBN records a pipeline stage (`applied`, `screening`, `interviewing`, `offer`, `rejected`), an interview/stage timeline, local follow-up reminders, and encrypted notes. All of that data lives in SQLCipher. JOBN never auto-submits and never sends follow-up email.

---

## 2. Delivered Scope

### Interview stages and pipeline timeline

- Alembic `0009` adds `applications.pipeline_stage` and `pipeline_stage_updated_at`, plus `application_stage_events`, `application_follow_ups`, and `application_notes`.
- Existing submitted packets are backfilled to `pipeline_stage='applied'`.
- Marking an application submitted (manual confirmation, M06) now starts the pipeline at `applied` and writes the first timeline event.
- `POST /api/v1/applications/{id}/pipeline-stage` records a stage transition with optional round/type, scheduled timestamp, completed timestamp, and outcome.
- Timeline CRUD-style routes: list/create/update stage events. Pipeline changes require the packet to already be `submitted`.

### Follow-up reminders

- Per-application reminders with `due_at`, `summary`, and `status` (`pending` / `completed` / `dismissed`).
- Overdue = pending and `due_at` in the past. Upcoming = pending and due within 7 days.
- Profile overview reports overdue/upcoming/pending counts and supports `pipeline_stage` and `follow_up` filters.
- Completing or dismissing a reminder is a local status change only.

### Encrypted notes

- `GET/POST /api/v1/applications/{id}/notes`, `PATCH .../notes/{note_id}`, and `DELETE .../notes/{note_id}`.
- Delete requires `X-JOBN-Confirm: delete-application-note`.
- Note bodies are control-character sanitized and stored only in SQLCipher.
- Application packets themselves still cannot be deleted.

### `/applications` UI

- Pipeline summary counts, stage and reminder filters, overdue/upcoming indicators on the list.
- Selected-application controls for stage transitions, interview round logging, follow-up checklist, and notes editor/list.
- Text is rendered as React text nodes. No `dangerouslySetInnerHTML`.

---

## 3. Security Guardrails

- All tracking routes require `X-JOBN-Session` and unlocked SQLCipher (`401` / `423`).
- `submission_mode` remains `manual_only` at schema, model, and tracking layers.
- Destructive note deletion requires explicit confirmation.
- Tracking never contacts employers, never sends email, and never writes plaintext copies of notes or reminders.
- Imported/user-entered tracking text is treated as untrusted and sanitized before persistence.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`576 passed, 7 skipped, 2 warnings`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`10/10`) |
| `next build` standalone | PASS (`9/9`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`9/9`, `Static export audit passed`) |
| Extension typecheck / build / tests | PASS (`7/7`) |
| `cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml` | PASS (`4 passed`) |

Covered automated cases include stage transitions and history after manual submit, follow-up create/complete/dismiss plus overdue and upcoming filters, encrypted notes create/edit/delete with and without `X-JOBN-Confirm`, `manual_only` preservation, `401` without session, `423` when storage is locked, ordinary SQLite rejection of note reads, and Alembic migration from `0008` to `0009` with submitted-packet backfill.

---

## 5. Pending Local Verification

- On Windows 11, mark an application as submitted, move it through screening/interview/offer/rejected, and confirm the timeline persists after lock/unlock.
- Create overdue and upcoming follow-ups, complete or dismiss them, and confirm JOBN never sends email.
- Create, edit, and delete an encrypted note; confirm delete is blocked without confirmation.
- Confirm `/applications` filters and the static desktop export still load.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
