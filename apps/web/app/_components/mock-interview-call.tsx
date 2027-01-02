"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

import { localFetch } from "../_lib/local-api";
import { isE164, mockCallError, mockCallPath, type MockCallError } from "../_lib/mock-interview";
import { useI18n } from "./app-preferences-provider";

/** Mount with a per-turn key so consent applies to a single question. */
export function MockInterviewCall({
  token,
  profileId,
  sessionId,
  turnIndex,
  configured,
  open,
  phone,
  onOpenChange,
  onPhoneChange,
}: {
  token: string;
  profileId: string;
  sessionId: string;
  turnIndex: number;
  configured: boolean;
  open: boolean;
  phone: string;
  onOpenChange: (value: boolean) => void;
  onPhoneChange: (value: string) => void;
}) {
  const { t } = useI18n();
  const [consent, setConsent] = useState(false);
  const [loading, setLoading] = useState(false);
  const [placed, setPlaced] = useState(false);
  const [error, setError] = useState<MockCallError | null>(null);
  const number = phone.trim();
  const valid = isE164(number);

  async function call(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!consent || !valid || loading) return;
    setLoading(true);
    setPlaced(false);
    setError(null);
    try {
      const response = await localFetch(mockCallPath(sessionId, turnIndex), {
        method: "POST",
        headers: { "X-JOBN-Session": token, "Content-Type": "application/json" },
        body: JSON.stringify({
          consent_external_call: true,
          to_phone_e164: number,
          profile_id: profileId,
        }),
      });
      if (response.ok) {
        setPlaced(true);
        setConsent(false);
      } else {
        setError(mockCallError(response.status));
      }
    } catch {
      setError("mock.callError");
    } finally {
      setLoading(false);
    }
  }

  return (
    <details
      className="mock-call"
      open={open}
      onToggle={(event) => onOpenChange(event.currentTarget.open)}
    >
      <summary>{t("mock.callTitle")}</summary>
      {configured ? (
        <form className="mock-audio" onSubmit={(event) => void call(event)}>
          <p className="hint">{t("mock.callHow")}</p>
          <label htmlFor="mock-call-phone">{t("mock.callPhone")}</label>
          <input
            id="mock-call-phone"
            type="tel"
            autoComplete="off"
            placeholder="+34600111222"
            maxLength={20}
            aria-describedby="mock-call-hint"
            aria-invalid={number !== "" && !valid}
            value={phone}
            onChange={(event) => onPhoneChange(event.target.value)}
          />
          <p className="hint" id="mock-call-hint">
            {number !== "" && !valid ? `${t("mock.callInvalidPhone")} ` : ""}
            {t("mock.callPhoneHint")}
          </p>
          <label className="checks">
            <input
              type="checkbox"
              checked={consent}
              onChange={(event) => setConsent(event.target.checked)}
            />
            <span>{t("mock.callConsent")}</span>
          </label>
          <button type="submit" disabled={!consent || !valid || loading} aria-busy={loading}>
            {t(loading ? "mock.callLoading" : "mock.callStart")}
          </button>
          {placed ? <p role="status">{t("mock.callPlaced")}</p> : null}
          {error ? (
            <div className="error-banner" role="alert">
              {t(error)}
            </div>
          ) : null}
        </form>
      ) : (
        <p className="hint">
          {t("mock.callUnavailable")} <Link href="/communications">{t("mock.audioSetup")}</Link>
        </p>
      )}
    </details>
  );
}
