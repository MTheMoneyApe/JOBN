# MISSION-20 — Windows Code Signing Pipeline, Tauri Auto-Updater & Safe Migration Report

- **Mission:** `M20` — Installer, Distribution & Updates
- **Date:** `2026-12-25`
- **Branch:** `cursor/m20-windows-signing-updater-f53e` (branched from `develop`)
- **Implementation commit:** `03f427f405b7f60c84cc13f2cd712b2d31cbb7de`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, schema validators, and production Next.js builds. Physical Windows 11 signed-installer checks, live Authenticode verification, and a real signed update/rollback cycle remain `PENDING_LOCAL_VERIFICATION`. JOBN does not claim that current PR or local builds are Authenticode-signed.

---

## 1. Executive Summary

MISSION-20 adds a user-controlled update path and a fail-closed SQLCipher migration guard. Existing workspaces are snapshotted with SHA-256 checksums before Alembic upgrades. If a migration fails, the previous encrypted files are restored automatically. `/settings` now shows app version, schema revision, snapshot prefixes, and honest signing/updater status.

Windows Authenticode signing and Tauri updater signatures are optional release-workflow features. Pull-request CI stays unsigned and does not require paid certificates or updater private keys.

---

## 2. Delivered Scope

### Safe pre-upgrade backup and rollback

- Timestamped snapshots under the local data directory, with SHA-256 manifests and integrity checks.
- Automatic backup before migrating an existing schema that is behind Alembic head `0012`.
- Automatic restore if `_migrate()` fails, without data loss.
- `GET /api/v1/system/update-readiness` and `POST /api/v1/system/pre-upgrade-backup`.

### Tauri v2 updater and Windows release pipeline

- Opt-in update check with signed-manifest verification.
- `latest.json` schema validation and `SHA256SUMS.txt` generation.
- Default desktop config keeps updater artifacts off so existing `Desktop Windows` CI stays green.
- `.github/workflows/release-windows.yml` signs with Azure Artifact Signing or PFX/SignTool when secrets exist, otherwise publishes honestly labeled unsigned artifacts.

### `/settings` Updates & Safe Migration card

- App version, SQLCipher schema revision, one-click pre-upgrade backup, recent snapshot SHA-256 prefixes, and honest Authenticode/updater labels.
- Update install requires explicit confirmation. Text is rendered as React text nodes. No `dangerouslySetInnerHTML`.

---

## 3. Security Guardrails

- Updates are never installed or restarted silently.
- Unverified updates are refused.
- Signing private keys, PFX files, passwords, and updater private keys are not committed.
- Pytest does not make live external network calls.
- Local and CI builds are reported as unsigned.

---

## 4. Verification

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`618 passed, 7 skipped, 2 warnings`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`13/13`) |
| `next build` standalone | PASS (`12/12`, includes `/settings`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`12/12`, `settings/index.html` present) |
| `cargo test` in `apps/desktop/src-tauri/` | PASS (`6 passed`) |

Covered automated cases include pre-upgrade backup creation, SHA-256 checksum verification and tamper detection, simulated migration failure with clean rollback, update-readiness endpoint auth/lock behavior, and updater manifest schema validation.

Physical Windows 11 signed installer and live update/rollback checks remain in `docs/VERIFICATION_DEBT.md` as `PENDING_LOCAL_VERIFICATION`.
