# MISSION-20.5 — Pre-Certification Polish Report

- **Mission:** `M20.5` — Pre-Certification Polish
- **Date:** `2026-12-25`
- **Branch:** `cursor/m20-5-pre-cert-polish-129b` (branched from `develop` `2c9cf86`)
- **Implementation commit:** `42e85b95e51c87c7d1370bd15fc0bbee7878088c`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification can prove script syntax/exit codes, `/api/status` `data_dir`, `/settings` source contracts, extension storage boundaries, and automated builds. Physical Windows 11 packaged Desktop path confirmation and unpacked MV3 pairing against an ephemeral sidecar port remain `PENDING_LOCAL_VERIFICATION`.

---

## 1. Executive Summary

MISSION-20.5 is a pre-certification polish pass on `develop` after M20. It does not add product surface beyond three operational gaps that would block Marco's Windows 11 / WSL2 certification:

1. `scripts/verify-wsl2-local.sh` still expected the historical M08 branch and treated `BLOCKED` as exit `0`.
2. Packaged Tauri Desktop stores SQLCipher under `app_local_data_dir()` (`%LOCALAPPDATA%\com.jobn.desktop` on Windows), while older docs still said `%LOCALAPPDATA%\JOBN`.
3. Packaged Desktop disables `/api/session` and binds an ephemeral loopback port, so the MV3 extension needs a clean opt-in pairing path from `/settings`.

Existing Desktop data directories are left in place. Session tokens remain masked until an explicit click and are never written to `localStorage` or `chrome.storage.local`. `manual_only` HITL is unchanged.

---

## 2. Delivered Scope

### WSL2 verification script

- `EXPECTED_BRANCH="${EXPECTED_BRANCH:-develop}"`, still overridable.
- `OVERALL VERDICT: BLOCKED` now exits `2`; `FAIL` remains exit `1`; `PASS` remains exit `0`.

### Desktop data directory visibility

- `lib.rs` continues to pass `app.path().app_local_data_dir()` as `JOBN_DATA_DIR`.
- `/api/status` returns the resolved active `data_dir`.
- Dashboard **Estado local** and `/settings` **Directorio de datos activo** show that exact path.
- Docs now distinguish the packaged Tauri path from the frozen Python fallback `%LOCALAPPDATA%\JOBN`, which applies only when `JOBN_DATA_DIR` is unset.

### Browser extension pairing

- `/settings` **Emparejamiento de la extensión del navegador** shows the active loopback API URL and a masked session token.
- Reveal / copy happens only after an explicit click, with a loopback-only privacy note.
- The MV3 popup still accepts a custom loopback URL plus manual session token for Desktop, keeps the token in `chrome.storage.session`, stores only the non-secret loopback URL in `chrome.storage.local`, and keeps the WSL2 `/api/session` flow on `http://127.0.0.1:8000`.

---

## 3. Security Guardrails

- Zero `dangerouslySetInnerHTML`.
- Session tokens and CVs are not persisted to `localStorage` or `chrome.storage.local`.
- `/api/session` remains disabled in Desktop mode.
- Pairing is loopback-only (`127.0.0.1` / `localhost`).
- `submission_mode = manual_only` is untouched.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `bash scripts/test-verify-wsl2-local.sh` | PASS (`verify-wsl2-local.sh syntax and exit-code checks passed`) |
| Focused `test_m20_5_precert.py` + sidecar/update routes | PASS (`15 passed, 1 warning in 17.97s`) |
| `ruff check apps/api` | PASS (`All checks passed!`) |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`620 passed, 7 skipped, 2 warnings in 144.31s`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS + settings pairing tests | PASS (`18/18`) |
| `pnpm build` standalone | PASS (`12/12` routes, `/settings` 6.82 kB) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`12/12`, `Static export audit passed`) |
| `pnpm --filter jobn-extension typecheck` / `build` / `test` | PASS (`8/8`) |
| `cargo test --locked --manifest-path apps/desktop/src-tauri/Cargo.toml` | PASS (`7 passed`) |
| Live `/settings` browser check on Cloud VM | PASS (resolved `data_dir` visible; token masked until explicit reveal; surrounding routes loaded) |
| `git diff --check` | PASS |

---

## 5. Pending Local Verification

- On Windows 11 / WSL2, run `./scripts/verify-wsl2-local.sh` on `develop` and confirm `BLOCKED` exits non-zero when Ollama is absent.
- On packaged Windows 11 Desktop, confirm `/settings` shows `%LOCALAPPDATA%\com.jobn.desktop` (or the exact resolved `data_dir`) and that existing workspaces still open.
- Pair the unpacked extension against the ephemeral Desktop sidecar using the `/settings` URL and revealed token.
- Confirm WSL2 pairing still works with `http://127.0.0.1:8000` and `/api/session`.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
