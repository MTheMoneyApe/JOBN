"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useI18n } from "../_components/app-preferences-provider";
import { VonageCallSetup } from "../_components/vonage-call-setup";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { formatEmailText } from "../_lib/email-text";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { formatDisplayName } from "../_lib/display-format";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type Profile = { id: string; name: string };
type ProviderStatus = "not_configured" | "configured" | "error";
type DraftStatus = "draft" | "approved" | "sent" | "failed" | "canceled";
type CommunicationsStatus = {
  profile_id: string;
  email_accounts: number;
  email_configured: boolean;
  elevenlabs_status: ProviderStatus;
  vonage_status: ProviderStatus;
  offline_mode: boolean;
  privacy_notice: string;
  hitl_notice: string;
  byok_notice: string;
  storage_badge: string;
};
type EmailAccount = {
  id: string;
  display_name: string;
  email_address: string;
  auth_type: "imap_smtp" | "oauth2";
  imap_host: string;
  smtp_host: string;
  password_masked?: string | null;
  oauth_access_token_masked?: string | null;
  status: ProviderStatus;
  last_sync_at?: string | null;
  last_error?: string | null;
  storage_badge: string;
};
type EmailMessage = {
  id: string;
  from_address: string;
  subject: string;
  body_text: string;
  received_at?: string | null;
  application_id?: string | null;
  suggested_application_id?: string | null;
  suggestion_reason?: string | null;
};
type EmailDraft = {
  id: string;
  account_id: string;
  to_addresses: string;
  subject: string;
  body_text: string;
  status: DraftStatus;
  last_error?: string | null;
};
type CommsProvider = {
  provider: "elevenlabs" | "vonage";
  api_key_masked?: string | null;
  api_secret_masked?: string | null;
  voice_id?: string | null;
  status: ProviderStatus;
  last_error?: string | null;
  optional_byok: boolean;
  storage_badge: string;
};
type VoiceSession = {
  id: string;
  provider: string;
  session_kind: string;
  transcript: string;
  fallback_mode: string;
  audio_available: boolean;
  created_at: string;
  license_notice: string;
};
type Suggestion = {
  application_id: string;
  job_title: string;
  company: string;
  reason: string;
};

function statusLabel(value: string | null | undefined, locale: "es" | "en"): string {
  if (!value) return "";
  const es: Record<string, string> = {
    not_configured: "No configurado",
    configured: "Configurado",
    error: "Error",
    draft: "Borrador",
    approved: "Aprobado",
    sent: "Enviado",
    failed: "Fallido",
    canceled: "Cancelado",
    imap_smtp: "IMAP/SMTP",
    oauth2: "OAuth2",
    interview_prep: "Preparación de entrevista",
    tts: "Texto a voz",
    voice_alert_prep: "Alerta de voz",
    sms_alert_prep: "Alerta SMS",
    offline_text: "Texto sin conexión",
    provider: "Proveedor externo",
  };
  const en: Record<string, string> = {
    not_configured: "Not configured",
    configured: "Configured",
    error: "Error",
    draft: "Draft",
    approved: "Approved",
    sent: "Sent",
    failed: "Failed",
    canceled: "Cancelled",
    imap_smtp: "IMAP/SMTP",
    oauth2: "OAuth2",
    interview_prep: "Interview preparation",
    tts: "Text to speech",
    voice_alert_prep: "Voice alert draft",
    sms_alert_prep: "SMS alert draft",
    offline_text: "Offline text",
    provider: "External provider",
  };
  return (locale === "en" ? en : es)[value] ?? value.replaceAll("_", " ");
}

function messageFrom(value: unknown): string {
  if (typeof value === "object" && value) {
    const payload = value as {
      detail?: unknown;
      error?: { message?: unknown };
    };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
    if (typeof payload.detail === "object" && payload.detail) {
      const nested = payload.detail as { error?: { message?: unknown } };
      if (typeof nested.error?.message === "string") return nested.error.message;
    }
  }
  return "La operación no pudo completarse.";
}

