# MISSION-11 — Advanced Security, Privacy, Backup & Settings Report

- **Mission:** `M11` — Advanced Security, Privacy, Backup & Settings
- **Date:** `2026-12-25`
- **Branch:** `cursor/m11-security-backup-settings-4983` (branched from `develop`)
- **Implementation commit:** `2d7d82647411bfd3a298144f3e9d951f39d79dac`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, production Next.js builds, and local process checks. Physical Windows 11 desktop verification of user passphrase mode and `.jobnbackup` export/restore remains `PENDING_LOCAL_VERIFICATION`.

---

## 1. Executive Summary

MISSION-11 adds production SQLCipher passphrase mode with scrypt key derivation, safe passphrase rotation, encrypted integrity-verified `.jobnbackup` export/restore, a centralized `/settings` page, and global lock/unlock prompts. Existing auto-key workspaces remain backward compatible so current tests and desktop sidecar smoke continue to unlock without a user passphrase until the user opts in.

JOBN never persists user passphrases on disk, in logs, in URLs, or in browser storage. There is no cloud recovery path.

---

## 2. Delivered Scope

### Backend

- `apps/api/jobn_api/storage.py`: user-passphrase mode, scrypt derivation (`N=32768`, `r=8`, `p=1`), wrong-passphrase rejection, atomic rotation with snapshot rollback, security status, wipe, preserved `PRAGMA cipher_memory_security=ON` and `_ensure_windows_working_set()`.
- `apps/api/jobn_api/backup.py`: versioned `.jobnbackup` format (`JOBNBACKUP` + AES-256-GCM + scrypt + payload SHA-256). Restore decrypts and verifies **before** touching the live database, then swaps atomically with rollback.
- `apps/api/jobn_api/storage_router.py` plus extended `/api/v1/storage/{status,lock,unlock}`:
  - `POST /api/v1/storage/passphrase/setup` (`X-JOBN-Confirm: setup-passphrase`)
  - `POST /api/v1/storage/passphrase/rotate` (`X-JOBN-Confirm: rotate-passphrase`)
  - `POST /api/v1/storage/backup/export`
  - `POST /api/v1/storage/backup/restore` (`X-JOBN-Confirm: restore-backup`)
  - `POST /api/v1/storage/wipe` (`X-JOBN-Confirm: wipe-local-data`)
- Status, unlock, setup-adjacent lock controls remain available while locked, behind `X-JOBN-Session`.
- Passphrase-mode process start leaves storage locked until explicit unlock. Auto-key workspaces still auto-unlock.

### Frontend

- New `/settings` route with encryption status, lock/unlock, passphrase setup/rotation, `.jobnbackup` export/restore with explicit confirmation, wipe control, and a no-cloud-recovery notice.
- Navigation link **Ajustes**.
- Shared unlock panel on `/`, `/jobs`, `/matches`, `/documents`, and `/applications` when storage is locked. Passphrase input appears only when passphrase mode is active.
- Passphrases stay in component memory and are cleared after submit. No `localStorage`/`sessionStorage`.

---

## 3. Security Guardrails

- SQLCipher only; zero plaintext SQLite fallback.
- User passphrases are never written to disk, logs, URLs, or browser storage.
- Destructive restore and wipe require `X-JOBN-Confirm`.
- Backup restore validates passphrase and integrity before replacing live files.
- Rotation rekeys SQLCipher, verifies the new passphrase, and restores the previous snapshot on failure.
- Auto-key `storage.key` is removed after a successful upgrade to passphrase mode.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`531 passed, 7 skipped, 1 warning`) |
| `apps/api/tests/test_storage_security.py` | PASS (`10 passed`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`10/10`) |
| `next build` standalone | PASS (`9/9`, includes `/settings`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`9/9`, `settings/index.html` present, `Static export audit passed`) |
| `cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml` | PASS (`4 passed`) |

Covered cases include legacy auto-key restart, passphrase setup, lock/unlock persistence, wrong-passphrase rejection, safe rotation, failed-rotation rollback, backup round-trip, tamper/wrong-passphrase restore rejection, `401` without session, `X-JOBN-Confirm` enforcement, and zero passphrase bytes in workspace files or API responses.

---

## 5. Pending Local Verification

- Physical Windows 11 desktop: configure a user passphrase, lock/unlock, rotate, export `.jobnbackup`, restore with confirmation, and confirm a wrong passphrase is rejected.
- Confirm the packaged sidecar and WebView2 UI never persist the passphrase.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
