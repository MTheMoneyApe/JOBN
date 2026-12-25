"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { MainNav } from "../_components/main-nav";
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
        setError(reason instanceof Error ? reason.message : "Backend local no disponible.");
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
      setNotice("Datos locales eliminados. El espacio cifrado se recreará en el próximo uso.");
    });
  }

  async function createPreupgradeBackup() {
    await run(async () => {
      await request("/api/v1/system/pre-upgrade-backup", { method: "POST" });
      await refreshReadiness();
      setNotice("Copia previa a la actualización creada y verificada con SHA-256.");
    });
  }

  async function checkForUpdates() {
    await run(async () => {
      if (!isDesktopRuntime()) {
        throw new Error("La comprobación de actualizaciones firmadas solo está disponible en JOBN Desktop.");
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
        throw new Error("La instalación de actualizaciones solo está disponible en JOBN Desktop.");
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
    <>
      <a className="skip-link" href="#settings-heading">
        Saltar a ajustes
      </a>
      <header className="site-header">
        <Link className="brand" href="/">
          <span className="brand-mark" aria-hidden="true">
            J
          </span>{" "}
          JOBN
        </Link>
        <MainNav current="settings" />
        <div className="privacy-pill">
          <span aria-hidden="true">●</span> SQLCipher local
        </div>
      </header>
      <main className="jobs-shell settings-shell">
        <header className="jobs-intro">
          <p className="eyebrow">Seguridad y privacidad</p>
          <h1 id="settings-heading" tabIndex={-1}>
            Ajustes locales de JOBN.
          </h1>
          <p className="lede">
            Controla el cifrado, el bloqueo, las copias de seguridad y el borrado de datos
            sin enviar nada a la nube. La licencia de pago único se gestiona en{" "}
            <Link href="/licensing">Licencia</Link>.
          </p>
        </header>

        <div className="announcer" role="status" aria-live="polite">
          {notice}
        </div>
        {error ? (
          <div className="error-banner" role="alert">
            <strong>No se pudo continuar.</strong> {error}
          </div>
        ) : null}
        {busy ? <progress aria-label="Procesando ajustes locales" /> : null}

        <section className="panel" aria-labelledby="runtime-paths-title">
          <h2 id="runtime-paths-title">Directorio de datos activo</h2>
          <p>
            Esta es la ruta resuelta que usa el motor local ahora mismo. En JOBN Desktop
            empaquetado, Tauri pasa `app_local_data_dir()` al sidecar; en Windows 11 eso
            corresponde a `%LOCALAPPDATA%\com.jobn.desktop`.
          </p>
          {!dataDir ? (
            <progress aria-label="Cargando directorio de datos activo" />
          ) : (
            <dl className="status-list">
              <div>
                <dt>Ruta activa</dt>
                <dd>
                  <code>{dataDir}</code>
                </dd>
              </div>
              <div>
                <dt>Modo</dt>
                <dd>{runtimeMode || (isDesktopRuntime() ? "desktop" : "lite")}</dd>
              </div>
            </dl>
          )}
          <p className="privacy-note">
            El valor de reserva del sidecar congelado (`%LOCALAPPDATA%\JOBN`) solo aplica
            si `JOBN_DATA_DIR` no está definido. JOBN Desktop no mueve espacios cifrados
            existentes.
          </p>
        </section>

        <section className="panel" aria-labelledby="extension-pairing-title">
          <h2 id="extension-pairing-title">Emparejamiento de la extensión del navegador</h2>
          <p>
            Copia la URL loopback y, solo si lo pides, el token de sesión para cargar la
            extensión MV3 unpacked contra este motor local. En WSL2 la extensión puede
            seguir usando `http://127.0.0.1:8000` y `/api/session`.
          </p>
          <dl className="status-list">
            <div>
              <dt>URL loopback activa</dt>
              <dd>
                <code>{apiBaseUrl || "http://127.0.0.1:8000"}</code>
              </dd>
            </div>
            <div>
              <dt>Token de sesión</dt>
              <dd>
                <code>{token ? (tokenRevealed ? token : maskedToken) : "sesión no iniciada"}</code>
              </dd>
            </div>
          </dl>
          <div className="button-row">
            <button
              type="button"
              disabled={busy || !apiBaseUrl}
              onClick={() =>
                void copyText(apiBaseUrl, "URL loopback copiada. Pégala en la extensión.")
              }
            >
              Copiar URL loopback
            </button>
            <button
              type="button"
              disabled={busy || !token}
              onClick={() => setTokenRevealed((current) => !current)}
            >
              {tokenRevealed
                ? "Ocultar token de sesión"
                : "Revelar / Copiar token de sesión para la extensión"}
            </button>
            <button
              type="button"
              disabled={busy || !token || !tokenRevealed}
              onClick={() =>
                void copyText(
                  token,
                  "Token copiado. Pégalo en la extensión; no lo guardes en disco.",
                )
              }
            >
              Copiar token de sesión
            </button>
          </div>
          <p className="privacy-note">
            El token solo vale en loopback (`127.0.0.1` / `localhost`). JOBN lo muestra
            únicamente después de un clic explícito, no lo escribe en registros y no lo
            persiste en el almacenamiento del navegador. En Desktop empaquetado,
            `/api/session` no está disponible: pega la URL y el token en el popup de la
            extensión.
          </p>
        </section>

        <section className="panel" aria-labelledby="updates-migration-title">
          <h2 id="updates-migration-title">Actualizaciones y migración segura</h2>
          <p>
            JOBN nunca reinicia en silencio ni instala una actualización sin verificar su
            firma. Antes de migrar el esquema SQLCipher se crea una copia local con
            checksum SHA-256.
          </p>
          {!readiness ? (
            <progress aria-label="Cargando estado de actualizaciones" />
          ) : (
            <dl className="status-list">
              <div>
                <dt>Versión de la aplicación</dt>
                <dd>{readiness.app_version}</dd>
              </div>
              <div>
                <dt>Revisión SQLCipher</dt>
                <dd>
                  {readiness.schema.current_revision ?? "bloqueada"}
                  {" / "}
                  {readiness.schema.head_revision}
                </dd>
              </div>
              <div>
                <dt>Firma Authenticode</dt>
                <dd data-state={readiness.signing.verified ? "ok" : "warn"}>
                  {readiness.signing.label}
                </dd>
              </div>
              <div>
                <dt>Actualizador</dt>
                <dd>
                  {readiness.updater.configured
                    ? "Configurado; la instalación requiere tu confirmación"
                    : "No configurado"}
                </dd>
              </div>
            </dl>
          )}
          <p className="privacy-note">
            Las compilaciones locales y de CI permanecen sin firma Authenticode. JOBN no
            afirma que un instalador esté firmado salvo verificación real.
          </p>
          {status?.unlocked ? (
            <button type="button" onClick={() => void createPreupgradeBackup()} disabled={busy}>
              Crear copia previa a la actualización
            </button>
          ) : (
            <p>Desbloquea el almacenamiento para crear una copia previa a la migración.</p>
          )}
          {readiness?.recent_preupgrade_snapshots.length ? (
            <ul>
              {readiness.recent_preupgrade_snapshots.map((snapshot) => (
                <li key={snapshot.id}>
                  {snapshot.created_at} · esquema {snapshot.schema_revision ?? "desconocido"} ·
                  SHA-256 {snapshot.database_sha256_prefix}
                </li>
              ))}
            </ul>
          ) : (
            <p>Todavía no hay copias previas a una actualización.</p>
          )}
          <div className="actions">
            <button type="button" onClick={() => void checkForUpdates()} disabled={busy}>
              Buscar actualizaciones firmadas
            </button>
          </div>
          {updateCheck?.available ? (
            <>
              <p>
                Actualización {updateCheck.latestVersion} disponible
                {updateCheck.signatureVerified ? " con firma verificada" : ""}.
                {updateCheck.notes ? ` ${updateCheck.notes}` : ""}
              </p>
              <label className="checks">
                <input
                  type="checkbox"
                  checked={installConfirmed}
                  onChange={(event) => setInstallConfirmed(event.target.checked)}
                />
                Confirmo que quiero instalar esta actualización firmada
              </label>
              <button
                className="primary"
                type="button"
                disabled={busy || !installConfirmed}
                onClick={() => void installConfirmedUpdate()}
              >
                Instalar actualización firmada
              </button>
            </>
          ) : null}
        </section>

        <section className="panel" aria-labelledby="licensing-settings-title">
          <h2 id="licensing-settings-title">Licencia y pagos</h2>
          <p>
            El uso básico de JOBN es gratuito y no requiere wallet. La licencia Personal
            1.x es un pago único con verificación offline. Los servicios cloud opcionales
            son BYOK o créditos prepago, separados de esa licencia.
          </p>
          <p>
            <Link href="/licensing">Abrir el espacio de licencia</Link>
          </p>
        </section>

        <section className="panel" aria-labelledby="encryption-status-title">
          <h2 id="encryption-status-title">Estado del cifrado</h2>
          {!status ? (
            <progress aria-label="Cargando estado del almacenamiento" />
          ) : (
            <dl className="status-list">
              <div>
                <dt>Cifrado</dt>
                <dd data-state="ok">SQLCipher</dd>
              </div>
              <div>
                <dt>Estado</dt>
                <dd data-state={status.unlocked ? "ok" : "warn"}>
                  {status.unlocked ? "Desbloqueado" : "Bloqueado"}
                </dd>
              </div>
              <div>
                <dt>Modo</dt>
                <dd>
                  {status.passphrase_configured
                    ? "Frase de acceso del usuario"
                    : "Clave local automática"}
                </dd>
              </div>
              <div>
                <dt>Derivación</dt>
                <dd>{status.kdf ?? "scrypt"}</dd>
              </div>
              <div>
                <dt>Recuperación</dt>
                <dd>Ninguna en la nube</dd>
              </div>
            </dl>
          )}
          <p className="privacy-note">
            <strong>Sin recuperación en la nube.</strong> JOBN no almacena tu frase de acceso
            ni puede restablecerla. Si la olvidas, solo una copia `.jobnbackup` y su frase
            pueden recuperar el espacio.
          </p>
          {status?.unlocked ? (
            <button type="button" onClick={() => void lockWorkspace()} disabled={busy}>
              Bloquear datos locales
            </button>
          ) : null}
        </section>

        {locked ? (
          <StorageUnlockPanel
            status={status}
            busy={busy}
            error={unlockError}
            onUnlock={unlockWorkspace}
          />
        ) : null}

        {status?.unlocked && !status.passphrase_configured ? (
          <section className="panel" aria-labelledby="setup-passphrase-title">
            <h2 id="setup-passphrase-title">Configurar frase de acceso</h2>
            <p>
              Sustituye la clave automática de desarrollo por una frase tuya. JOBN deriva la
              clave con scrypt y nunca escribe la frase en disco.
            </p>
            <form onSubmit={setupWorkspacePassphrase}>
              <div className="field">
                <label htmlFor="setup-passphrase">Nueva frase de acceso</label>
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
                <label htmlFor="setup-passphrase-confirm">Confirmar frase de acceso</label>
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
                Activar frase de acceso
              </button>
            </form>
          </section>
        ) : null}

        {status?.unlocked && status.passphrase_configured ? (
          <section className="panel" aria-labelledby="rotate-passphrase-title">
            <h2 id="rotate-passphrase-title">Rotar frase de acceso</h2>
            <p>
              La rotación vuelve a cifrar el espacio y verifica la nueva frase antes de
              descartar el estado anterior.
            </p>
            <form onSubmit={rotateWorkspacePassphrase}>
              <div className="field">
                <label htmlFor="current-passphrase">Frase actual</label>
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
                <label htmlFor="new-passphrase">Nueva frase de acceso</label>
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
                <label htmlFor="new-passphrase-confirm">Confirmar nueva frase</label>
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
                Rotar frase de acceso
              </button>
            </form>
          </section>
        ) : null}

        {status?.unlocked ? (
          <section className="panel" aria-labelledby="backup-export-title">
            <h2 id="backup-export-title">Exportar copia `.jobnbackup`</h2>
            <p>
              La copia se cifra con una frase independiente y se verifica por integridad.
              Guárdala fuera de este equipo si lo necesitas.
            </p>
            <form onSubmit={exportBackup}>
              <div className="field">
                <label htmlFor="backup-passphrase">Frase de la copia</label>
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
                <label htmlFor="backup-passphrase-confirm">Confirmar frase de la copia</label>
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
                Descargar copia cifrada
              </button>
            </form>
          </section>
        ) : null}

        <section className="panel" aria-labelledby="backup-restore-title">
          <h2 id="backup-restore-title">Restaurar copia `.jobnbackup`</h2>
          <p>
            JOBN valida la frase y la integridad antes de tocar la base de datos activa. Esta
            acción sustituye el espacio local actual.
          </p>
          <form onSubmit={restoreBackup}>
            <div className="field">
              <label htmlFor="restore-file">Archivo `.jobnbackup`</label>
              <input
                id="restore-file"
                type="file"
                accept=".jobnbackup,application/octet-stream"
                required
                onChange={(event) => setRestoreFile(event.target.files?.[0] ?? null)}
              />
            </div>
            <div className="field">
              <label htmlFor="restore-passphrase">Frase de la copia</label>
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
                Frase del espacio (si la copia usa frase de acceso)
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
              Confirmo que quiero sustituir el espacio local actual
            </label>
            <button className="danger" type="submit" disabled={busy || !restoreConfirmed}>
              Restaurar copia
            </button>
          </form>
        </section>

        <section className="panel" aria-labelledby="wipe-title">
          <h2 id="wipe-title">Borrar datos locales</h2>
          <p>
            Elimina la base cifrada y el material de clave de este equipo. Esta acción no se
            puede deshacer.
          </p>
          <label className="checks">
            <input
              type="checkbox"
              checked={wipeConfirmed}
              onChange={(event) => setWipeConfirmed(event.target.checked)}
            />
            Confirmo que quiero borrar todos los datos locales de JOBN
          </label>
          <button
            className="danger"
            type="button"
            disabled={busy || !wipeConfirmed}
            onClick={wipeLocalData}
          >
            Borrar datos locales
          </button>
        </section>
      </main>
    </>
  );
}
