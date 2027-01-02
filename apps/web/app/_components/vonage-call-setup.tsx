"use client";

import { FormEvent, useState } from "react";

import { localFetch } from "../_lib/local-api";
import { useI18n } from "./app-preferences-provider";

export function VonageCallSetup({
  token,
  profileId,
  onSaved,
}: {
  token: string;
  profileId: string;
  onSaved: () => Promise<unknown>;
}) {
  const { t } = useI18n();
  const [applicationId, setApplicationId] = useState("");
  const [privateKey, setPrivateKey] = useState("");
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<
    "comms.callSetupSaved" | "comms.callSetupInvalid" | "comms.callSetupError" | null
  >(null);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setResult(null);
    try {
      const response = await localFetch(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/comms-providers/vonage`,
        {
          method: "PUT",
          headers: { "X-JOBN-Session": token, "Content-Type": "application/json" },
          body: JSON.stringify({
            application_id: applicationId.trim(),
            private_key: privateKey.trim(),
            virtual_number: source.trim(),
          }),
        },
      );
      if (!response.ok) {
        setResult("comms.callSetupError");
        return;
      }
      setApplicationId("");
      setPrivateKey("");
      setSource("");
      const status = await localFetch(
        `/api/v1/mock-interviews/call-status?profile_id=${encodeURIComponent(profileId)}`,
        { headers: { "X-JOBN-Session": token } },
      );
      const ready = status.ok && ((await status.json()) as { configured: boolean }).configured;
      setResult(ready ? "comms.callSetupSaved" : "comms.callSetupInvalid");
      await onSaved();
    } catch {
      setResult("comms.callSetupError");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="settings-advanced" data-vonage-call-setup="true">
      <summary>
        <span>{t("comms.callSetupTitle")}</span>
      </summary>
      <form className="settings-advanced-body" onSubmit={(event) => void save(event)}>
        <p className="hint">{t("comms.callSetupIntro")}</p>
        <div className="field">
          <label htmlFor="vonage-app-id">{t("comms.callSetupAppId")}</label>
          <input
            id="vonage-app-id"
            autoComplete="off"
            maxLength={80}
            required
            value={applicationId}
            onChange={(event) => setApplicationId(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="vonage-private-key">{t("comms.callSetupKey")}</label>
          <textarea
            id="vonage-private-key"
            rows={4}
            autoComplete="off"
            spellCheck={false}
            maxLength={4096}
            required
            value={privateKey}
            onChange={(event) => setPrivateKey(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="vonage-source">{t("comms.callSetupSource")}</label>
          <input
            id="vonage-source"
            type="tel"
            autoComplete="off"
            placeholder="+447700900000"
            maxLength={16}
            required
            value={source}
            onChange={(event) => setSource(event.target.value)}
          />
        </div>
        <button type="submit" disabled={busy}>
          {t("comms.saveProvider")}
        </button>
        {result ? (
          <p role={result === "comms.callSetupSaved" ? "status" : "alert"}>{t(result)}</p>
        ) : null}
      </form>
    </details>
  );
}
