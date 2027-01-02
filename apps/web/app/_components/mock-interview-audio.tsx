"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { localFetch } from "../_lib/local-api";
import { mockAudioError, mockAudioPath, type MockAudioError } from "../_lib/mock-interview";
import { useI18n } from "./app-preferences-provider";

/** Mount with a per-turn key so audio is released whenever the turn changes. */
export function MockInterviewAudio({
  token,
  profileId,
  sessionId,
  turnIndex,
  configured,
  consent,
  onConsentChange,
}: {
  token: string;
  profileId: string;
  sessionId: string;
  turnIndex: number;
  configured: boolean;
  consent: boolean;
  onConsentChange: (value: boolean) => void;
}) {
  const { t } = useI18n();
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<MockAudioError | null>(null);
  const urlRef = useRef<string | null>(null);
  const generation = useRef(0);

  useEffect(() => {
    const current = generation;
    return () => {
      current.current += 1;
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      urlRef.current = null;
    };
  }, []);

  function release() {
    generation.current += 1;
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    urlRef.current = null;
    setAudioUrl(null);
    setLoading(false);
    setError(null);
  }

  async function listen() {
    if (!consent || loading) return;
    release();
    const ticket = generation.current;
    setLoading(true);
    try {
      const response = await localFetch(mockAudioPath(sessionId, turnIndex), {
        method: "POST",
        headers: { "X-JOBN-Session": token, "Content-Type": "application/json" },
        body: JSON.stringify({ consent_external_tts: true, profile_id: profileId }),
      });
      if (ticket !== generation.current) return;
      if (!response.ok) {
        setError(mockAudioError(response.status));
        return;
      }
      const blob = await response.blob();
      if (ticket !== generation.current) return;
      urlRef.current = URL.createObjectURL(blob);
      setAudioUrl(urlRef.current);
    } catch {
      if (ticket === generation.current) setError("mock.audioError");
    } finally {
      if (ticket === generation.current) setLoading(false);
    }
  }

  if (!configured) {
    return (
      <p className="hint">
        {t("mock.audioUnavailable")} <Link href="/communications">{t("mock.audioSetup")}</Link>
      </p>
    );
  }

  return (
    <div className="mock-audio">
      <label className="checks">
        <input
          type="checkbox"
          checked={consent}
          onChange={(event) => {
            if (!event.target.checked) release();
            onConsentChange(event.target.checked);
          }}
        />
        <span>{t("mock.audioConsent")}</span>
      </label>
      <div className="actions">
        <button
          type="button"
          disabled={!consent || loading}
          aria-busy={loading}
          onClick={() => void listen()}
        >
          {t(loading ? "mock.audioLoading" : "mock.audioListen")}
        </button>
        {audioUrl ? <audio controls autoPlay src={audioUrl} aria-label={t("mock.audioPlayer")} /> : null}
      </div>
      {error ? (
        <div className="error-banner" role="alert">
          {t(error)}
        </div>
      ) : null}
    </div>
  );
}
