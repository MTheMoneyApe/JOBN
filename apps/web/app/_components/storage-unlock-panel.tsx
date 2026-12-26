"use client";

import { FormEvent, useState } from "react";

import { useI18n } from "./app-preferences-provider";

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
  const { t } = useI18n();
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
      <p className="step-kicker">{t("unlock.kicker")}</p>
      <h2 id="storage-unlock-title">{t("unlock.title")}</h2>
      <p>{t("unlock.body")}</p>
      <p className="privacy-note">
        <strong>{t("unlock.noRecoveryStrong")}</strong> {t("unlock.noRecoveryBody")}
      </p>
      {error ? (
        <div className="error-banner" role="alert">
          <strong>{t("unlock.errorTitle")}</strong> {error}
        </div>
      ) : null}
      <form onSubmit={(event) => void handleSubmit(event)}>
        {needsPassphrase ? (
          <div className="field">
            <label htmlFor="unlock-passphrase">{t("unlock.passphraseLabel")}</label>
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
          {t("unlock.submit")}
        </button>
      </form>
    </section>
  );
}