export default function CommunicationsPage() {
  const { locale, t } = useI18n();
  const [token, setToken] = useState("");
  const [status, setStatus] = useState<StorageSecurityStatus | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileId, setProfileId] = useState("");
  const [workspace, setWorkspace] = useState<CommunicationsStatus | null>(null);
  const [accounts, setAccounts] = useState<EmailAccount[]>([]);
  const [messages, setMessages] = useState<EmailMessage[]>([]);
  const [drafts, setDrafts] = useState<EmailDraft[]>([]);
  const [providers, setProviders] = useState<CommsProvider[]>([]);
  const [sessions, setSessions] = useState<VoiceSession[]>([]);
  const [selectedMessageId, setSelectedMessageId] = useState("");
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [unlockError, setUnlockError] = useState("");
  const [confirmSendId, setConfirmSendId] = useState("");

  const [displayName, setDisplayName] = useState("Correo profesional");
  const [emailAddress, setEmailAddress] = useState("");
  const [authType, setAuthType] = useState<"imap_smtp" | "oauth2">("imap_smtp");
  const [imapHost, setImapHost] = useState("imap.example.com");
  const [smtpHost, setSmtpHost] = useState("smtp.example.com");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [oauthAccessToken, setOauthAccessToken] = useState("");
  const [oauthRefreshToken, setOauthRefreshToken] = useState("");
  const [oauthClientId, setOauthClientId] = useState("");
  const [oauthProvider, setOauthProvider] = useState("google");

  const [draftAccountId, setDraftAccountId] = useState("");
  const [draftTo, setDraftTo] = useState("");
  const [draftSubject, setDraftSubject] = useState("");
  const [draftBody, setDraftBody] = useState("");
  const [editingDraftId, setEditingDraftId] = useState("");

  const [elevenKey, setElevenKey] = useState("");
  const [elevenVoice, setElevenVoice] = useState("");
  const [vonageKey, setVonageKey] = useState("");
  const [vonageSecret, setVonageSecret] = useState("");
  const [voicePrompt, setVoicePrompt] = useState(
    "Prepárame para una entrevista de seguimiento con evidencia local.",
  );
  const [voiceKind, setVoiceKind] = useState("interview_prep");
  const [voiceAuthorized, setVoiceAuthorized] = useState(false);

  const selectedMessage = messages.find((item) => item.id === selectedMessageId) ?? null;
  const locked = Boolean(status && !status.unlocked);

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
    return response.json() as Promise<T>;
  }

  async function loadWorkspace(nextProfileId: string, session = token) {
    if (!nextProfileId) {
      setWorkspace(null);
      setAccounts([]);
      setMessages([]);
      setDrafts([]);
      setProviders([]);
      setSessions([]);
      return;
    }
    const [nextStatus, nextAccounts, nextMessages, nextDrafts, nextProviders, nextSessions] =
      await Promise.all([
        request<CommunicationsStatus>(
          `/api/v1/profiles/${nextProfileId}/communications/status`,
          {},
          session,
        ),
        request<EmailAccount[]>(`/api/v1/profiles/${nextProfileId}/email-accounts`, {}, session),
        request<EmailMessage[]>(`/api/v1/profiles/${nextProfileId}/email-messages`, {}, session),
        request<EmailDraft[]>(`/api/v1/profiles/${nextProfileId}/email-drafts`, {}, session),
        request<CommsProvider[]>(`/api/v1/profiles/${nextProfileId}/comms-providers`, {}, session),
        request<VoiceSession[]>(`/api/v1/profiles/${nextProfileId}/voice-sessions`, {}, session),
      ]);
    setWorkspace(nextStatus);
    setAccounts(nextAccounts);
    setMessages(nextMessages);
    setDrafts(nextDrafts);
    setProviders(nextProviders);
    setSessions(nextSessions);
    setDraftAccountId((current) => current || nextAccounts[0]?.id || "");
  }

  useEffect(() => {
    void (async () => {
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const storageStatus = await fetchStorageStatus(sessionToken);
        setStatus(storageStatus);
        if (!storageStatus.unlocked) return;
        const loaded = await request<Profile[]>("/api/v1/profiles", {}, sessionToken);
        setProfiles(loaded);
        const first = loaded[0]?.id ?? "";
        setProfileId(first);
        if (first) await loadWorkspace(first, sessionToken);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Servicio local no disponible.");
      }
    })();
    // Initial bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleUnlock(passphrase?: string) {
    setBusy(true);
    setUnlockError("");
    try {
      await unlockStorage(token, passphrase);
      const next = await fetchStorageStatus(token);
      setStatus(next);
      if (!next.unlocked) return;
      const loaded = await request<Profile[]>("/api/v1/profiles", {}, token);
      setProfiles(loaded);
      const first = loaded[0]?.id ?? "";
      setProfileId(first);
      if (first) await loadWorkspace(first, token);
    } catch (reason) {
      setUnlockError(reason instanceof Error ? reason.message : "No se pudo desbloquear.");
    } finally {
      setBusy(false);
    }
  }

  async function handleProfileChange(nextProfileId: string) {
    setProfileId(nextProfileId);
    setConfirmSendId("");
    setError("");
    setNotice("");
    setBusy(true);
    try {
      await loadWorkspace(nextProfileId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo cargar comunicaciones.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profileId) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/v1/profiles/${profileId}/email-accounts`, {
        method: "POST",
        body: JSON.stringify({
          display_name: displayName,
          email_address: emailAddress,
          auth_type: authType,
          imap_host: imapHost,
          smtp_host: smtpHost,
          username: username || emailAddress,
          password: authType === "imap_smtp" ? password : undefined,
          oauth_provider: authType === "oauth2" ? oauthProvider : undefined,
          oauth_client_id: authType === "oauth2" ? oauthClientId : undefined,
          oauth_access_token: authType === "oauth2" ? oauthAccessToken : undefined,
          oauth_refresh_token: authType === "oauth2" ? oauthRefreshToken : undefined,
        }),
      });
      setPassword("");
      setOauthAccessToken("");
      setOauthRefreshToken("");
      await loadWorkspace(profileId);
      setNotice("Cuenta guardada de forma cifrada en este equipo. Los secretos quedan enmascarados.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo guardar la cuenta.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteAccount(accountId: string) {
    if (!window.confirm("¿Eliminar esta cuenta de correo y sus mensajes locales?")) return;
    setBusy(true);
    setError("");
    try {
      await request<void>(`/api/v1/email-accounts/${accountId}`, {
        method: "DELETE",
        headers: { "X-JOBN-Confirm": "delete-email-account" },
      });
      await loadWorkspace(profileId);
      setNotice("Cuenta eliminada del almacenamiento local.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo eliminar la cuenta.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSync(accountId: string) {
    setBusy(true);
    setError("");
    try {
      await request(`/api/v1/email-accounts/${accountId}/sync`, {
        method: "POST",
        body: JSON.stringify({ explicit_sync: true }),
      });
      await loadWorkspace(profileId);
      setNotice("Bandeja sincronizada. Ningún correo se envió.");
    } catch (reason) {
      setError(
        reason instanceof Error
          ? "No se pudo sincronizar la bandeja. Revisa el servidor IMAP, TLS y las credenciales."
          : "No se pudo sincronizar.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleSelectMessage(messageId: string) {
    setSelectedMessageId(messageId);
    setBusy(true);
    setError("");
    try {
      const next = await request<Suggestion[]>(
        `/api/v1/email-messages/${messageId}/application-suggestions`,
      );
      setSuggestions(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudieron cargar sugerencias.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLinkApplication(applicationId: string) {
    if (!selectedMessageId) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/v1/email-messages/${selectedMessageId}/link-application`, {
        method: "POST",
        body: JSON.stringify({ application_id: applicationId }),
      });
      await loadWorkspace(profileId);
      setNotice("Mensaje vinculado. El estado de la candidatura no cambió.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo vincular.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profileId || !draftAccountId) return;
    setBusy(true);
    setError("");
    try {
      if (editingDraftId) {
        await request(`/api/v1/email-drafts/${editingDraftId}`, {
          method: "PATCH",
          body: JSON.stringify({
            to_addresses: draftTo,
            subject: draftSubject,
            body_text: draftBody,
          }),
        });
        setNotice("Borrador actualizado. Aún no se ha enviado.");
      } else {
        await request(`/api/v1/profiles/${profileId}/email-drafts`, {
          method: "POST",
          body: JSON.stringify({
            account_id: draftAccountId,
            to_addresses: draftTo,
            subject: draftSubject,
            body_text: draftBody,
          }),
        });
        setNotice("Borrador creado. Revisa y confirma antes de enviar.");
      }
      setEditingDraftId("");
      setConfirmSendId("");
      setDraftTo("");
      setDraftSubject("");
      setDraftBody("");
      await loadWorkspace(profileId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo guardar el borrador.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelDraft(draftId: string) {
    setBusy(true);
    setError("");
    try {
      await request(`/api/v1/email-drafts/${draftId}/cancel`, { method: "POST" });
      setConfirmSendId("");
      await loadWorkspace(profileId);
      setNotice("Borrador cancelado.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo cancelar.");
    } finally {
      setBusy(false);
    }
  }

  async function handleApproveAndSend(draftId: string) {
    if (confirmSendId !== draftId) {
      setConfirmSendId(draftId);
      setNotice("Confirma el envío de forma explícita. JOBN no envía correos solo.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await request(`/api/v1/email-drafts/${draftId}/approve-and-send`, {
        method: "POST",
        body: JSON.stringify({ explicit_confirmation: true }),
      });
      setConfirmSendId("");
      await loadWorkspace(profileId);
      setNotice("Correo enviado tras tu confirmación.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo enviar.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveEleven(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profileId) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/v1/profiles/${profileId}/comms-providers/elevenlabs`, {
        method: "PUT",
        body: JSON.stringify({ api_key: elevenKey, voice_id: elevenVoice }),
      });
      setElevenKey("");
      await loadWorkspace(profileId);
      setNotice("Clave de ElevenLabs guardada y enmascarada en este equipo.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo guardar ElevenLabs.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveVonage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profileId) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/v1/profiles/${profileId}/comms-providers/vonage`, {
        method: "PUT",
        body: JSON.stringify({ api_key: vonageKey, api_secret: vonageSecret }),
      });
      setVonageKey("");
      setVonageSecret("");
      await loadWorkspace(profileId);
      setNotice("Claves de Vonage guardadas y enmascaradas en este equipo.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo guardar Vonage.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCheckProvider(provider: "elevenlabs" | "vonage") {
    if (!profileId) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/v1/profiles/${profileId}/comms-providers/${provider}/status-check`, {
        method: "POST",
      });
      await loadWorkspace(profileId);
      setNotice(`Estado de ${provider} actualizado.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo comprobar el proveedor.");
    } finally {
      setBusy(false);
    }
  }

  async function handleVoiceSession(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profileId) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/v1/profiles/${profileId}/voice-sessions`, {
        method: "POST",
        body: JSON.stringify({
          session_kind: voiceKind,
          language: "es",
          prompt_text: voicePrompt,
          explicit_user_authorization: voiceAuthorized,
        }),
      });
      setVoiceAuthorized(false);
      await loadWorkspace(profileId);
      setNotice("Sesión registrada. Si no hay proveedor de voz configurado, se usó texto local.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo crear la sesión.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="jobs-shell">
        <header className="jobs-intro">
          <p className="eyebrow">{t("comms.kicker")}</p>
          <h1 id="communications-heading" tabIndex={-1}>
            {t("comms.title")}
          </h1>
          <p className="lede">{t("comms.subtitle")}</p>
        </header>

        {locked ? (
          <StorageUnlockPanel
            status={status}
            busy={busy}
            error={unlockError}
            onUnlock={handleUnlock}
          />
        ) : null}

        {error ? (
          <p className="error-banner" role="alert">
            {error}
          </p>
        ) : null}
        {notice ? (
          <p className="announcer" role="status">
            {notice}
          </p>
        ) : null}

        {!locked ? (
          <>
            {profiles.length === 0 ? (
              <p className="empty">
                {locale === "en" ? (
                  <>
                    Create a local profile in <Link href="/">{t("nav.home")}</Link> before
                    configuring email or optional voice. JOBN never sends anything without your
                    confirmation.
                  </>
                ) : (
                  <>
                    Crea un perfil local en <Link href="/">{t("nav.home")}</Link> antes de
                    configurar correo o voz opcional. JOBN no envía nada sin tu confirmación.
                  </>
                )}
              </p>
            ) : (
              <div className="field">
                <label htmlFor="communications-profile">{t("comms.profileLabel")}</label>
                <select
                  id="communications-profile"
                  value={profileId}
                  onChange={(event) => void handleProfileChange(event.target.value)}
                >
                  {profiles.map((profile) => (
                    <option key={profile.id} value={profile.id}>
                      {formatDisplayName(profile.name)}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {workspace ? (
              <dl className="status-list">
                <div>
                  <dt>{locale === "en" ? "Mode" : "Modo"}</dt>
                  <dd data-state={workspace.offline_mode ? "warn" : "ok"}>
                    {workspace.offline_mode
                      ? locale === "en"
                        ? "Local offline mode"
                        : "Modo local sin conexión"
                      : locale === "en"
                        ? "Local accounts ready"
                        : "Cuentas locales listas"}
                  </dd>
                </div>
                <div>
                  <dt>{locale === "en" ? "Storage" : "Almacenamiento"}</dt>
                  <dd>{t("shell.encryptedLocalNote")}</dd>
                </div>
                <div>
                  <dt>ElevenLabs</dt>
                  <dd>{statusLabel(workspace.elevenlabs_status, locale)}</dd>
                </div>
                <div>
                  <dt>Vonage</dt>
                  <dd>{statusLabel(workspace.vonage_status, locale)}</dd>
                </div>
              </dl>
            ) : null}
            {workspace ? <p className="privacy-note">{t("comms.humanControlNote")}</p> : null}
            {workspace ? (
              <p className="hint">
                {locale === "en"
                  ? "Your email accounts and optional voice keys stay encrypted on this device. JOBN never exposes secrets in plain text and does not include unlimited cloud voice in the license."
                  : "Tus cuentas de correo y tus claves opcionales de ElevenLabs/Vonage permanecen cifradas en este equipo. JOBN nunca muestra secretos en texto plano y no incluye voz cloud ilimitada en la licencia."}
              </p>
            ) : null}

            <section className="panel" aria-labelledby="email-accounts-heading">
              <h2 id="email-accounts-heading">{t("comms.accountsHeading")}</h2>
              <p>
                {locale === "en"
                  ? "Encrypted IMAP/SMTP and OAuth2 connections. Secrets are never shown in plain text."
                  : "Conexiones IMAP/SMTP y OAuth2 cifradas. Los secretos nunca se muestran en claro."}
              </p>
              <form onSubmit={(event) => void handleCreateAccount(event)}>
                <div className="field-grid">
                  <div className="field">
                    <label htmlFor="account-name">{t("comms.accountName")}</label>
                    <input
                      id="account-name"
                      value={displayName}
                      onChange={(event) => setDisplayName(event.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="account-email">Correo</label>
                    <input
                      id="account-email"
                      type="email"
                      value={emailAddress}
                      onChange={(event) => setEmailAddress(event.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="account-auth">Autenticación</label>
                    <select
                      id="account-auth"
                      value={authType}
                      onChange={(event) =>
                        setAuthType(event.target.value as "imap_smtp" | "oauth2")
                      }
                    >
                      <option value="imap_smtp">IMAP/SMTP</option>
                      <option value="oauth2">OAuth2</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="imap-host">Servidor IMAP</label>
                    <input
                      id="imap-host"
                      value={imapHost}
                      onChange={(event) => setImapHost(event.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="smtp-host">Servidor SMTP</label>
                    <input
                      id="smtp-host"
                      value={smtpHost}
                      onChange={(event) => setSmtpHost(event.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="account-user">Usuario</label>
                    <input
                      id="account-user"
                      value={username}
                      onChange={(event) => setUsername(event.target.value)}
                    />
                  </div>
                </div>
                {authType === "imap_smtp" ? (
                  <div className="field">
                    <label htmlFor="account-password">Contraseña</label>
                    <input
                      id="account-password"
                      type="password"
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      autoComplete="off"
                      required
                    />
                  </div>
                ) : (
                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="oauth-provider">Proveedor OAuth</label>
                      <input
                        id="oauth-provider"
                        value={oauthProvider}
                        onChange={(event) => setOauthProvider(event.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="oauth-client">Client ID</label>
                      <input
                        id="oauth-client"
                        value={oauthClientId}
                        onChange={(event) => setOauthClientId(event.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="oauth-access">Access token</label>
                      <input
                        id="oauth-access"
                        type="password"
                        value={oauthAccessToken}
                        onChange={(event) => setOauthAccessToken(event.target.value)}
                        autoComplete="off"
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="oauth-refresh">Refresh token</label>
                      <input
                        id="oauth-refresh"
                        type="password"
                        value={oauthRefreshToken}
                        onChange={(event) => setOauthRefreshToken(event.target.value)}
                        autoComplete="off"
                      />
                    </div>
                  </div>
                )}
                <button type="submit" disabled={busy || !profileId}>
                  {t("comms.saveAccount")}
                </button>
              </form>
              <ul className="local-ai-models">
                {accounts.map((account) => (
                  <li key={account.id}>
                    <div>
                      <strong>{account.display_name}</strong>
                      <p>
                        {account.email_address} · {statusLabel(account.auth_type, locale)} ·{" "}
                        {statusLabel(account.status, locale)}
                      </p>
                      <p>
                        {locale === "en" ? "Secret:" : "Secreto:"}{" "}
                        {account.password_masked || account.oauth_access_token_masked || "—"} ·{" "}
                        {t("shell.encryptedLocalNote")}
                      </p>
                    </div>
                    <div className="button-row">
                      <button type="button" disabled={busy} onClick={() => void handleSync(account.id)}>
                        {t("comms.syncNow")}
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleDeleteAccount(account.id)}
                      >
                        {t("comms.deleteAccount")}
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            </section>

            <section className="panel" aria-labelledby="inbox-heading">
              <h2 id="inbox-heading">{t("comms.inboxHeading")}</h2>
              <p>
                {locale === "en"
                  ? "Subjects and message bodies are treated as untrusted data and rendered safely as plain text."
                  : "Asuntos y cuerpos se tratan como datos no confiables y se muestran como texto seguro."}
              </p>
              <ul className="local-ai-models">
                {messages.map((message) => (
                  <li key={message.id}>
                    <div>
                      <strong>{message.subject}</strong>
                      <p>{message.from_address}</p>
                    </div>
                    <button type="button" onClick={() => void handleSelectMessage(message.id)}>
                      {locale === "en" ? "Read text" : "Ver texto"}
                    </button>
                  </li>
                ))}
              </ul>
              {selectedMessage ? (
                <article>
                  <h3>{selectedMessage.subject}</h3>
                  {formatEmailText(selectedMessage.body_text).map((paragraph) => (
                    <p key={paragraph}>{paragraph}</p>
                  ))}
                  {selectedMessage.application_id ? (
                    <p>
                      {locale === "en"
                        ? `Linked to application ${selectedMessage.application_id}.`
                        : `Vinculado a candidatura ${selectedMessage.application_id}.`}
                    </p>
                  ) : null}
                  {suggestions.length ? (
                    <ul>
                      {suggestions.map((suggestion) => (
                        <li key={suggestion.application_id}>
                          {suggestion.company} · {suggestion.job_title} · {suggestion.reason}{" "}
                          <button
                            type="button"
                            onClick={() => void handleLinkApplication(suggestion.application_id)}
                          >
                            {t("comms.linkApplication")}
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="hint">
                      {locale === "en"
                        ? "No application link suggestions for this message."
                        : "No hay sugerencias de candidatura para este mensaje."}
                    </p>
                  )}
                </article>
              ) : null}
            </section>

            <section className="panel" aria-labelledby="outbox-heading">
              <h2 id="outbox-heading">{t("comms.outboxHeading")}</h2>
              <p>
                {locale === "en"
                  ? "Create, edit, discard, or send only after your explicit confirmation."
                  : "Crea, edita, descarta o envía únicamente tras tu confirmación explícita."}
              </p>
              <form noValidate onSubmit={(event) => void handleSaveDraft(event)}>
                <div className="field">
                  <label htmlFor="draft-account">{t("comms.draftAccount")}</label>
                  <select
                    id="draft-account"
                    value={draftAccountId}
                    onChange={(event) => setDraftAccountId(event.target.value)}
                    required
                  >
                    <option value="">
                      {locale === "en" ? "Select an account" : "Selecciona una cuenta"}
                    </option>
                    {accounts.map((account) => (
                      <option key={account.id} value={account.id}>
                        {account.email_address}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="draft-to">{t("comms.draftTo")}</label>
                  <input
                    id="draft-to"
                    value={draftTo}
                    onChange={(event) => setDraftTo(event.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="draft-subject">{t("comms.draftSubject")}</label>
                  <input
                    id="draft-subject"
                    value={draftSubject}
                    onChange={(event) => setDraftSubject(event.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="draft-body">{t("comms.draftBody")}</label>
                  <textarea
                    id="draft-body"
                    value={draftBody}
                    onChange={(event) => setDraftBody(event.target.value)}
                    required
                    rows={6}
                  />
                </div>
                {editingDraftId ? (
                  <p className="hint">
                    {locale === "en"
                      ? "You are editing a draft. Sending stays blocked until you explicitly confirm."
                      : "Estás editando un borrador. El envío sigue bloqueado hasta una nueva confirmación."}
                  </p>
                ) : null}
                <div className="button-row">
                  <button type="submit" disabled={busy || !draftAccountId}>
                    {editingDraftId
                      ? locale === "en"
                        ? "Save changes"
                        : "Guardar cambios"
                      : t("comms.saveDraft")}
                  </button>
                  {editingDraftId ? (
                    <button
                      type="button"
                      onClick={() => {
                        setEditingDraftId("");
                        setConfirmSendId("");
                        setDraftTo("");
                        setDraftSubject("");
                        setDraftBody("");
                      }}
                    >
                      {t("comms.cancelEdit")}
                    </button>
                  ) : null}
                </div>
              </form>
              <ul className="local-ai-models">
                {drafts.map((draft) => (
                  <li key={draft.id}>
                    <div>
                      <strong>{draft.subject}</strong>
                      <p>
                        {draft.to_addresses} · {statusLabel(draft.status, locale)}
                      </p>
                    </div>
                    {draft.status === "draft" ? (
                      <div className="button-row">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingDraftId(draft.id);
                            setConfirmSendId("");
                            setDraftAccountId(draft.account_id);
                            setDraftTo(draft.to_addresses);
                            setDraftSubject(draft.subject);
                            setDraftBody(draft.body_text);
                          }}
                        >
                          {t("comms.editDraft")}
                        </button>
                        <button type="button" onClick={() => void handleCancelDraft(draft.id)}>
                          {t("comms.cancelDraft")}
                        </button>
                        <button type="button" onClick={() => void handleApproveAndSend(draft.id)}>
                          {confirmSendId === draft.id
                            ? locale === "en"
                              ? "Confirm send now"
                              : "Confirmar envío ahora"
                            : t("comms.approveAndSend")}
                        </button>
                        {confirmSendId === draft.id ? (
                          <p className="hint">
                            {locale === "en"
                              ? "Click again to send this draft. JOBN never dispatches email without this confirmation."
                              : "Pulsa otra vez para enviar este borrador. JOBN no despacha correo sin esta confirmación."}
                          </p>
                        ) : null}
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            </section>

            <section className="panel" aria-labelledby="voice-heading">
              <h2 id="voice-heading">{t("comms.voiceHeading")}</h2>
              <p>{t("comms.voiceIntro")}</p>
              {workspace ? (
                <p className="hint">
                  {locale === "en"
                    ? "ElevenLabs and Vonage are optional and use your own keys. Without keys, JOBN prepares local text offline."
                    : "ElevenLabs y Vonage son opcionales y funcionan con tus propias claves. Sin claves, JOBN prepara texto local sin conexión."}
                </p>
              ) : null}
              <form onSubmit={(event) => void handleSaveEleven(event)}>
                <h3>{t("comms.elevenHeading")}</h3>
                <div className="field">
                  <label htmlFor="eleven-key">API key</label>
                  <input
                    id="eleven-key"
                    type="password"
                    value={elevenKey}
                    onChange={(event) => setElevenKey(event.target.value)}
                    autoComplete="off"
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="eleven-voice">Voice ID</label>
                  <input
                    id="eleven-voice"
                    value={elevenVoice}
                    onChange={(event) => setElevenVoice(event.target.value)}
                    required
                  />
                </div>
                <button type="submit" disabled={busy}>
                  {t("comms.saveProvider")}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleCheckProvider("elevenlabs")}
                >
                  {locale === "en" ? "Check status" : "Comprobar estado"}
                </button>
              </form>
              <form onSubmit={(event) => void handleSaveVonage(event)}>
                <h3>{t("comms.vonageHeading")}</h3>
                <div className="field">
                  <label htmlFor="vonage-key">API key</label>
                  <input
                    id="vonage-key"
                    type="password"
                    value={vonageKey}
                    onChange={(event) => setVonageKey(event.target.value)}
                    autoComplete="off"
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="vonage-secret">API secret</label>
                  <input
                    id="vonage-secret"
                    type="password"
                    value={vonageSecret}
                    onChange={(event) => setVonageSecret(event.target.value)}
                    autoComplete="off"
                    required
                  />
                </div>
                <button type="submit" disabled={busy}>
                  {t("comms.saveProvider")}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleCheckProvider("vonage")}
                >
                  {locale === "en" ? "Check status" : "Comprobar estado"}
                </button>
              </form>
              {profileId ? (
                <VonageCallSetup
                  key={profileId}
                  token={token}
                  profileId={profileId}
                  onSaved={() => loadWorkspace(profileId)}
                />
              ) : null}
              <ul className="local-ai-models">
                {providers.map((provider) => (
                  <li key={provider.provider}>
                    <div>
                      <strong>{provider.provider}</strong>
                      <p>
                        {statusLabel(provider.status, locale)} ·{" "}
                        {provider.api_key_masked || (locale === "en" ? "no key" : "sin clave")} ·{" "}
                        {t("shell.encryptedLocalNote")}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
              <form onSubmit={(event) => void handleVoiceSession(event)}>
                <h3>{t("comms.practiceHeading")}</h3>
                <div className="field">
                  <label htmlFor="voice-kind">{t("comms.sessionKind")}</label>
                  <select
                    id="voice-kind"
                    value={voiceKind}
                    onChange={(event) => setVoiceKind(event.target.value)}
                  >
                    <option value="interview_prep">
                      {statusLabel("interview_prep", locale)}
                    </option>
                    <option value="tts">{statusLabel("tts", locale)}</option>
                    <option value="voice_alert_prep">
                      {statusLabel("voice_alert_prep", locale)}
                    </option>
                    <option value="sms_alert_prep">
                      {statusLabel("sms_alert_prep", locale)}
                    </option>
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="voice-prompt">{t("comms.sessionPrompt")}</label>
                  <textarea
                    id="voice-prompt"
                    value={voicePrompt}
                    onChange={(event) => setVoicePrompt(event.target.value)}
                    rows={4}
                    required
                  />
                </div>
                <div className="checks">
                  <label>
                    <input
                      type="checkbox"
                      checked={voiceAuthorized}
                      onChange={(event) => setVoiceAuthorized(event.target.checked)}
                    />
                    {locale === "en"
                      ? "I authorize audio generation using my ElevenLabs key if configured"
                      : "Autorizo generar audio con mi clave de ElevenLabs si está configurada"}
                  </label>
                </div>
                <button type="submit" disabled={busy}>
                  {t("comms.createSession")}
                </button>
              </form>
              <ul className="local-ai-models">
                {sessions.map((session) => (
                  <li key={session.id}>
                    <div>
                      <strong>
                        {statusLabel(session.session_kind, locale)} ·{" "}
                        {statusLabel(session.fallback_mode, locale)}
                      </strong>
                      <p>{session.transcript}</p>
                      <p className="hint">
                        {locale === "en"
                          ? "Voice synthesis uses your own optional key. Your JOBN license does not include unlimited ElevenLabs or Vonage usage."
                          : "La síntesis de voz usa tu propia clave opcional. La licencia de JOBN no incluye uso ilimitado de ElevenLabs ni Vonage."}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          </>
        ) : null}
    </div>
  );
}
