"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";

import { useI18n } from "./app-preferences-provider";
import { localFetch } from "../_lib/local-api";

export type VoiceBriefingLanguage = "en" | "es" | "zh";

export type VoiceBriefingTarget =
  | {
      kind: "match";
      profileId: string;
      jobId: string;
    }
  | {
      kind: "application";
      profileId: string;
      applicationId: string;
    };

export type PreparedVoiceBriefing = {
  kind: "match" | "application";
  language: VoiceBriefingLanguage;
  profile_id: string;
  job_id?: string | null;
  application_id?: string | null;
  transcript: string;
  character_count: number;
  transcript_digest: string;
  contains_sensitive_data: false;
  metadata: Record<string, unknown>;
  external_tts_available: boolean;
  external_synthesis_disclosure: string;
  human_boundary_notice: string;
};

export type SynthesizedAudioPayload = {
  content_type: string;
  encoding: "base64";
  audio_base64: string;
  byte_length: number;
  model_id: string;
  output_format: string;
  request_id?: string | null;
};

export type VoiceBriefingSynthesisResult = {
  status: "audio_generated" | "transcript_fallback";
  audio_generated: boolean;
  provider: "elevenlabs";
  fallback_reason?: string | null;
  fallback_message?: string | null;
  briefing: PreparedVoiceBriefing;
  audio?: SynthesizedAudioPayload | null;
};

export type PhoneDeliveryPreview = {
  kind: "match" | "application";
  language: VoiceBriefingLanguage;
  vonage_language: "en-US" | "es-ES" | "zh-CN";
  profile_id: string;
  job_id?: string | null;
  application_id?: string | null;
  transcript: string;
  character_count: number;
  max_characters: number;
  exceeds_max_length: boolean;
  length_status: "within_limit" | "too_long";
  transcript_digest: string;
  contains_sensitive_data: false;
  phone_delivery_available: boolean;
  can_place_call: boolean;
  provider_disclosure: string;
  human_boundary_notice: string;
  length_notice?: string | null;
};

export type VoiceDeliveryCallResult = {
  status: "call_accepted" | "delivery_unavailable" | "delivery_failed";
  call_accepted: boolean;
  provider: "vonage";
  call_uuid?: string | null;
  provider_status?: string | null;
  fallback_reason?: string | null;
  fallback_message?: string | null;
  preview: PhoneDeliveryPreview;
};

type VoiceBriefingPanelProps = {
  target: VoiceBriefingTarget;
  sessionToken: string;
  contextLabel?: string;
};

type ParsedApiError = {
  code: string | null;
  message: string;
};

const STRICT_E164_RE = /^\+[1-9][0-9]{6,14}$/;

const CALL_CTA_LABELS: Record<VoiceBriefingLanguage, string> = {
  es: "Llamarme al teléfono",
  en: "Call my phone",
  zh: "打电话给我",
};

const LANGUAGE_OPTIONS: ReadonlyArray<{ value: VoiceBriefingLanguage; label: string }> = [
  { value: "es", label: "Español" },
  { value: "en", label: "English" },
  { value: "zh", label: "中文" },
];

function isValidE164Phone(value: string): boolean {
  return STRICT_E164_RE.test(value);
}

function extractApiError(payload: unknown): ParsedApiError {
  if (typeof payload === "object" && payload !== null) {
    const root = payload as {
      error?: { code?: unknown; message?: unknown };
      detail?: unknown;
    };
    if (typeof root.error === "object" && root.error !== null) {
      const code = typeof root.error.code === "string" ? root.error.code : null;
      const message =
        typeof root.error.message === "string"
          ? root.error.message
          : "No se pudo completar la operación.";
      return { code, message };
    }
    if (typeof root.detail === "object" && root.detail !== null) {
      const nested = root.detail as { error?: { code?: unknown; message?: unknown } };
      if (typeof nested.error === "object" && nested.error !== null) {
        const code = typeof nested.error.code === "string" ? nested.error.code : null;
        const message =
          typeof nested.error.message === "string"
            ? nested.error.message
            : "No se pudo completar la operación.";
        return { code, message };
      }
    }
    if (typeof root.detail === "string" && root.detail.trim()) {
      return { code: null, message: root.detail.trim() };
    }
  }
  return { code: null, message: "No se pudo completar la operación." };
}

