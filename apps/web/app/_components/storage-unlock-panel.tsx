"use client";

import { FormEvent, useState } from "react";

export type StorageSecurityStatus = {
  encrypted: boolean;
  unlocked: boolean;
  locked?: boolean;
  mode: "auto_key" | "passphrase" | string;
  passphrase_configured: boolean;
  kdf?: string;
  recovery?: string;
};

type StorageUnlockPanelProps = {
  status: StorageSecurityStatus | null;
  busy: boolean;
  error?: string;
  onUnlock: (passphrase?: string) => Promise<void>;
};

export function StorageUnlockPanel({
  status,
  busy,
  error,
  onUnlock,
}: StorageUnlockPanelProps) {
  const [passphrase, setPassphrase] = useState("");
  const needsPassphrase = Boolean(status?.passphrase_configured);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = passphrase;
    setPassphrase("");
    await onUnlock(needsPassphrase ? value : undefined);
  }

  return (
    <section className="panel" aria-labelledby="storage-unlock-title">
      <p className="step-kicker">Espacio local protegido</p>
      <h2 id="storage-unlock-title">Desbloquea tus datos para continuar</h2>
      <p>
        JOBN no puede leer tu perfil ni tus documentos mientras el almacenamiento está
        bloqueado.
      </p>
      <p className="privacy-note">
        <strong>Sin recuperación en la nube.</strong> Si olvidas la frase de acceso, JOBN no
        puede restablecerla. Conserva una copia de seguridad `.jobnbackup` y la frase usada
        al exportarla.
      </p>
      {error ? (
        <div className="error-banner" role="alert">
          <strong>No se pudo desbloquear.</strong> {error}
        </div>
      ) : null}
      <form onSubmit={(event) => void handleSubmit(event)}>
        {needsPassphrase ? (
          <div className="field">
            <label htmlFor="unlock-passphrase">Frase de acceso</label>
            <input
              id="unlock-passphrase"
              name="passphrase"
              type="password"
              autoComplete="current-password"
              value={passphrase}
              onChange={(event) => setPassphrase(event.target.value)}
              required
              minLength={12}
              disabled={busy}
            />
          </div>
        ) : null}
        <button className="primary" type="submit" disabled={busy}>
          Desbloquear datos locales
        </button>
      </form>
    </section>
  );
}
