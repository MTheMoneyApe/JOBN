# MISSION-15 — Complete ATS Documents Report

- **Mission:** `M15` — Complete ATS Documents
- **Date:** `2026-12-25`
- **Branch:** `cursor/m15-complete-ats-documents-e1f3` (branched from `develop`)
- **Implementation commit:** `509bf4e46ffef68122225d91e03e3ea9a670404f`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, production Next.js builds, extension tests, and Tauri `cargo test`. Physical Windows 11 `/documents` editing, PDF download, and delete confirmation remain `PENDING_LOCAL_VERIFICATION`. The local PDF writer is stdlib-only and PyInstaller-safe; Windows sidecar packaging of this mission remains subject to the existing `desktop-windows` CI job.

---

## 1. Executive Summary

MISSION-15 completes the local ATS document loop: approved CVs and cover letters can be exported as a clean single-column PDF, tailored wording can be edited in `/documents` with evidence and `EXPERIENCE_INFLATION` revalidation, and documents can be deleted only after explicit confirmation. Every TXT, DOCX, and PDF export still requires human approval. Any edit resets approval. Editing a tailored document never mutates the master profile, confirmed facts, or original resume.

---

## 2. Delivered Scope

### Local single-column ATS PDF export

- `apps/api/jobn_api/document_pdf.py` renders approved resumes and cover letters to in-memory PDF 1.4 bytes using only the Python standard library (Helvetica / Helvetica-Bold, letter size, 0.85 inch margins, no tables, no images, no headers/footers).
- `document_export.py` now supports `txt`, `docx`, and `pdf`. Unapproved, stale, or superseded documents remain rejected (`409`).
- `GET /api/v1/documents/{id}/export/pdf` streams `%PDF` bytes with `Cache-Control: no-store` and a sanitized `.pdf` filename.
- `/documents` adds **Descargar PDF (ATS)**, enabled only after explicit approval.
- No new third-party PDF dependency was added, so `apps/api/packaging/jobn_api.spec` continues to bundle `jobn_api` via `collect_submodules`.

### In-UI editor with evidence revalidation

- `PATCH /api/v1/documents/{id}` accepts `title`, `plain_text`, and/or `content_json`.
- Saves rebuild claims, re-run `DocumentValidator` plus assisted-prose / `EXPERIENCE_INFLATION` checks, persist findings as claims, set `generation_mode=manual`, and reset state to `draft` with `approved_at=null`.
- Approval revalidates again and refuses documents with unresolved findings (`422`).
- `/documents` provides a local editor, surfaces validation findings, and requires re-approval before export.
- Master profile JSON and confirmed facts are unchanged by document edits.

### Confirmed document deletion

- `DELETE /api/v1/documents/{id}` requires `X-JOBN-Session` and `X-JOBN-Confirm: delete-document`.
- Missing confirmation returns `400`. Missing session returns `401`. Locked SQLCipher returns `423`.
- Deletion cascades claims/diffs/exports. Application foreign keys remain `ON DELETE SET NULL`, so linked packets lose the document reference without deleting the master profile.
- `/documents` adds a confirmed **Eliminar documento** action.

---

## 3. Security Guardrails

- `X-JOBN-Session` remains required on document routes.
- Export remains approval-gated for TXT, DOCX, and PDF.
- Edits cannot invent skills, employers, titles, metrics, seniority, or inflated years of experience without producing persisted findings and blocking approval.
- Document text is treated as untrusted candidate input and is revalidated; it is never written back to the master profile.
- PDF generation is local and in-memory; no cloud conversion service is contacted.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`569 passed, 7 skipped, 2 warnings`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`10/10`) |
| `next build` standalone | PASS (`9/9`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`9/9`, `Static export audit passed`) |
| Extension typecheck / build / tests | PASS (`7/7`) |
| `cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml` | PASS (`4 passed`) |

Covered automated cases include approved PDF export (`%PDF` bytes and extractable text), unapproved PDF/DOCX/TXT rejection, edit + `EXPERIENCE_INFLATION` findings + approval reset, master-profile isolation, `DELETE` with/without `X-JOBN-Confirm`, `401` without session, and `423` when storage is locked. Older M05 assertions that PDF export was unsupported and DELETE was unregistered were updated to the M15 contract.

Live Cloud UI smoke on `http://127.0.0.1:3000/documents` also passed: generate → approve → PDF download (`%PDF-1.4`, extractable `Alice Engineer` text) → edit resets approval → inflated edit shows findings and blocks approval → confirmed delete leaves the master profile intact.

---

## 5. Pending Local Verification

- On Windows 11, generate a CV and cover letter, approve them, and download TXT, DOCX, and PDF.
- Edit a tailored document in `/documents`, confirm findings appear for inflated claims, re-approve a valid edit, and export again.
- Delete a document only after the confirmation dialog, and confirm the master profile remains intact.
- Confirm the packaged Windows sidecar can export PDF without extra native libraries.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