function base64AudioToObjectUrl(audio: SynthesizedAudioPayload): string {
  const binary = window.atob(audio.audio_base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  const mimeType = audio.content_type.trim() || "audio/mpeg";
  const blob = new Blob([bytes], { type: mimeType });
  return URL.createObjectURL(blob);
}

function targetKeyOf(target: VoiceBriefingTarget): string {
  return target.kind === "match"
    ? `match:${target.profileId}:${target.jobId}`
    : `application:${target.profileId}:${target.applicationId}`;
}

export function VoiceBriefingPanel({
  target,
  sessionToken,
  contextLabel,
}: VoiceBriefingPanelProps) {
  const baseId = useId();
  const headingId = `${baseId}-heading`;
  const languageId = `${baseId}-language`;
  const consentId = `${baseId}-consent`;
  const phoneHeadingId = `${baseId}-phone-heading`;
  const phoneInputId = `${baseId}-phone-input`;
  const phoneHintId = `${baseId}-phone-hint`;
  const phoneConsentId = `${baseId}-phone-consent`;

  const { locale, t } = useI18n();
  const [language, setLanguage] = useState<VoiceBriefingLanguage>(locale === "en" ? "en" : "es");

  useEffect(() => {
    setLanguage(locale === "en" ? "en" : "es");
  }, [locale]);
  const [briefing, setBriefing] = useState<PreparedVoiceBriefing | null>(null);
  const [consentChecked, setConsentChecked] = useState(false);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audioGeneratedByProvider, setAudioGeneratedByProvider] = useState(false);
  const [fallbackMessage, setFallbackMessage] = useState<string | null>(null);
  const [preparingTranscript, setPreparingTranscript] = useState(false);
  const [synthesizingAudio, setSynthesizingAudio] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  const [phoneNumber, setPhoneNumber] = useState("");
  const [phonePreview, setPhonePreview] = useState<PhoneDeliveryPreview | null>(null);
  const [phoneConsentChecked, setPhoneConsentChecked] = useState(false);
  const [preparingPhoneDelivery, setPreparingPhoneDelivery] = useState(false);
  const [placingPhoneCall, setPlacingPhoneCall] = useState(false);
  const [phoneStatusMessage, setPhoneStatusMessage] = useState("");
  const [phoneErrorMessage, setPhoneErrorMessage] = useState("");
  const [phoneFallbackNotice, setPhoneFallbackNotice] = useState<string | null>(null);
  const [phoneCallAccepted, setPhoneCallAccepted] = useState(false);
  const [phoneCallUuid, setPhoneCallUuid] = useState<string | null>(null);

  const audioUrlRef = useRef<string | null>(null);
  const requestVersionRef = useRef(0);
  const phoneRequestVersionRef = useRef(0);

  const revokeCurrentAudioUrl = useCallback(() => {
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    setAudioUrl(null);
    setAudioGeneratedByProvider(false);
  }, []);

  const clearPhoneDeliveryState = useCallback((clearInput: boolean) => {
    phoneRequestVersionRef.current += 1;
    if (clearInput) {
      setPhoneNumber("");
    }
    setPhonePreview(null);
    setPhoneConsentChecked(false);
    setPhoneStatusMessage("");
    setPhoneErrorMessage("");
    setPhoneFallbackNotice(null);
    setPhoneCallAccepted(false);
    setPhoneCallUuid(null);
  }, []);

  const clearPreparedState = useCallback(
    (clearPhoneInput: boolean) => {
      requestVersionRef.current += 1;
      revokeCurrentAudioUrl();
      clearPhoneDeliveryState(clearPhoneInput);
      setBriefing(null);
      setConsentChecked(false);
      setFallbackMessage(null);
      setErrorMessage("");
      setStatusMessage("");
    },
    [revokeCurrentAudioUrl, clearPhoneDeliveryState],
  );

  const resourceKey = targetKeyOf(target);

  useEffect(() => {
    clearPreparedState(true);
  }, [resourceKey, clearPreparedState]);

  useEffect(() => {
    return () => {
      if (audioUrlRef.current) {
        URL.revokeObjectURL(audioUrlRef.current);
        audioUrlRef.current = null;
      }
    };
  }, []);

  function handleLanguageChange(nextLanguage: VoiceBriefingLanguage) {
    setLanguage(nextLanguage);
    clearPreparedState(false);
  }

  function handlePhoneNumberChange(nextValue: string) {
    setPhoneNumber(nextValue);
    setPhoneConsentChecked(false);
    setPhoneCallAccepted(false);
    setPhoneCallUuid(null);
    setPhoneFallbackNotice(null);
    setPhoneErrorMessage("");
    setPhoneStatusMessage("");
  }

  async function handlePrepareTranscript() {
    if (
      !sessionToken ||
      preparingTranscript ||
      synthesizingAudio ||
      preparingPhoneDelivery ||
      placingPhoneCall
    ) {
      return;
    }

    const currentVersion = requestVersionRef.current + 1;
    requestVersionRef.current = currentVersion;

    revokeCurrentAudioUrl();
    clearPhoneDeliveryState(false);
    setConsentChecked(false);
    setFallbackMessage(null);
    setErrorMessage("");
    setStatusMessage("Preparando resumen local…");
    setPreparingTranscript(true);

    const endpoint =
      target.kind === "match"
        ? `/api/v1/profiles/${encodeURIComponent(target.profileId)}/matches/${encodeURIComponent(target.jobId)}/voice-briefing`
        : `/api/v1/profiles/${encodeURIComponent(target.profileId)}/applications/${encodeURIComponent(target.applicationId)}/voice-briefing`;

    try {
      const response = await localFetch(endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-JOBN-Session": sessionToken,
        },
        body: JSON.stringify({ language }),
      });

      if (requestVersionRef.current !== currentVersion) return;

      if (!response.ok) {
        let errorPayload: unknown = null;
        try {
          errorPayload = await response.json();
        } catch {
          /* Non-JSON error body remains sanitized. */
        }
        const parsed = extractApiError(errorPayload);
        if (response.status === 401) {
          setErrorMessage("Sesión local no válida. Recarga la página para volver a intentarlo.");
        } else if (response.status === 423) {
          setErrorMessage("El almacenamiento cifrado está bloqueado.");
        } else {
          setErrorMessage(parsed.message);
        }
        setStatusMessage("");
        return;
      }

      const prepared = (await response.json()) as PreparedVoiceBriefing;
      if (requestVersionRef.current !== currentVersion) return;

      setBriefing(prepared);
      setConsentChecked(false);
      setStatusMessage("Resumen local preparado. Revísalo antes de cualquier paso adicional.");
    } catch {
      if (requestVersionRef.current !== currentVersion) return;
      setErrorMessage("No se pudo conectar con el servicio local para preparar el resumen.");
      setStatusMessage("");
    } finally {
      if (requestVersionRef.current === currentVersion) {
        setPreparingTranscript(false);
      }
    }
  }

  async function handleSynthesizeAudio() {
    if (
      !sessionToken ||
      !briefing ||
      !briefing.external_tts_available ||
      !consentChecked ||
      preparingTranscript ||
      synthesizingAudio ||
      preparingPhoneDelivery ||
      placingPhoneCall
    ) {
      return;
    }

    const currentVersion = requestVersionRef.current + 1;
    requestVersionRef.current = currentVersion;

    revokeCurrentAudioUrl();
    setFallbackMessage(null);
    setErrorMessage("");
    setStatusMessage("Generando audio con ElevenLabs…");
    setSynthesizingAudio(true);

    const requestBody =
      target.kind === "match"
        ? {
            kind: "match" as const,
            job_id: target.jobId,
            language: briefing.language,
            reviewed_transcript_digest: briefing.transcript_digest,
            explicit_user_authorization: true as const,
          }
        : {
            kind: "application" as const,
            application_id: target.applicationId,
            language: briefing.language,
            reviewed_transcript_digest: briefing.transcript_digest,
            explicit_user_authorization: true as const,
          };

    try {
      const response = await localFetch(
        `/api/v1/profiles/${encodeURIComponent(target.profileId)}/voice-briefings/synthesize`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-JOBN-Session": sessionToken,
          },
          body: JSON.stringify(requestBody),
        },
      );

      if (requestVersionRef.current !== currentVersion) return;

      if (!response.ok) {
        let errorPayload: unknown = null;
        try {
          errorPayload = await response.json();
        } catch {
          /* Non-JSON error body remains sanitized. */
        }
        const parsed = extractApiError(errorPayload);

        if (response.status === 409 && parsed.code === "stale_briefing_digest") {
          revokeCurrentAudioUrl();
          clearPhoneDeliveryState(false);
          setBriefing(null);
          setConsentChecked(false);
          setFallbackMessage(null);
          setErrorMessage(
            "El resumen cambió porque los datos de JOBN fueron actualizados. Prepáralo de nuevo antes de generar audio.",
          );
          setStatusMessage("");
          return;
        }
        if (parsed.code === "duplicate_synthesis_in_progress") {
          setErrorMessage("Este audio ya se está generando.");
          setStatusMessage("");
          return;
        }
        if (parsed.code === "synthesis_concurrency_limit_reached") {
          setErrorMessage(
            "Hay otras generaciones de voz en curso. Inténtalo de nuevo en unos segundos.",
          );
          setStatusMessage("");
          return;
        }
        if (response.status === 401) {
          setErrorMessage("Sesión local no válida. Recarga la página para volver a intentarlo.");
        } else if (response.status === 423) {
          setErrorMessage("El almacenamiento cifrado está bloqueado.");
        } else {
          setErrorMessage(parsed.message);
        }
        setStatusMessage("");
        return;
      }

      const result = (await response.json()) as VoiceBriefingSynthesisResult;
      if (requestVersionRef.current !== currentVersion) return;

      if (briefing && result.briefing.transcript_digest !== briefing.transcript_digest) {
        clearPhoneDeliveryState(false);
      }
      setBriefing(result.briefing);

      if (
        result.status === "audio_generated" &&
        result.audio_generated === true &&
        result.audio != null &&
        result.audio.encoding === "base64" &&
        result.audio.audio_base64.length > 0
      ) {
        try {
          const nextUrl = base64AudioToObjectUrl(result.audio);
          if (requestVersionRef.current !== currentVersion) {
            URL.revokeObjectURL(nextUrl);
            return;
          }
          revokeCurrentAudioUrl();
          audioUrlRef.current = nextUrl;
          setAudioUrl(nextUrl);
          setAudioGeneratedByProvider(true);
          setFallbackMessage(null);
          setStatusMessage("Audio generado con ElevenLabs. Listo para reproducir manualmente.");
        } catch {
          revokeCurrentAudioUrl();
          setFallbackMessage(
            "No se pudo decodificar el audio recibido. El resumen local sigue disponible.",
          );
          setStatusMessage("");
        }
        return;
      }

      revokeCurrentAudioUrl();
      setFallbackMessage(result.fallback_message?.trim() || "");
      setStatusMessage("No se pudo generar audio. El resumen local sigue disponible.");
    } catch {
      if (requestVersionRef.current !== currentVersion) return;
      revokeCurrentAudioUrl();
      setFallbackMessage("");
      setErrorMessage(
        "No se pudo completar la generación de audio. El resumen local sigue disponible.",
      );
      setStatusMessage("");
    } finally {
      if (requestVersionRef.current === currentVersion) {
        setSynthesizingAudio(false);
      }
    }
  }

  async function handlePreparePhoneDelivery() {
    if (
      !sessionToken ||
      !briefing ||
      preparingTranscript ||
      synthesizingAudio ||
      preparingPhoneDelivery ||
      placingPhoneCall
    ) {
      return;
    }

    if (!isValidE164Phone(phoneNumber)) {
      setPhonePreview(null);
      setPhoneConsentChecked(false);
      setPhoneCallAccepted(false);
      setPhoneCallUuid(null);
      setPhoneFallbackNotice(null);
      setPhoneStatusMessage("");
      setPhoneErrorMessage(
        "Introduce un número de teléfono válido en formato internacional (por ejemplo +34600123456).",
      );
      return;
    }

    const currentVersion = phoneRequestVersionRef.current + 1;
    phoneRequestVersionRef.current = currentVersion;

    setPhonePreview(null);
    setPhoneConsentChecked(false);
    setPhoneCallAccepted(false);
    setPhoneCallUuid(null);
    setPhoneFallbackNotice(null);
    setPhoneErrorMessage("");
    setPhoneStatusMessage("Preparando vista previa local de la llamada…");
    setPreparingPhoneDelivery(true);

    const requestBody =
      target.kind === "match"
        ? {
            kind: "match" as const,
            job_id: target.jobId,
            language: briefing.language,
          }
        : {
            kind: "application" as const,
            application_id: target.applicationId,
            language: briefing.language,
          };

    try {
      const response = await localFetch(
        `/api/v1/profiles/${encodeURIComponent(target.profileId)}/voice-deliveries/preview`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-JOBN-Session": sessionToken,
          },
          body: JSON.stringify(requestBody),
        },
      );

      if (phoneRequestVersionRef.current !== currentVersion) return;

      if (!response.ok) {
        let errorPayload: unknown = null;
        try {
          errorPayload = await response.json();
        } catch {
          /* Non-JSON error body remains sanitized. */
        }
        const parsed = extractApiError(errorPayload);
        if (response.status === 401) {
          setPhoneErrorMessage(
            "Sesión local no válida. Recarga la página para volver a intentarlo.",
          );
        } else if (response.status === 423) {
          setPhoneErrorMessage("El almacenamiento cifrado está bloqueado.");
        } else {
          setPhoneErrorMessage(parsed.message);
        }
        setPhoneStatusMessage("");
        return;
      }

      const preview = (await response.json()) as PhoneDeliveryPreview;
      if (phoneRequestVersionRef.current !== currentVersion) return;

      setPhonePreview(preview);
      setPhoneConsentChecked(false);

      if (preview.transcript_digest !== briefing.transcript_digest) {
        setPhoneStatusMessage(
          "Los datos de JOBN cambiaron. Revisa el resumen actualizado antes de continuar.",
        );
      } else if (preview.exceeds_max_length) {
        setPhoneStatusMessage(
          "Este resumen supera el límite de 1500 caracteres para llamadas telefónicas.",
        );
      } else {
        setPhoneStatusMessage(
          "Vista previa de llamada preparada localmente. Revisa el aviso y confirma tu consentimiento.",
        );
      }
    } catch {
      if (phoneRequestVersionRef.current !== currentVersion) return;
      setPhoneErrorMessage(
        "No se pudo conectar con el servicio local para preparar la llamada.",
      );
      setPhoneStatusMessage("");
    } finally {
      if (phoneRequestVersionRef.current === currentVersion) {
        setPreparingPhoneDelivery(false);
      }
    }
  }

  async function handlePlacePhoneCall() {
    if (
      !sessionToken ||
      !phonePreview ||
      !phonePreview.phone_delivery_available ||
      phonePreview.exceeds_max_length ||
      !phoneConsentChecked ||
      !isValidE164Phone(phoneNumber) ||
      preparingTranscript ||
      synthesizingAudio ||
      preparingPhoneDelivery ||
      placingPhoneCall
    ) {
      return;
    }

    const currentVersion = phoneRequestVersionRef.current + 1;
    phoneRequestVersionRef.current = currentVersion;

    setPhoneCallAccepted(false);
    setPhoneCallUuid(null);
    setPhoneFallbackNotice(null);
    setPhoneErrorMessage("");
    setPhoneStatusMessage("Enviando solicitud de llamada a Vonage…");
    setPlacingPhoneCall(true);

    const requestBody =
      target.kind === "match"
        ? {
            kind: "match" as const,
            job_id: target.jobId,
            language: phonePreview.language,
            phone_number: phoneNumber,
            reviewed_transcript_digest: phonePreview.transcript_digest,
            explicit_user_authorization: true as const,
          }
        : {
            kind: "application" as const,
            application_id: target.applicationId,
            language: phonePreview.language,
            phone_number: phoneNumber,
            reviewed_transcript_digest: phonePreview.transcript_digest,
            explicit_user_authorization: true as const,
          };

    try {
      const response = await localFetch(
        `/api/v1/profiles/${encodeURIComponent(target.profileId)}/voice-deliveries/call`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-JOBN-Session": sessionToken,
          },
          body: JSON.stringify(requestBody),
        },
      );

      if (phoneRequestVersionRef.current !== currentVersion) return;

      if (!response.ok) {
        let errorPayload: unknown = null;
        try {
          errorPayload = await response.json();
        } catch {
          /* Non-JSON error body remains sanitized. */
        }
        const parsed = extractApiError(errorPayload);

        if (response.status === 409 && parsed.code === "stale_briefing_digest") {
          clearPhoneDeliveryState(false);
          setBriefing(null);
          setConsentChecked(false);
          setFallbackMessage(null);
          revokeCurrentAudioUrl();
          setErrorMessage(
            "El resumen cambió porque los datos de JOBN fueron actualizados. Prepáralo de nuevo antes de realizar una llamada.",
          );
          setStatusMessage("");
          return;
        }
        if (parsed.code === "phone_briefing_too_long") {
          setPhoneErrorMessage(
            "Este resumen es demasiado largo para una llamada. El audio dentro de JOBN sigue disponible.",
          );
          setPhoneStatusMessage("");
          return;
        }
        if (parsed.code === "invalid_phone_number") {
          setPhoneErrorMessage(
            "Introduce un número de teléfono válido en formato internacional (por ejemplo +34600123456).",
          );
          setPhoneStatusMessage("");
          return;
        }
        if (parsed.code === "duplicate_call_in_progress") {
          setPhoneErrorMessage("Esta llamada ya está en curso.");
          setPhoneStatusMessage("");
          return;
        }
        if (parsed.code === "call_concurrency_limit_reached") {
          setPhoneErrorMessage(
            "Hay otras llamadas de voz en curso. Inténtalo de nuevo en unos segundos.",
          );
          setPhoneStatusMessage("");
          return;
        }
        if (response.status === 401) {
          setPhoneErrorMessage(
            "Sesión local no válida. Recarga la página para volver a intentarlo.",
          );
        } else if (response.status === 423) {
          setPhoneErrorMessage("El almacenamiento cifrado está bloqueado.");
        } else {
          setPhoneErrorMessage(parsed.message);
        }
        setPhoneStatusMessage("");
        return;
      }

      const result = (await response.json()) as VoiceDeliveryCallResult;
      if (phoneRequestVersionRef.current !== currentVersion) return;

      setPhonePreview(result.preview);

      if (result.status === "call_accepted" && result.call_accepted === true) {
        setPhoneCallAccepted(true);
        setPhoneCallUuid(result.call_uuid ?? null);
        setPhoneFallbackNotice(null);
        setPhoneStatusMessage("Vonage aceptó la solicitud de llamada.");
        return;
      }

      if (result.status === "delivery_unavailable") {
        setPhoneCallAccepted(false);
        setPhoneCallUuid(null);
        setPhoneFallbackNotice("Llamadas de Vonage no disponibles.");
        setPhoneStatusMessage("");
        return;
      }

      if (result.fallback_reason === "provider_rate_limited") {
        setPhoneErrorMessage("Vonage alcanzó temporalmente el límite de llamadas.");
      } else if (result.fallback_reason === "provider_timeout") {
        setPhoneErrorMessage("No se pudo confirmar la creación de la llamada.");
      } else {
        setPhoneErrorMessage(
          "No se pudo completar la solicitud de llamada. El resumen y el audio dentro de JOBN siguen funcionando normalmente.",
        );
      }
      setPhoneStatusMessage("");
    } catch {
      if (phoneRequestVersionRef.current !== currentVersion) return;
      setPhoneCallAccepted(false);
      setPhoneCallUuid(null);
      setPhoneErrorMessage("No se pudo confirmar la creación de la llamada.");
      setPhoneStatusMessage("");
    } finally {
      if (phoneRequestVersionRef.current === currentVersion) {
        setPlacingPhoneCall(false);
      }
    }
  }

  const isBusy =
    preparingTranscript || synthesizingAudio || preparingPhoneDelivery || placingPhoneCall;
  const headingText =
    target.kind === "match" ? "Resumen de voz" : "Resumen de voz de la candidatura";
  const phoneCallCtaLabel = CALL_CTA_LABELS[phonePreview?.language ?? language];

  return (
    <section className="panel" aria-labelledby={headingId}>
      <h3 id={headingId}>{headingText}</h3>
      {contextLabel && <p className="hint">{contextLabel}</p>}

      <div className="field">
        <label htmlFor={languageId}>Idioma del resumen</label>
        <select
          id={languageId}
          value={language}
          onChange={(event) => handleLanguageChange(event.target.value as VoiceBriefingLanguage)}
          disabled={isBusy}
        >
          {LANGUAGE_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </div>

      <div className="button-row">
        <button
          type="button"
          onClick={() => void handlePrepareTranscript()}
          disabled={!sessionToken || isBusy}
        >
          {preparingTranscript ? "Preparando resumen local…" : "Preparar resumen de voz"}
        </button>
      </div>

      <div className="announcer" role="status" aria-live="polite">
        {statusMessage}
      </div>

      {errorMessage && (
        <div className="error-banner" role="alert">
          {errorMessage}
        </div>
      )}

      {briefing && (
        <div className="fact">
          <header>
            <h4>Resumen preparado</h4>
            <span className="meta">{briefing.character_count} caracteres</span>
          </header>

          <blockquote>{briefing.transcript}</blockquote>

          <p className="hint">
            Este texto fue generado localmente a partir de evidencia validada por JOBN.
          </p>

          <p className="privacy-note">
            <strong>JOBN prepara. Tú decides y envías.</strong> El audio nunca autoriza ni ejecuta
            acciones de candidatura. {t("apps.humanBoundaryNotice")}
          </p>

          {!briefing.external_tts_available ? (
            <div className="privacy-note" role="status">
              <p>
                <strong>Audio de ElevenLabs no disponible</strong>
              </p>
              <p className="hint">
                El resumen local sigue disponible y el resto de JOBN funciona normalmente.
              </p>
            </div>
          ) : (
            <div>
              <div className="external-warning">
                <p>
                  <strong>Aviso de privacidad externa:</strong> Para generar audio, JOBN enviará
                  únicamente este resumen minimizado a ElevenLabs. Solo se envía el resumen
                  minimizado que acabas de revisar.
                </p>
                <p className="hint">{briefing.external_synthesis_disclosure}</p>
              </div>

              <div className="checks">
                <label htmlFor={consentId}>
                  <input
                    id={consentId}
                    type="checkbox"
                    checked={consentChecked}
                    onChange={(event) => setConsentChecked(event.target.checked)}
                    disabled={isBusy}
                  />
                  Autorizo enviar este resumen minimizado a ElevenLabs para generar audio.
                </label>
              </div>

              <div className="button-row">
                <button
                  className="primary"
                  type="button"
                  onClick={() => void handleSynthesizeAudio()}
                  disabled={!sessionToken || !consentChecked || isBusy}
                >
                  {synthesizingAudio
                    ? "Generando audio con ElevenLabs…"
                    : "Generar audio con ElevenLabs"}
                </button>
              </div>
            </div>
          )}

          {fallbackMessage !== null && (
            <div className="external-warning" role="status">
              <p>
                <strong>No se pudo generar audio. El resumen local sigue disponible.</strong>
              </p>
              {fallbackMessage && <p className="hint">{fallbackMessage}</p>}
            </div>
          )}

          {audioGeneratedByProvider && audioUrl && (
            <div>
              <p>
                <span className="badge confirmed">Audio generado con ElevenLabs</span>
              </p>
              <audio
                controls
                preload="none"
                src={audioUrl}
                aria-label={
                  target.kind === "match"
                    ? "Audio generado con ElevenLabs para el resumen de coincidencia"
                    : "Audio generado con ElevenLabs para el resumen de candidatura"
                }
              />
            </div>
          )}

          <section className="panel" aria-labelledby={phoneHeadingId}>
            <h4 id={phoneHeadingId}>Llamada al teléfono</h4>

            <div className="field">
              <label htmlFor={phoneInputId}>Número de teléfono</label>
              <input
                id={phoneInputId}
                type="tel"
                inputMode="tel"
                autoComplete="off"
                placeholder="+34600123456"
                aria-describedby={phoneHintId}
                value={phoneNumber}
                onChange={(event) => handlePhoneNumberChange(event.target.value)}
                disabled={isBusy}
              />
              <p id={phoneHintId} className="hint">
                El número no se guarda en JOBN.
              </p>
            </div>

            <div className="button-row">
              <button
                type="button"
                onClick={() => void handlePreparePhoneDelivery()}
                disabled={!sessionToken || !phoneNumber || isBusy}
              >
                {preparingPhoneDelivery ? "Preparando llamada…" : "Preparar llamada"}
              </button>
            </div>

            <div className="announcer" role="status" aria-live="polite">
              {phoneStatusMessage}
            </div>

            {phoneErrorMessage && (
              <div className="error-banner" role="alert">
                {phoneErrorMessage}
              </div>
            )}

            {phonePreview && (
              <div className="fact">
                <header>
                  <h5>Resumen para llamada</h5>
                  <span className="meta">
                    {phonePreview.character_count} / {phonePreview.max_characters} caracteres
                  </span>
                </header>

                <blockquote>{phonePreview.transcript}</blockquote>

                {phonePreview.exceeds_max_length ? (
                  <div className="external-warning" role="status">
                    <p>
                      <strong>
                        Este resumen es demasiado largo para una llamada. El audio dentro de JOBN
                        sigue disponible.
                      </strong>
                    </p>
                  </div>
                ) : (
                  <div>
                    <div className="external-warning">
                      <p>
                        <strong>Aviso de envío externo:</strong> Para realizar la llamada, JOBN
                        enviará este número y el resumen minimizado a Vonage.
                      </p>
                      <p className="hint">{phonePreview.provider_disclosure}</p>
                    </div>

                    <div className="checks">
                      <label htmlFor={phoneConsentId}>
                        <input
                          id={phoneConsentId}
                          type="checkbox"
                          checked={phoneConsentChecked}
                          onChange={(event) => setPhoneConsentChecked(event.target.checked)}
                          disabled={isBusy}
                        />
                        Autorizo a JOBN a enviar este número y el resumen que acabo de revisar a
                        Vonage para realizar una llamada.
                      </label>
                    </div>

                    {!phonePreview.phone_delivery_available ? (
                      <div className="privacy-note" role="status">
                        <p>
                          <strong>Llamadas de Vonage no disponibles.</strong>
                        </p>
                        <p className="hint">
                          El resumen y el audio dentro de JOBN siguen funcionando normalmente.
                        </p>
                      </div>
                    ) : (
                      <div className="button-row">
                        <button
                          className="primary"
                          type="button"
                          onClick={() => void handlePlacePhoneCall()}
                          disabled={
                            !sessionToken ||
                            !phoneConsentChecked ||
                            !isValidE164Phone(phoneNumber) ||
                            isBusy
                          }
                        >
                          {placingPhoneCall
                            ? "Enviando solicitud a Vonage…"
                            : phoneCallCtaLabel}
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {phoneFallbackNotice && (
                  <div className="privacy-note" role="status">
                    <p>
                      <strong>{phoneFallbackNotice}</strong>
                    </p>
                    <p className="hint">
                      El resumen y el audio dentro de JOBN siguen funcionando normalmente.
                    </p>
                  </div>
                )}

                {phoneCallAccepted && (
                  <div className="privacy-note" role="status">
                    <p>
                      <span className="badge confirmed">
                        Vonage aceptó la solicitud de llamada.
                      </span>
                    </p>
                    {phoneCallUuid && <p className="hint">Referencia temporal: {phoneCallUuid}</p>}
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      )}
    </section>
  );
}
