"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useI18n } from "../_components/app-preferences-provider";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import {
  bootstrapLocalSession,
  getLocalApiBaseUrl,
  invokeDesktopCommand,
  isDesktopRuntime,
  localFetch,
} from "../_lib/local-api";

type PreupgradeSnapshot = {
  id: string;
  created_at: string;
  reason?: string | null;
  schema_revision?: string | null;
  database_sha256_prefix: string;
  integrity?: string | null;
};

type UpdateReadiness = {
  app_version: string;
  storage_locked: boolean;
  schema: {
    current_revision: string | null;
    head_revision: string;
    migration_required: boolean | null;
  };
  signing: {
    authenticode_status: string;
    label: string;
    verified: boolean;
  };
  updater: {
    configured: boolean;
    status: string;
    auto_install: boolean;
    auto_restart: boolean;
    user_in_control: boolean;
  };
  recent_preupgrade_snapshots: PreupgradeSnapshot[];
};

type UpdateCheckResult = {
  configured: boolean;
  available: boolean;
  currentVersion: string;
  latestVersion?: string | null;
  notes?: string | null;
  signatureVerified: boolean;
  message: string;
};

type SystemRuntimeStatus = {
  mode?: string;
  data_dir?: string;
};

function maskSessionToken(value: string): string {
  if (!value) return "";
  return "•".repeat(Math.min(Math.max(value.length, 12), 32));
}

function messageFrom(value: unknown): string {
  if (typeof value === "object" && value) {
    const payload = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
  }
  return "La operación no pudo completarse.";
}

