# MISSION-09 — Desktop Application Foundation Report

> **M20.5 path correction:** Packaged Tauri Desktop does **not** store SQLCipher in `%LOCALAPPDATA%\JOBN`. `apps/desktop/src-tauri/src/lib.rs` resolves `app.path().app_local_data_dir()` and passes that directory to the sidecar as `JOBN_DATA_DIR`. With bundle identifier `com.jobn.desktop`, Windows 11 uses `%LOCALAPPDATA%\com.jobn.desktop`. The frozen Python fallback `%LOCALAPPDATA%\JOBN` applies only when `JOBN_DATA_DIR` is unset. Existing Desktop workspaces stay in the Tauri directory; M20.5 exposes the resolved active path in `/settings` and `/api/status`.

- **Mission:** `M09` — Desktop Application Foundation (Checkpoints A–H)
- **Date:** `2026-12-23`
- **Branch:** `feat/m09-desktop-foundation` (branched from `develop` at `71c71b0a95a905885fee9fe454e76c1dc4f5788e`)
- **Base Integration Branch:** `develop` (`71c71b0a95a905885fee9fe454e76c1dc4f5788e`, PR [#8](https://github.com/MTheMoneyApe/JOBN/pull/8) squash-merged)
- **Protected `main`:** Untouched (`origin/main` at `dbbf8258277899d6c3bec4d486deab5922f0d100`)
- **Artifact Classification:** **UNSIGNED PROTOTYPE — NOT A RELEASE**
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_CI_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** This report distinguishes strictly between Cloud Linux VM measurements, Windows GitHub Actions CI (`windows-latest`) results, and physical Windows 11 / 8 GB RAM hardware validation. M09 is **not** `LOCAL_VERIFIED` or `RELEASE_CERTIFIED`.

---

## 1. Executive Summary

MISSION-09 converted JOBN from a developer-run web + Python stack into a self-contained desktop application foundation using **Tauri v2 + WebView2 + Next.js static export + FastAPI sidecar (PyInstaller `onedir`) + SQLCipher**.

All eight checkpoints (A–H) are implemented and verified in Cloud Linux and on GitHub Actions `windows-latest` (Run [`51207414883`](https://github.com/MTheMoneyApe/JOBN/actions/runs/51207414883)), producing an unsigned Windows prototype (`jobn-windows-prototype-unsigned`, NSIS `.exe` and MSI `.msi` installers) with verified SHA-256 checksums, zero regressions across all 504 backend tests and all frontend checks, and zero changes to `main`.

---

## 2. Desktop Architecture

```text
+-------------------------------------------------------------------+
| Tauri v2 Desktop Shell (apps/desktop/src-tauri)                   |
| - Generates 32-byte (64-hex) CSPRNG JOBN_DESKTOP_TOKEN per launch |
| - Resolves JOBN_DATA_DIR -> %LOCALAPPDATA%\JOBN                   |
| - Spawns sidecar with CREATE_NO_WINDOW + Windows Job Object       |
|   (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)                            |
| - Waits for stdout {"event":"ready","port":<port>} + /health 200  |
| - Exposes Tauri IPC command: get_backend_connection               |
+-------------------------------+-----------------------------------+
                                | IPC { apiBaseUrl, sessionToken }
                                v (module-level JS memory only)
+-------------------------------------------------------------------+
| WebView2 / Next.js Static Export (JOBN_DESKTOP_EXPORT=1)          |
| - apps/web/out/ (8/8 static pages, trailingSlash: true)           |
| - Strict CSP: connect-src 'self' http://127.0.0.1:*               |
| - Minimal capabilities: core:default, core:window:default         |
| - Zero tokens in bundle, URLs, localStorage, or sessionStorage    |
+-------------------------------+-----------------------------------+
                                | HTTP 127.0.0.1:<ephemeral_port>
                                | Header: X-JOBN-Session
                                v
+-------------------------------------------------------------------+
| FastAPI Sidecar (PyInstaller onedir: resources/jobn-api/)         |
| - Binds 127.0.0.1:0 (race-free ephemeral socket)                  |
| - Desktop mode: fails closed if JOBN_DESKTOP_TOKEN < 32 chars     |
| - GET /api/session -> 404; DesktopOriginMiddleware + TrustedHost  |
| - SQLCipher mandatory (sqlcipher3-wheels 0.5.7 on Windows)        |
| - Clean shutdown on stdin EOF or process exit (locks storage)     |
+-------------------------------------------------------------------+
```

### Key Architectural Properties

- **Dual-Mode Frontend (`apps/web/next.config.ts`, `apps/web/app/_lib/local-api.ts`):** Setting `JOBN_DESKTOP_EXPORT=1` switches Next.js to `output: "export"` with `trailingSlash: true`, producing static HTML for all 5 routes (`/`, `/jobs`, `/matches`, `/documents`, `/applications`) while preserving `output: "standalone"` for web mode. In Tauri (`"__TAURI_INTERNALS__" in window`), `local-api.ts` fetches `{ apiBaseUrl, sessionToken }` via `get_backend_connection`, validates loopback HTTP, and caches it strictly in module-level JS memory.
- **Fail-Closed Sidecar (`apps/api/jobn_api/sidecar.py`, `main.py`, `config.py`, `storage.py`):** In `desktop` mode, `_resolve_desktop_token` raises `RuntimeError` if `JOBN_DESKTOP_TOKEN` is missing, empty, or `< 32` characters. `GET /api/session` returns `404`, `TrustedHostMiddleware` restricts hosts to `127.0.0.1` and `localhost` (excluding `testserver`), `CORSMiddleware` allows only Tauri origins with `allow_private_network=False`, and `DesktopOriginMiddleware` rejects untrusted `Origin` headers with `403`.
- **SQLCipher Only:** Zero plaintext SQLite fallback. `config.py` resolves `JOBN_DATA_DIR` to `%LOCALAPPDATA%\JOBN` on frozen Windows (`$XDG_DATA_HOME/JOBN` on Linux) and disables `.env` auto-loading when frozen or in `desktop` mode unless `JOBN_ENV_FILE` is explicitly provided.

---

## 3. Technical Decisions

1. **Windows SQLCipher Driver & `VirtualLock` Working-Set Quota Fix (`storage.py`, `pyproject.toml`, `uv.lock`):**
   - Kept `sqlcipher3-binary>=0.5.4,<1` for `sys_platform == 'linux'` and added `sqlcipher3-wheels>=0.5.4,<1` for `sys_platform != 'linux'` (`sqlcipher3-wheels 0.5.7`, bundling SQLCipher 4.12.0).
   - On `windows-latest` CI (Run `51206062276`), `PRAGMA cipher_memory_security=ON` triggered a native `Windows fatal exception: stack overflow` inside `VirtualLock` due to Windows' starved default process working-set quota.
   - **Resolution (`9cc606f`):** Added `_ensure_windows_working_set()` (`SetProcessWorkingSetSize` 256–512 MB) and deferred `PRAGMA cipher_memory_security=ON` until after `SELECT count(*) FROM sqlite_master` in `storage.py`, preserving `cipher_memory_security=ON` without weakening encryption.
2. **Standalone Desktop Cargo Workspace (`apps/desktop/src-tauri/Cargo.toml`):**
   - Declared `[workspace]` in `apps/desktop/src-tauri/Cargo.toml` so the Tauri v2 crate compiles independently without modifying the root `Cargo.toml` (`programs/license-registry`, protected M01 Anchor workspace).
3. **PyInstaller `onedir` Over `onefile` (`apps/api/packaging/jobn_api.spec`, `scripts/build-sidecar.{ps1,sh}`):**
   - Packaged as `onedir` (`apps/api/dist/jobn-api/`) and staged into `apps/desktop/src-tauri/resources/jobn-api/` instead of `onefile`, avoiding per-launch temp extraction latency and reducing antivirus false positives.
   - Switched `apps/api/jobn_api/sidecar.py` to absolute `jobn_api.*` imports (`40f78cc`) so the frozen PyInstaller entrypoint resolves modules cleanly.
   - Kept `console=True` in the spec so `stdin`/`stdout` pipes work reliably for `{"event":"ready","port":...}` and `stdin`-EOF shutdown, while Tauri suppresses the Windows console window via `CREATE_NO_WINDOW`.
4. **Tauri IPC Credential Handoff:**
   - The sidecar token never appears in URLs, CLI arguments, `localStorage`, `sessionStorage`, `IndexedDB`, cookies, or static JS bundles. It is passed only via environment variable from Rust to the child process and returned to the WebView in memory via `get_backend_connection`.

---

## 4. Modified & Added Files

Baseline comparison before this final documentation commit (`git diff --stat develop..HEAD` at `40f78cc`): `30 files changed, 6358 insertions(+), 412 deletions(-)`.

- **Roadmap & Governance:**
  - `docs/ROADMAP.md` (added)
  - `docs/VERIFICATION_DEBT.md` (added in `b7652db`, updated in M09-M4 Part 2)
  - `docs/MISSION-09-DESKTOP-FOUNDATION-REPORT.md` (added in M09-M4 Part 2)
  - `docs/PROJECT_CONTEXT.md` (updated in M09-M4 Part 2)
  - `.gitignore` (added `apps/web/out/`, `apps/desktop/src-tauri/target/`, `apps/api/build/`, `apps/api/dist/`)
- **Frontend (`apps/web`):**
  - `apps/web/next.config.ts` (conditional `JOBN_DESKTOP_EXPORT=1` static export)
  - `apps/web/app/_lib/local-api.ts` (Tauri IPC `get_backend_connection` + loopback validation)
- **Backend & Packaging (`apps/api`):**
  - `apps/api/pyproject.toml`, `uv.lock` (`sqlcipher3-wheels` for non-Linux)
  - `apps/api/jobn_api/config.py` (frozen/desktop mode data dir & `.env` handling)
  - `apps/api/jobn_api/storage.py` (frozen `alembic.ini` resolution & Windows working-set quota fix)
  - `apps/api/jobn_api/main.py` (`create_app()`, fail-closed desktop token, `DesktopOriginMiddleware`, `/api/session` 404 in desktop mode)
  - `apps/api/jobn_api/sidecar.py` (ephemeral `127.0.0.1:0` bind, `ready` stdout event, `stdin` EOF shutdown)
  - `apps/api/packaging/jobn_api.spec` (PyInstaller `onedir` spec)
  - `apps/api/tests/test_desktop_sidecar.py` (desktop security & sidecar tests)
- **Desktop Shell (`apps/desktop/src-tauri`):**
  - `Cargo.toml`, `Cargo.lock`, `build.rs`, `tauri.conf.json`, `capabilities/default.json`
  - `src/main.rs`, `src/lib.rs`
  - `resources/jobn-api/.gitkeep`
  - `icons/32x32.png`, `icons/128x128.png`, `icons/128x128@2x.png`, `icons/icon.png`, `icons/icon.ico`
- **Scripts & CI:**
  - `scripts/build-sidecar.ps1`, `scripts/build-sidecar.sh`, `scripts/smoke-sidecar.py`
  - `.github/workflows/ci.yml`

---

## 5. Commits on `feat/m09-desktop-foundation`

1. `b7652db` — `docs(roadmap): approve M08-M21B roadmap and initialize verification debt`
2. `2026351` — `feat(web): add JOBN_DESKTOP_EXPORT=1 static export and Tauri IPC connection`
3. `ace5467` — `feat(api): add secure desktop sidecar mode and Windows SQLCipher driver`
4. `7785755` — `feat(packaging): add PyInstaller onedir sidecar spec and smoke verifier`
5. `5869d7c` — `feat(desktop): add Tauri v2 desktop shell in apps/desktop`
6. `f7f914e` — `ci(desktop): add static export, Windows sidecar, and Tauri v2 prototype workflow`
7. `1fb6805` — `ci(desktop): install tauri-cli via cargo on windows-latest`
8. `9cc606f` — `fix(storage): raise Windows working-set quota for SQLCipher cipher_memory_security`
9. `26409d1` — `ci(packaging): install pyinstaller via uv --with in build-sidecar.ps1`
10. `40f78cc` — `fix(sidecar): use absolute package imports for PyInstaller entrypoint`
11. *(HEAD)* — `docs(m09): publish desktop foundation report and update context`

---

## 6. PR & CI Status

- **PR #8 (M08 -> `develop`):** Retargeted to `develop` and squash-merged at `71c71b0a95a905885fee9fe454e76c1dc4f5788e` (`2026-12-22T23:54:51Z`).
- **M09 PR (`feat/m09-desktop-foundation` -> `develop`):** Opened as Draft PR against `develop` (unmerged; `main` untouched at `dbbf8258277899d6c3bec4d486deab5922f0d100`).
- **GitHub Actions CI Run [`51207414883`](https://github.com/MTheMoneyApe/JOBN/actions/runs/51207414883):** `completed` / `success` on commit `40f78cc`:
  - `Backend (Ruff & Pytest)` (ID `158165293122`): `success` (`2m1s`)
  - `Frontend (Typecheck, Lint, XSS Tests, Build & Static Export)` (ID `158165293514`): `success` (`52s`)
  - `Desktop Windows (Sidecar & Tauri v2 Prototype)` (ID `158165293481`): `success` (`19m45s`)

---

## 7. Test Results

| Suite / Check | Environment | Result | Details |
|---|---|---|---|
| Backend Pytest (`-c apps/api/pyproject.toml -rs`) | Linux Cloud VM & CI | **PASS** | `504 passed, 6 skipped, 1 warning` (6 skips = opt-in Ollama x4, ElevenLabs x1, Vonage x1) |
| Ruff (`ruff check apps/api`) | Linux Cloud VM & CI | **PASS** | `All checks passed!` |
| TypeScript (`pnpm typecheck`) | Linux Cloud VM & CI | **PASS** | `tsc --noEmit` exit `0` |
| ESLint (`pnpm lint`) | Linux Cloud VM & CI | **PASS** | `eslint .` exit `0` |
| XSS Sanitizer Tests | Linux Cloud VM & CI | **PASS** | `10/10` (`node --test apps/web/app/_lib/job-description.test.mjs`) |
| Next.js Standalone Build | Linux Cloud VM & CI | **PASS** | `8/8` static pages |
| Next.js Static Export (`JOBN_DESKTOP_EXPORT=1`) | Linux Cloud VM & CI | **PASS** | `8/8` static pages (`apps/web/out/`), `0` secret/storage leaks |
| `smoke-sidecar.py` (Python module) | Linux Cloud VM | **PASS** | Fail-closed without token, `/health` 200, `/api/session` 404, 401 w/o token, SQLCipher non-plaintext, persistence across restart |
| `smoke-sidecar.py` (`jobn-api.exe`) | `windows-latest` CI | **PASS** | PyInstaller `onedir` executable verified end-to-end against `smoke-sidecar.py` |
| Targeted Windows SQLCipher/API/Sidecar Pytest | `windows-latest` CI | **PASS** | `test_storage.py`, `test_api.py`, `test_desktop_sidecar.py` (`sqlcipher3-wheels 0.5.7`) |
| Rust `cargo test` (`apps/desktop/src-tauri`) | `windows-latest` CI | **PASS** | Tauri desktop shell unit tests pass |
| `cargo tauri build` | `windows-latest` CI | **PASS** | Built `JOBN_0.1.0_x64_en-US.msi` and `JOBN_0.1.0_x64-setup.exe` |

---

## 8. Windows Artifacts & SHA-256 Checksums

> **UNSIGNED PROTOTYPE — NOT A RELEASE.**
> These binaries and installers are unsigned prototype builds generated on `windows-latest` in GitHub Actions Run [`51207414883`](https://github.com/MTheMoneyApe/JOBN/actions/runs/51207414883). Windows SmartScreen warnings are expected. Commercial code signing and auto-update belong to `M20`.

- **GitHub Actions Artifact:** `jobn-windows-prototype-unsigned` (`88,368,573` bytes, 7-day retention)
- **SHA-256 Checksums:**

```text
0570b54dcdeeb6868261b61fb736351fac03735650a75038dc33fafad4148080  apps/api/dist/jobn-api/jobn-api.exe
d45d5101bde874e00a0935201fcfce0f47c01ef22211445fa4f7adec768492c1  apps/desktop/src-tauri/target/release/bundle/msi/JOBN_0.1.0_x64_en-US.msi
b3dc57fee8bbbe23d41501d7a493d5ae1de048f7f5fff367c75bfc7c37e7064d  apps/desktop/src-tauri/target/release/bundle/nsis/JOBN_0.1.0_x64-setup.exe
```

---

## 9. Installation Instructions (Unsigned Prototype Testing on Windows 11)

1. **Download:** Open GitHub Actions Run [`51207414883`](https://github.com/MTheMoneyApe/JOBN/actions/runs/51207414883) and download the `jobn-windows-prototype-unsigned` artifact archive, then extract it.
2. **Verify SHA-256:** In PowerShell, verify the installer checksum before running:

   ```powershell
   Get-FileHash .\JOBN_0.1.0_x64-setup.exe -Algorithm SHA256
   # Expected: B3DC57FEE8BBBE23D41501D7A493D5AE1DE048F7F5FFF367C75BFC7C37E7064D
   Get-FileHash .\JOBN_0.1.0_x64_en-US.msi -Algorithm SHA256
   # Expected: D45D5101BDE874E00A0935201FCFCE0F47C01EF22211445FA4F7ADEC768492C1
   ```

3. **Install & Launch:** Run `JOBN_0.1.0_x64-setup.exe` (or `JOBN_0.1.0_x64_en-US.msi`). Because the prototype is unsigned, click **More info -> Run anyway** if Windows SmartScreen prompts. Ensure Microsoft Edge WebView2 Evergreen Runtime is present (standard on Windows 11).
4. **Verify Runtime Behavior:**
   - Confirm JOBN opens directly without requiring Python, Node.js, pnpm, uv, Git, or WSL.
   - Verify data is stored under `%LOCALAPPDATA%\JOBN` and persists across app restarts.
   - Close the window and confirm in Task Manager that no orphaned `jobn-api.exe` process remains.

---

## 10. Measured Resource Consumption

### 10.1 Cloud Linux VM Measurements (Measured, Not Simulated)

Measured on the Linux Cloud VM running `python -m jobn_api.sidecar` with `JOBN_DESKTOP_TOKEN` and an isolated temporary `JOBN_DATA_DIR`:

- **Sidecar Startup to `{"event":"ready"}`:** `3747.8 ms`
- **Sidecar Startup to `/health` HTTP 200:** `3819.44 ms`
- **Backend RSS (`ps -o rss=`):** `123,864 KB` (`120.96 MB`)
- **Static Frontend Bundle (`apps/web/out`):** `1.2 MB`

### 10.2 Target Hardware Measurements (Windows 11, Intel i5-1135G7, 8 GB RAM)

- **Native Windows Startup Time:** `VERIFICATION_PENDING`
- **Windows Sidecar (`jobn-api.exe`) RSS:** `VERIFICATION_PENDING`
- **Tauri + WebView2 Desktop RSS:** `VERIFICATION_PENDING`
- **Idle RAM / Peak RAM (with & without Ollama):** `VERIFICATION_PENDING`
- **Installed Disk Usage:** `VERIFICATION_PENDING`

---

## 11. Risks, Blockers & Pending Validations

- **Blockers:** None blocking M09 technical completion.
- **Risks & Caveats:**
  - **Unsigned Binary UX:** SmartScreen will warn users on the unsigned prototype until commercial Authenticode signing is added in `M20`.
  - **8 GB RAM Budget:** WebView2 + `jobn-api.exe` + local Ollama (`qwen3:1.7b`) combined peak memory has not yet been measured on the physical 8 GB target laptop.
  - **Native Windows Edge Cases:** Windows Defender/firewall prompts on loopback or `%LOCALAPPDATA%\JOBN` file-locking behavior require physical Windows 11 validation.
- **Pending Validations:** Tracked in `docs/VERIFICATION_DEBT.md` (`WINDOWS_CI_VERIFIED` achieved for M09 packaging/build; native Windows 11 installation, 8 GB RAM hardware performance, M08 WSL2, Ollama live, ElevenLabs/Vonage/Superteam live, code signing, and commercial certification remain `VERIFICATION_PENDING` / `BLOCKED`).
- **Next Mission:** `M10 — Local AI Runtime & Ollama Management`.
