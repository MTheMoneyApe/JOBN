# JOBN — Release Signing, Tauri Updater & Safe Migration

This document describes how JOBN produces Windows installers, how optional Authenticode and Tauri updater signatures are applied, and how local SQLCipher data is protected before a schema migration.

JOBN never silently restarts, never auto-installs an unverified update, and never claims that a local or CI build is Authenticode-signed.

## Honest signing status

| Build | Authenticode | Updater signatures | Label |
|---|---|---|---|
| Local desktop / PR `Desktop Windows` CI | Not signed | Not produced (`createUpdaterArtifacts: false`) | `Unsigned local/CI build` |
| Release workflow without signing secrets | Not signed | Not produced | Artifact name includes `unsigned` |
| Release workflow with Authenticode secrets | Signed with Azure Artifact Signing or PFX/SignTool | Independent of Authenticode | Artifact name includes `authenticode-signed` |
| Release workflow with Tauri updater secrets | Independent of Authenticode | `latest.json` + `.sig` files | Artifact name includes `updater-signed` |

`GET /api/v1/system/update-readiness` reports `signing.verified: false` unless a packaged Windows binary actually passes `WinVerifyTrust`. Environment variables alone never flip the status to signed.

## Windows Authenticode setup

Release signing is optional and lives only in `.github/workflows/release-windows.yml`. Pull-request CI does **not** require paid certificates.

### Azure Artifact Signing (Trusted Signing)

Configure these GitHub Secrets:

- `AZURE_CLIENT_ID`
- `AZURE_TENANT_ID`
- `AZURE_CLIENT_SECRET`
- `AZURE_SUBSCRIPTION_ID`
- `AZURE_TRUSTED_SIGNING_ENDPOINT`
- `AZURE_TRUSTED_SIGNING_ACCOUNT`
- `AZURE_TRUSTED_SIGNING_CERT_PROFILE`

When all seven are present, the release workflow logs into Azure and signs `.exe` / `.msi` outputs.

### PFX / SignTool

If Azure secrets are absent, the workflow can sign with:

- `WINDOWS_CERTIFICATE` — base64-encoded PFX
- `WINDOWS_CERTIFICATE_PASSWORD`

The PFX is written only to the runner temp directory and deleted after `signtool sign` / `signtool verify /pa`. Never commit PFX files, passwords, or certificate private keys.

If neither Authenticode path is configured, the workflow still builds installers, writes `SIGNING_STATUS.txt` with `authenticode=unsigned`, and uploads honestly labeled artifacts.

## Tauri updater keypair setup

Tauri updater signatures are separate from Authenticode.

1. Generate a keypair locally. Do **not** commit the private key:

```bash
cargo tauri signer generate -w ~/.tauri/jobn.key
```

2. Store the private key as GitHub Secret `TAURI_SIGNING_PRIVATE_KEY`. If the key is password-protected, also store `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`.
3. Store the public key as GitHub Secret `TAURI_UPDATER_PUBKEY`. The public key is not secret, but it is injected only at release time so PR builds stay updater-inactive.
4. The release workflow writes a temporary `tauri.release.conf.json` overlay with:
   - `bundle.createUpdaterArtifacts: true`
   - `plugins.updater.pubkey`
   - HTTPS endpoint `https://github.com/MTheMoneyApe/JOBN/releases/latest/download/latest.json`
   - Windows `installMode: basicUi`

Default `apps/desktop/src-tauri/tauri.conf.json` keeps `createUpdaterArtifacts: false`, so `cargo tauri build` in the existing `Desktop Windows` CI job does not require updater private keys.

`scripts/generate_update_manifest.py` validates the Tauri v2 `latest.json` schema (`version`, HTTPS `url`, inline `signature`) and writes `SHA256SUMS.txt`. It never reads private keys.

## User-in-control updates

- Update checks are opt-in from `/settings`.
- The desktop shell verifies updater signatures through `tauri-plugin-updater` before offering an install.
- Installation requires an explicit confirmation checkbox and `install_update({ confirmed: true })`.
- JOBN does not auto-restart after a check. After a confirmed install, the user restarts when ready.
- If the updater is not configured, `/settings` reports `not_configured` and refuses to install anything.

## Safe pre-upgrade backup and rollback

Before Alembic migrates an existing SQLCipher workspace:

1. JOBN checkpoints the database.
2. It runs `PRAGMA integrity_check`.
3. It copies `career.db` and key/salt/metadata files into `preupgrade-backups/<timestamp>-<id>/`.
4. It writes a manifest containing the SHA-256 of `career.db`.
5. It re-reads the snapshot and verifies every checksum.

If the migration fails, JOBN restores the snapshot automatically and leaves storage locked so the previous schema and user data remain intact.

Manual controls:

- `GET /api/v1/system/update-readiness` — app version, current vs head Alembic revision, recent snapshots, honest signing/updater status.
- `POST /api/v1/system/pre-upgrade-backup` — one-click checksummed snapshot. Requires an unlocked workspace.

`/settings` shows the **Updates & Safe Migration** card with version, schema revision, snapshot SHA-256 prefixes, and honest signing/updater labels.

## Upgrade / rollback verification checklist

Cloud / CI:

1. `pytest` covers snapshot creation, SHA-256 verification, simulated migration failure with rollback, update-readiness, and `latest.json` schema validation.
2. `cargo test` covers Tauri `latest.json` acceptance and rejection of HTTP URLs or path-like signatures.
3. PR CI remains green without Authenticode or updater secrets.

Physical Windows 11 (`PENDING_LOCAL_VERIFICATION`):

1. Install an unsigned CI artifact and confirm SmartScreen / JOBN both report unsigned status honestly.
2. After commercial signing is configured, install a signed `.exe`/`.msi` and confirm `signtool verify /pa`.
3. Create data, trigger a pre-upgrade backup from `/settings`, and confirm the SHA-256 prefix.
4. Check for updates only after clicking **Buscar actualizaciones firmadas**. Confirm JOBN does not restart on its own.
5. If a signed update is offered, install only after the confirmation checkbox.
6. After upgrade, unlock SQLCipher and confirm profiles, jobs, documents, and applications remain present.
7. If a migration is interrupted, confirm the automatic restore returns the previous encrypted workspace.

## Related files

- `apps/api/jobn_api/preupgrade_backup.py`
- `apps/api/jobn_api/system_router.py`
- `apps/desktop/src-tauri/src/updater.rs`
- `.github/workflows/release-windows.yml`
- `scripts/generate_update_manifest.py`
- `docs/VERIFICATION_DEBT.md`