export default function SettingsPage() {
  const { locale, t } = useI18n();
  const [token, setToken] = useState("");
  const [status, setStatus] = useState<StorageSecurityStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [unlockError, setUnlockError] = useState("");
  const [setupPassphrase, setSetupPassphrase] = useState("");
  const [setupConfirm, setSetupConfirm] = useState("");
  const [currentPassphrase, setCurrentPassphrase] = useState("");
  const [newPassphrase, setNewPassphrase] = useState("");
  const [newConfirm, setNewConfirm] = useState("");
  const [backupPassphrase, setBackupPassphrase] = useState("");
  const [backupConfirm, setBackupConfirm] = useState("");
  const [restorePassphrase, setRestorePassphrase] = useState("");
  const [restoreWorkspacePassphrase, setRestoreWorkspacePassphrase] = useState("");
  const [restoreFile, setRestoreFile] = useState<File | null>(null);
  const [restoreConfirmed, setRestoreConfirmed] = useState(false);
  const [wipeConfirmed, setWipeConfirmed] = useState(false);
  const [readiness, setReadiness] = useState<UpdateReadiness | null>(null);
  const [updateCheck, setUpdateCheck] = useState<UpdateCheckResult | null>(null);
  const [installConfirmed, setInstallConfirmed] = useState(false);
  const [dataDir, setDataDir] = useState("");
  const [runtimeMode, setRuntimeMode] = useState("");
  const [apiBaseUrl, setApiBaseUrl] = useState("");
  const [tokenRevealed, setTokenRevealed] = useState(false);

  async function request<T>(path: string, init: RequestInit = {}, session = token): Promise<T> {
    const headers = new Headers(init.headers);
    if (session) headers.set("X-JOBN-Session", session);
    if (init.body && !(init.body instanceof FormData)) {
      headers.set("Content-Type", "application/json");
    }
    const response = await localFetch(path, { ...init, headers });
    if (!response.ok) {
      let payload: unknown = null;
      try {
        payload = await response.json();
      } catch {
        /* HTTP status remains explicit. */
      }
      throw new Error(`${messageFrom(payload)} (HTTP ${response.status})`);
    }
    if (response.status === 204) return undefined as T;
    const contentType = response.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      return response.json() as Promise<T>;
    }
    return undefined as T;
  }

  async function refreshStatus(session = token) {
    const next = await request<StorageSecurityStatus>("/api/v1/storage/status", {}, session);
    setStatus(next);
    return next;
  }

  async function refreshReadiness(session = token) {
    const next = await request<UpdateReadiness>("/api/v1/system/update-readiness", {}, session);
    setReadiness(next);
    return next;
  }

  async function refreshRuntime(session = token) {
    const next = await request<SystemRuntimeStatus>("/api/status", {}, session);
    setDataDir(typeof next.data_dir === "string" ? next.data_dir : "");
    setRuntimeMode(typeof next.mode === "string" ? next.mode : "");
    return next;
  }

  useEffect(() => {
    void (async () => {
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        setApiBaseUrl(await getLocalApiBaseUrl());
        await refreshStatus(sessionToken);
        await refreshReadiness(sessionToken);
        await refreshRuntime(sessionToken);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : t("dashboard.backendUnavailable"));
      }
    })();
    // Initial local bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Error inesperado.");
    } finally {
      setBusy(false);
    }
  }

  async function unlockWorkspace(passphrase?: string) {
    setBusy(true);
    setUnlockError("");
    try {
      await request("/api/v1/storage/unlock", {
        method: "POST",
        body: passphrase ? JSON.stringify({ passphrase }) : undefined,
      });
      await refreshStatus();
      await refreshReadiness();
      await refreshRuntime();
      setNotice("Almacenamiento desbloqueado.");
    } catch (reason) {
      setUnlockError(reason instanceof Error ? reason.message : "No se pudo desbloquear.");
    } finally {
      setBusy(false);
    }
  }

  async function lockWorkspace() {
    await run(async () => {
      await request("/api/v1/storage/lock", { method: "POST" });
      await refreshStatus();
      await refreshReadiness();
      await refreshRuntime();
      setNotice("Almacenamiento bloqueado.");
    });
  }

  function setupWorkspacePassphrase(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const passphrase = setupPassphrase;
    const confirm = setupConfirm;
    setSetupPassphrase("");
    setSetupConfirm("");
    void run(async () => {
      await request("/api/v1/storage/passphrase/setup", {
        method: "POST",
        headers: { "X-JOBN-Confirm": "setup-passphrase" },
        body: JSON.stringify({ passphrase, confirm_passphrase: confirm }),
      });
      await refreshStatus();
      setNotice("Frase de acceso configurada. JOBN no guarda esta frase en disco.");
    });
  }

  function rotateWorkspacePassphrase(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const current = currentPassphrase;
    const next = newPassphrase;
    const confirm = newConfirm;
    setCurrentPassphrase("");
    setNewPassphrase("");
    setNewConfirm("");
    void run(async () => {
      await request("/api/v1/storage/passphrase/rotate", {
        method: "POST",
        headers: { "X-JOBN-Confirm": "rotate-passphrase" },
        body: JSON.stringify({
          current_passphrase: current,
          new_passphrase: next,
          confirm_passphrase: confirm,
        }),
      });
      await refreshStatus();
      setNotice("Frase de acceso rotada. La frase anterior ya no desbloquea el espacio.");
    });
  }

  function exportBackup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const passphrase = backupPassphrase;
    const confirm = backupConfirm;
    setBackupPassphrase("");
    setBackupConfirm("");
    void run(async () => {
      const headers = new Headers();
      headers.set("X-JOBN-Session", token);
      headers.set("Content-Type", "application/json");
      const response = await localFetch("/api/v1/storage/backup/export", {
        method: "POST",
        headers,
        body: JSON.stringify({ passphrase, confirm_passphrase: confirm }),
      });
      if (!response.ok) {
        let payload: unknown = null;
        try {
          payload = await response.json();
        } catch {
          /* HTTP status remains explicit. */
        }
        throw new Error(`${messageFrom(payload)} (HTTP ${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "jobn-workspace.jobnbackup";
      anchor.click();
      URL.revokeObjectURL(url);
      setNotice("Copia de seguridad cifrada descargada. Conserva la frase de la copia.");
    });
  }

  function restoreBackup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!restoreFile || !restoreConfirmed) return;
    const file = restoreFile;
    const backup = restorePassphrase;
    const workspace = restoreWorkspacePassphrase;
    setRestorePassphrase("");
    setRestoreWorkspacePassphrase("");
    setRestoreFile(null);
    setRestoreConfirmed(false);
    void run(async () => {
      const body = new FormData();
      body.set("backup", file);
      body.set("backup_passphrase", backup);
      if (workspace) body.set("workspace_passphrase", workspace);
      await request("/api/v1/storage/backup/restore", {
        method: "POST",
        headers: { "X-JOBN-Confirm": "restore-backup" },
        body,
      });
      await refreshStatus();
      setNotice("Copia restaurada. Revisa el espacio local antes de continuar.");
    });
  }

  function wipeLocalData() {
    if (!wipeConfirmed) return;
    setWipeConfirmed(false);
    void run(async () => {
      await request("/api/v1/storage/wipe", {
        method: "POST",
        headers: { "X-JOBN-Confirm": "wipe-local-data" },
      });
      await refreshStatus();
      setNotice(t("settings.noticeWiped"));
    });
  }

  async function createPreupgradeBackup() {
    await run(async () => {
      await request("/api/v1/system/pre-upgrade-backup", { method: "POST" });
      await refreshReadiness();
      setNotice(t("settings.noticePreUpdateBackup"));
    });
  }

  async function checkForUpdates() {
    await run(async () => {
      if (!isDesktopRuntime()) {
        throw new Error(
          locale === "en"
            ? "Signed update checks are only available in JOBN Desktop."
            : "La comprobación de actualizaciones verificadas solo está disponible en JOBN Desktop.",
        );
      }
      const result = await invokeDesktopCommand<UpdateCheckResult>("check_for_updates");
      setUpdateCheck(result);
      setInstallConfirmed(false);
      setNotice(result.message);
    });
  }

  async function installConfirmedUpdate() {
    if (!installConfirmed) return;
    await run(async () => {
      if (!isDesktopRuntime()) {
        throw new Error(
          locale === "en"
            ? "Installing updates is only available in JOBN Desktop."
            : "La instalación de actualizaciones solo está disponible en JOBN Desktop.",
        );
      }
      const result = await invokeDesktopCommand<UpdateCheckResult>("install_update", {
        confirmed: true,
      });
      setUpdateCheck(result);
      setInstallConfirmed(false);
      setNotice(result.message);
    });
  }

  async function copyText(value: string, successNotice: string) {
    if (!value) return;
    await run(async () => {
      await navigator.clipboard.writeText(value);
      setNotice(successNotice);
    });
  }

  const locked = status ? !status.unlocked : false;
  const maskedToken = maskSessionToken(token);

  return (
    <div className="jobs-shell settings-shell">
      <header className="jobs-intro">
        <p className="eyebrow">{t("settings.kicker")}</p>
        <h1 id="settings-heading" tabIndex={-1}>
          {t("settings.title")}
        </h1>
        <p className="lede">{t("settings.subtitle")}</p>
      </header>

      <div className="announcer" role="status" aria-live="polite">
        {notice}
      </div>
      {error ? (
        <div className="error-banner" role="alert">
          <strong>{t("dashboard.errorPrefix")}</strong> {error}
        </div>
      ) : null}
      {busy ? <progress aria-label={t("dashboard.busyProgress")} /> : null}

      {locked ? (
        <StorageUnlockPanel
          status={status}
          busy={busy}
          error={unlockError}
          onUnlock={unlockWorkspace}
        />
      ) : null}

      <section className="panel" aria-labelledby="encryption-status-title">
        <h2 id="encryption-status-title">{t("settings.securityHeading")}</h2>
        {!status ? (
          <progress aria-label={t("dashboard.busyProgress")} />
        ) : (
          <dl className="status-list">
            <div>
              <dt>{t("settings.securityEncryptedLabel")}</dt>
              <dd data-state="ok">{t("settings.securityEncryptedValue")}</dd>
            </div>
            <div>
              <dt>{t("settings.statusLabel")}</dt>
              <dd data-state={status.unlocked ? "ok" : "warn"}>
                {status.unlocked ? t("settings.statusUnlocked") : t("settings.statusLocked")}
              </dd>
            </div>
            <div>
              <dt>{t("settings.modeLabel")}</dt>
              <dd>
                {status.passphrase_configured
                  ? t("settings.modePassphrase")
                  : t("settings.modeAutoKey")}
              </dd>
            </div>
            <div>
              <dt>{t("settings.recoveryLabel")}</dt>
              <dd>{t("settings.recoveryNone")}</dd>
            </div>
          </dl>
        )}
        <p className="privacy-note">
          <strong>{t("settings.noRecoveryStrong")}</strong> {t("settings.noRecoveryBody")}
        </p>
        {status?.unlocked ? (
          <button type="button" onClick={() => void lockWorkspace()} disabled={busy}>
            {t("settings.lockButton")}
          </button>
        ) : null}
      </section>

      {status?.unlocked && !status.passphrase_configured ? (
        <section className="panel" aria-labelledby="setup-passphrase-title">
          <h2 id="setup-passphrase-title">{t("settings.passphraseSetupTitle")}</h2>
          <p>{t("settings.passphraseSetupBody")}</p>
          <form onSubmit={setupWorkspacePassphrase}>
            <div className="field">
              <label htmlFor="setup-passphrase">{t("settings.passphraseNewLabel")}</label>
              <input
                id="setup-passphrase"
                type="password"
                autoComplete="new-password"
                minLength={12}
                required
                value={setupPassphrase}
                onChange={(event) => setSetupPassphrase(event.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="setup-passphrase-confirm">{t("settings.passphraseConfirmLabel")}</label>
              <input
                id="setup-passphrase-confirm"
                type="password"
                autoComplete="new-password"
                minLength={12}
                required
                value={setupConfirm}
                onChange={(event) => setSetupConfirm(event.target.value)}
              />
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {t("settings.passphraseActivateBtn")}
            </button>
          </form>
        </section>
      ) : null}

      {status?.unlocked && status.passphrase_configured ? (
        <section className="panel" aria-labelledby="rotate-passphrase-title">
          <h2 id="rotate-passphrase-title">{t("settings.passphraseRotateTitle")}</h2>
          <p>{t("settings.passphraseRotateBody")}</p>
          <form onSubmit={rotateWorkspacePassphrase}>
            <div className="field">
              <label htmlFor="current-passphrase">{t("settings.passphraseCurrentLabel")}</label>
              <input
                id="current-passphrase"
                type="password"
                autoComplete="current-password"
                required
                value={currentPassphrase}
                onChange={(event) => setCurrentPassphrase(event.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="new-passphrase">{t("settings.passphraseNewLabel")}</label>
              <input
                id="new-passphrase"
                type="password"
                autoComplete="new-password"
                minLength={12}
                required
                value={newPassphrase}
                onChange={(event) => setNewPassphrase(event.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="new-passphrase-confirm">{t("settings.passphraseConfirmNewLabel")}</label>
              <input
                id="new-passphrase-confirm"
                type="password"
                autoComplete="new-password"
                minLength={12}
                required
                value={newConfirm}
                onChange={(event) => setNewConfirm(event.target.value)}
              />
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {t("settings.passphraseRotateBtn")}
            </button>
          </form>
        </section>
      ) : null}

      {status?.unlocked ? (
        <section className="panel" aria-labelledby="backup-export-title">
          <h2 id="backup-export-title">{t("settings.exportBackupHeading")}</h2>
          <p>{t("settings.exportBackupBody")}</p>
          <form onSubmit={exportBackup}>
            <div className="field">
              <label htmlFor="backup-passphrase">{t("settings.backupPassphraseLabel")}</label>
              <input
                id="backup-passphrase"
                type="password"
                autoComplete="new-password"
                minLength={12}
                required
                value={backupPassphrase}
                onChange={(event) => setBackupPassphrase(event.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="backup-passphrase-confirm">
                {t("settings.backupPassphraseConfirmLabel")}
              </label>
              <input
                id="backup-passphrase-confirm"
                type="password"
                autoComplete="new-password"
                minLength={12}
                required
                value={backupConfirm}
                onChange={(event) => setBackupConfirm(event.target.value)}
              />
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {t("settings.exportBackupBtn")}
            </button>
          </form>
        </section>
      ) : null}

      <section className="panel" aria-labelledby="backup-restore-title">
        <h2 id="backup-restore-title">{t("settings.restoreBackupHeading")}</h2>
        <p>{t("settings.restoreBackupBody")}</p>
        <form onSubmit={restoreBackup}>
          <div className="field">
            <label htmlFor="restore-file">{t("settings.restoreFileLabel")}</label>
            <input
              id="restore-file"
              type="file"
              accept=".jobnbackup,application/octet-stream"
              required
              onChange={(event) => setRestoreFile(event.target.files?.[0] ?? null)}
            />
          </div>
          <div className="field">
            <label htmlFor="restore-passphrase">{t("settings.backupPassphraseLabel")}</label>
            <input
              id="restore-passphrase"
              type="password"
              autoComplete="off"
              minLength={12}
              required
              value={restorePassphrase}
              onChange={(event) => setRestorePassphrase(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="restore-workspace-passphrase">
              {t("settings.restoreWorkspacePassphraseLabel")}
            </label>
            <input
              id="restore-workspace-passphrase"
              type="password"
              autoComplete="off"
              value={restoreWorkspacePassphrase}
              onChange={(event) => setRestoreWorkspacePassphrase(event.target.value)}
            />
          </div>
          <label className="checks">
            <input
              type="checkbox"
              checked={restoreConfirmed}
              onChange={(event) => setRestoreConfirmed(event.target.checked)}
            />
            {t("settings.restoreConfirmLabel")}
          </label>
          <button className="danger" type="submit" disabled={busy || !restoreConfirmed}>
            {t("settings.restoreBackupBtn")}
          </button>
        </form>
      </section>

      <section className="panel" aria-labelledby="updates-title">
        <h2 id="updates-title">{t("settings.updatesHeading")}</h2>
        <p>{t("settings.updatesIntro")}</p>
        {!readiness ? (
          <progress aria-label={t("dashboard.busyProgress")} />
        ) : (
          <dl className="status-list">
            <div>
              <dt>{t("settings.appVersionLabel")}</dt>
              <dd>{readiness.app_version}</dd>
            </div>
            <div>
              <dt>{t("settings.updaterLabel")}</dt>
              <dd>
                {readiness.updater.configured
                  ? t("settings.updaterConfigured")
                  : t("settings.updaterNotConfigured")}
              </dd>
            </div>
          </dl>
        )}
        <div className="actions">
          {status?.unlocked ? (
            <button type="button" onClick={() => void createPreupgradeBackup()} disabled={busy}>
              {t("settings.createPreUpdateBackup")}
            </button>
          ) : null}
          <button type="button" onClick={() => void checkForUpdates()} disabled={busy}>
            {t("settings.checkUpdates")}
          </button>
        </div>
        {!status?.unlocked ? <p className="hint">{t("settings.unlockForBackup")}</p> : null}
        <p className="hint">
          {readiness?.recent_preupgrade_snapshots.length
            ? t("settings.snapshotsCount", {
                count: readiness.recent_preupgrade_snapshots.length,
              })
            : t("settings.snapshotsEmpty")}
        </p>
        {updateCheck?.available ? (
          <>
            <p>
              {t("settings.updateAvailable", {
                version: updateCheck.latestVersion ?? "",
              })}
              {updateCheck.signatureVerified ? t("settings.updateVerifiedSuffix") : ""}.
              {updateCheck.notes ? ` ${updateCheck.notes}` : ""}
            </p>
            <label className="checks">
              <input
                type="checkbox"
                checked={installConfirmed}
                onChange={(event) => setInstallConfirmed(event.target.checked)}
              />
              {t("settings.updateConfirmInstall")}
            </label>
            <button
              className="primary"
              type="button"
              disabled={busy || !installConfirmed}
              onClick={() => void installConfirmedUpdate()}
            >
              {t("settings.updateInstallBtn")}
            </button>
          </>
        ) : null}
      </section>

      <section className="panel" aria-labelledby="licensing-settings-title">
        <h2 id="licensing-settings-title">{t("settings.licenseHeading")}</h2>
        <p>{t("settings.licenseBody")}</p>
        <div className="actions">
          <Link className="button-link" href="/licensing">
            {t("settings.openLicensing")}
          </Link>
        </div>
      </section>

      <section className="panel" aria-labelledby="wipe-title">
        <h2 id="wipe-title">{t("settings.dangerZoneHeading")}</h2>
        <p>{t("settings.dangerZoneBody")}</p>
        <label className="checks">
          <input
            type="checkbox"
            checked={wipeConfirmed}
            onChange={(event) => setWipeConfirmed(event.target.checked)}
          />
          {t("settings.dangerConfirmLabel")}
        </label>
        <button
          className="danger"
          type="button"
          disabled={busy || !wipeConfirmed}
          onClick={wipeLocalData}
        >
          {t("settings.dangerWipeBtn")}
        </button>
      </section>

      <details className="diagnostics-accordion">
        <summary>
          <span>{t("settings.diagnosticsTitle")}</span>
          <span className="diagnostics-summary-hint">{t("settings.diagnosticsSummary")}</span>
        </summary>

        <div className="diagnostics-body">
          <section className="diagnostics-section" aria-labelledby="runtime-paths-title">
            <h3 id="runtime-paths-title">
              {locale === "en" ? "Active data directory" : "Directorio de datos activo"}
            </h3>
            <p>
              {locale === "en" ? (
                <>
                  This is the resolved path currently used by the local engine. In packaged
                  JOBN Desktop, Tauri passes <code className="diag-code">app_local_data_dir()</code>{" "}
                  to the sidecar; on Windows 11 this resolves to{" "}
                  <code className="diag-code path-code">%LOCALAPPDATA%\com.jobn.desktop</code>.
                </>
              ) : (
                <>
                  Esta es la ruta resuelta que usa el motor local ahora mismo. En JOBN Desktop
                  empaquetado, Tauri pasa <code className="diag-code">app_local_data_dir()</code>{" "}
                  al sidecar; en Windows 11 eso corresponde a{" "}
                  <code className="diag-code path-code">%LOCALAPPDATA%\com.jobn.desktop</code>.
                </>
              )}
            </p>
            {!dataDir ? (
              <progress
                aria-label={
                  locale === "en"
                    ? "Loading active data directory"
                    : "Cargando directorio de datos activo"
                }
              />
            ) : (
              <dl className="status-list">
                <div>
                  <dt>{locale === "en" ? "Active path" : "Ruta activa"}</dt>
                  <dd className="min-w-0 max-w-full">
                    <code className="diag-code path-code" title={dataDir}>
                      {dataDir}
                    </code>
                  </dd>
                </div>
                <div>
                  <dt>{locale === "en" ? "Runtime mode" : "Modo"}</dt>
                  <dd>{runtimeMode || (isDesktopRuntime() ? "desktop" : "lite")}</dd>
                </div>
              </dl>
            )}
            <p className="privacy-note">
              {locale === "en" ? (
                <>
                  The frozen sidecar fallback (<code className="diag-code path-code">%LOCALAPPDATA%\JOBN</code>)
                  only applies when <code className="diag-code">JOBN_DATA_DIR</code> is unset. JOBN
                  Desktop never moves existing encrypted workspaces.
                </>
              ) : (
                <>
                  El valor de reserva del sidecar congelado (
                  <code className="diag-code path-code">%LOCALAPPDATA%\JOBN</code>) solo aplica si{" "}
                  <code className="diag-code">JOBN_DATA_DIR</code> no está definido. JOBN Desktop
                  no mueve espacios cifrados existentes.
                </>
              )}
            </p>
          </section>

          <section className="diagnostics-section" aria-labelledby="updates-migration-title">
            <h3 id="updates-migration-title">
              {locale === "en"
                ? "Updates, encryption & safe migrations"
                : "Actualizaciones y migración segura"}
            </h3>
            <p>
              {locale === "en"
                ? "Before migrating the SQLCipher schema, JOBN creates a local snapshot with a SHA-256 checksum. Local AI runs sequentially for 8 GB RAM compatibility (keep_alive: 0, auto_pull: false)."
                : "Antes de migrar el esquema SQLCipher se crea una copia local con checksum SHA-256. La IA local se ejecuta de forma secuencial para compatibilidad con 8 GB de RAM (keep_alive: 0, auto_pull: false)."}
            </p>
            <dl className="status-list">
              <div>
                <dt>{locale === "en" ? "Encryption engine" : "Motor de cifrado"}</dt>
                <dd data-state="ok">SQLCipher</dd>
              </div>
              <div>
                <dt>{locale === "en" ? "Key derivation" : "Derivación"}</dt>
                <dd>{status?.kdf ?? "scrypt"}</dd>
              </div>
              {readiness ? (
                <>
                  <div>
                    <dt>{locale === "en" ? "SQLCipher revision" : "Revisión SQLCipher"}</dt>
                    <dd>
                      {readiness.schema.current_revision ??
                        (locale === "en" ? "locked" : "bloqueada")}
                      {" / "}
                      {readiness.schema.head_revision}
                    </dd>
                  </div>
                  <div>
                    <dt>{locale === "en" ? "Authenticode signature" : "Firma Authenticode"}</dt>
                    <dd data-state={readiness.signing.verified ? "ok" : "warn"}>
                      {readiness.signing.label}
                    </dd>
                  </div>
                </>
              ) : null}
              <div>
                <dt>{locale === "en" ? "Local AI guardrails" : "Guardarraíles IA local"}</dt>
                <dd>
                  <code className="diag-code">keep_alive: 0</code>{" "}
                  <code className="diag-code">auto_pull: false</code>
                </dd>
              </div>
            </dl>
            <p className="privacy-note">
              {locale === "en"
                ? "Local and CI builds remain Unsigned (no Authenticode certificate). JOBN never claims an installer is signed without real verification."
                : "Las compilaciones locales y de CI permanecen sin firma Authenticode (Unsigned). JOBN no afirma que un instalador esté firmado salvo verificación real."}
            </p>
            {readiness?.recent_preupgrade_snapshots.length ? (
              <ul className="diagnostics-snapshots">
                {readiness.recent_preupgrade_snapshots.map((snapshot) => (
                  <li key={snapshot.id}>
                    {snapshot.created_at} · {locale === "en" ? "schema" : "esquema"}{" "}
                    {snapshot.schema_revision ?? (locale === "en" ? "unknown" : "desconocido")} ·{" "}
                    SHA-256{" "}
                    <code className="diag-code path-code">{snapshot.database_sha256_prefix}</code>
                  </li>
                ))}
              </ul>
            ) : null}
          </section>

          <section className="diagnostics-section" aria-labelledby="extension-pairing-title">
            <h3 id="extension-pairing-title">
              {locale === "en"
                ? "Browser extension pairing"
                : "Emparejamiento de la extensión del navegador"}
            </h3>
            <p>
              {locale === "en" ? (
                <>
                  Copy the loopback URL and, only when requested, the session token to connect the
                  unpacked MV3 extension to this local engine. In packaged Desktop the port is
                  ephemeral and changes on every launch, so recopy the current URL and token after
                  restarting JOBN. In WSL2 the extension can continue using{" "}
                  <code className="diag-code">http://127.0.0.1:8000</code> and{" "}
                  <code className="diag-code">/api/session</code>.
                </>
              ) : (
                <>
                  Copia la URL loopback y, solo si lo pides, el token de sesión para cargar la
                  extensión MV3 unpacked contra este motor local. En Desktop empaquetado el puerto
                  es efímero y cambia en cada arranque, así que vuelve a copiar la URL y el token
                  actuales después de reiniciar JOBN. En WSL2 la extensión puede seguir usando{" "}
                  <code className="diag-code">http://127.0.0.1:8000</code> y{" "}
                  <code className="diag-code">/api/session</code>.
                </>
              )}
            </p>
            <dl className="status-list">
              <div>
                <dt>{locale === "en" ? "Active loopback URL" : "URL loopback activa"}</dt>
                <dd className="min-w-0 max-w-full">
                  <code className="diag-code path-code">
                    {apiBaseUrl || "http://127.0.0.1:8000"}
                  </code>
                </dd>
              </div>
              <div>
                <dt>{locale === "en" ? "Session token" : "Token de sesión"}</dt>
                <dd className="min-w-0 max-w-full">
                  <code className="diag-code path-code">
                    {token
                      ? (tokenRevealed ? token : maskedToken)
                      : locale === "en"
                        ? "session not started"
                        : "sesión no iniciada"}
                  </code>
                </dd>
              </div>
            </dl>
            <div className="button-row">
              <button
                type="button"
                disabled={busy || !apiBaseUrl}
                onClick={() =>
                  void copyText(
                    apiBaseUrl,
                    locale === "en"
                      ? "Loopback URL copied. Paste it into the extension."
                      : "URL loopback copiada. Pégala en la extensión.",
                  )
                }
              >
                {locale === "en" ? "Copy loopback URL" : "Copiar URL loopback"}
              </button>
              <button
                type="button"
                disabled={busy || !token}
                onClick={() => setTokenRevealed((current) => !current)}
              >
                {tokenRevealed
                  ? locale === "en"
                    ? "Hide session token"
                    : "Ocultar token de sesión"
                  : locale === "en"
                    ? "Reveal / Copy session token for extension"
                    : "Revelar / Copiar token de sesión para la extensión"}
              </button>
              <button
                type="button"
                disabled={busy || !token || !tokenRevealed}
                onClick={() =>
                  void copyText(
                    token,
                    locale === "en"
                      ? "Token copied. Paste it into the extension; do not save it to disk."
                      : "Token copiado. Pégalo en la extensión; no lo guardes en disco.",
                  )
                }
              >
                {locale === "en" ? "Copy session token" : "Copiar token de sesión"}
              </button>
              <button
                type="button"
                disabled={busy || !apiBaseUrl || !token || !tokenRevealed}
                onClick={() =>
                  void copyText(
                    `${apiBaseUrl}\n${token}`,
                    locale === "en"
                      ? "URL and token copied. Paste both into the extension."
                      : "URL y token copiados. Pégalos en la extensión.",
                  )
                }
              >
                {locale === "en" ? "Copy URL and token" : "Copiar URL y token"}
              </button>
            </div>
            <p className="privacy-note">
              {locale === "en" ? (
                <>
                  The token is valid only on loopback (<code className="diag-code">127.0.0.1</code>{" "}
                  / <code className="diag-code">localhost</code>). JOBN displays it only after an
                  explicit click, never writes it to logs, and never persists it in browser storage.
                  In packaged Desktop, <code className="diag-code">/api/session</code> is
                  unavailable: paste the current URL and token into the extension popup after every
                  Desktop restart.
                </>
              ) : (
                <>
                  El token solo vale en loopback (<code className="diag-code">127.0.0.1</code> /{" "}
                  <code className="diag-code">localhost</code>). JOBN lo muestra únicamente después
                  de un clic explícito, no lo escribe en registros y no lo persiste en el
                  almacenamiento del navegador. En Desktop empaquetado,{" "}
                  <code className="diag-code">/api/session</code> no está disponible: pega la URL y
                  el token actuales en el popup de la extensión después de cada reinicio de Desktop.
                </>
              )}
            </p>
          </section>
        </div>
      </details>
    </div>
  );
}
