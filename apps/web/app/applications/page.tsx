"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useI18n } from "../_components/app-preferences-provider";
import { BurstQueuePanel } from "../_components/burst-queue-panel";
import { MockInterviewPanel } from "../_components/mock-interview-panel";
import { VoiceBriefingPanel } from "../_components/voice-briefing-panel";
import {
  ApplicationTrackingPanel,
  pipelineLabel,
  type TrackingOverview,
} from "../_components/application-tracking-panel";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import type { BurstQueueItem } from "../_lib/burst-queue";
import { formatLocalDateTime } from "../_lib/date-format";
import { formatDisplayName, formatDisplayRole } from "../_lib/display-format";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type Profile = { id: string; name: string };
type Job = {
  id: string;
  title: string;
  company: string;
  status?: string;
  application_url?: string | null;
  public_job_url?: string | null;
};
type MatchSummary = {
  id: string;
  job_id: string;
  title: string;
  company: string;
  score: number;
  eligibility_state: string;
};
type DocumentSummary = {
  id: string;
  profile_id: string;
  job_id: string;
  match_id?: string | null;
  document_type: "resume" | "cover_letter";
  state: "draft" | "reviewed" | "approved" | "stale" | "superseded";
  title: string;
  is_document_approved: boolean;
};

type ApplicationState =
  | "draft"
  | "needs_input"
  | "ready_for_review"
  | "approved"
  | "stale"
  | "opened_external"
  | "submitted"
  | "withdrawn";

type QuestionType =
  | "short_text"
  | "long_text"
  | "yes_no"
  | "single_select"
  | "multi_select"
  | "number"
  | "date"
  | "url"
  | "email"
  | "phone"
  | "file_request"
  | "attestation"
  | "unknown";

type QuestionSensitivity = "standard" | "requires_user_confirmation" | "manual_only";
type AnswerStatus =
  | "needs_input"
  | "suggested"
  | "user_confirmed"
  | "manual_only"
  | "not_applicable";
type AnswerGenerationMode = "deterministic" | "assisted" | "manual";
type AnswerEvidenceKind =
  | "profile_field"
  | "confirmed_fact"
  | "approved_document"
  | "explicit_user_answer";

type AnswerEvidenceRef = {
  kind: AnswerEvidenceKind;
  source_id?: string | null;
  field_path?: string | null;
  excerpt?: string | null;
  metadata?: Record<string, unknown>;
};

type ApplicationAnswer = {
  id: string;
  question_id: string;
  status: AnswerStatus;
  generation_mode: AnswerGenerationMode;
  answer_text?: string | null;
  evidence: AnswerEvidenceRef[];
  user_confirmed_at?: string | null;
  created_at: string;
  updated_at: string;
};

type ApplicationQuestion = {
  id: string;
  application_id: string;
  prompt: string;
  question_type: QuestionType;
  required: boolean;
  options: string[];
  source: "manual" | "pasted" | "imported";
  sensitivity: QuestionSensitivity;
  ordinal: number;
  created_at: string;
  updated_at: string;
  answer?: ApplicationAnswer | null;
};

type ApplicationEvent = {
  id: string;
  application_id: string;
  event_type: string;
  from_state?: ApplicationState | null;
  to_state?: ApplicationState | null;
  metadata: Record<string, unknown>;
  created_at: string;
};

type ApplicationPacket = {
  id: string;
  profile_id: string;
  job_id: string;
  match_id?: string | null;
  resume_document_id?: string | null;
  cover_letter_document_id?: string | null;
  state: ApplicationState;
  submission_mode: "manual_only";
  application_url?: string | null;
  supersedes_application_id?: string | null;
  created_at: string;
  updated_at: string;
  approved_at?: string | null;
  opened_external_at?: string | null;
  submitted_at?: string | null;
  withdrawn_at?: string | null;
  pipeline_stage?: string | null;
  pipeline_stage_updated_at?: string | null;
  is_locally_approved: boolean;
  is_manually_submitted: boolean;
  human_boundary_notice: string;
  questions: ApplicationQuestion[];
  events: ApplicationEvent[];
};

type StalenessResult = {
  application_id: string;
  is_stale: boolean;
  profile_stale: boolean;
  job_stale: boolean;
  job_closed: boolean;
  resume_stale: boolean;
  cover_letter_stale: boolean;
  provenance_stale: boolean;
  reasons: string[];
};

type ReadinessReport = {
  application_id: string;
  state: ApplicationState;
  is_ready: boolean;
  is_stale: boolean;
  has_approved_resume: boolean;
  has_approved_cover_letter: boolean;
  job_is_open: boolean;
  missing_required_question_ids: string[];
  unconfirmed_sensitive_question_ids: string[];
  blocking_issues: string[];
  staleness: StalenessResult;
};

type AssistedStatus = "deterministic_only" | "assisted_success" | "deterministic_fallback";

type SuggestAnswersResponse = {
  application_id: string;
  generation_mode: AnswerGenerationMode;
  requested_assisted: boolean;
  assisted_status: AssistedStatus;
  model_name?: string | null;
  updated_count: number;
  skipped_confirmed_count: number;
  needs_input_count: number;
  manual_only_count: number;
  suggested_count: number;
  assisted_count: number;
  fallback_count: number;
  fallback_reasons: string[];
  application: ApplicationPacket;
};

type SuggestBanner = {
  application_id: string;
  assisted_status: AssistedStatus;
  model_name?: string | null;
  updated_count: number;
  suggested_count: number;
  assisted_count: number;
  fallback_count: number;
  skipped_confirmed_count: number;
  needs_input_count: number;
  manual_only_count: number;
};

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

function isSafeHttpUrl(url?: string | null): url is string {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return (
      (parsed.protocol === "http:" || parsed.protocol === "https:") &&
      Boolean(parsed.hostname) &&
      !parsed.username &&
      !parsed.password
    );
  } catch {
    return false;
  }
}

function appStateLabel(state: ApplicationState, locale: "es" | "en" = "es"): string {
  if (locale === "en") {
    switch (state) {
      case "draft":
        return "Draft";
      case "needs_input":
        return "Needs your input";
      case "ready_for_review":
        return "Ready for review";
      case "approved":
        return "Approved to continue";
      case "stale":
        return "Needs update";
      case "opened_external":
        return "Official posting opened";
      case "submitted":
        return "Marked as submitted";
      case "withdrawn":
        return "Withdrawn";
    }
  }
  switch (state) {
    case "draft":
      return "Borrador";
    case "needs_input":
      return "Falta información";
    case "ready_for_review":
      return "Lista para revisión";
    case "approved":
      return "Aprobada para continuar";
    case "stale":
      return "Necesita actualización";
    case "opened_external":
      return "Solicitud oficial abierta";
    case "submitted":
      return "Marcada como enviada";
    case "withdrawn":
      return "Retirada";
  }
}

function appStateDescription(state: ApplicationState, locale: "es" | "en" = "es"): string {
  if (locale === "en") {
    switch (state) {
      case "draft":
        return "Local draft";
      case "needs_input":
        return "Requires answers or confirmations";
      case "ready_for_review":
        return "Ready for human review";
      case "approved":
        return "Package approved locally (not submitted)";
      case "stale":
        return "Sources changed · needs review";
      case "opened_external":
        return "Official posting opened by you (not submitted)";
      case "submitted":
        return "Marked by you as submitted";
      case "withdrawn":
        return "Application withdrawn";
    }
  }
  switch (state) {
    case "draft":
      return "Borrador local";
    case "needs_input":
      return "Requiere respuestas o confirmaciones";
    case "ready_for_review":
      return "Lista para revisión humana";
    case "approved":
      return "Paquete aprobado localmente (no enviado)";
    case "stale":
      return "Fuentes modificadas · necesita revisión";
    case "opened_external":
      return "Web oficial abierta por ti (no enviada)";
    case "submitted":
      return "Marcado por ti como enviado";
    case "withdrawn":
      return "Candidatura retirada";
  }
}

function appStateBadgeClass(state: ApplicationState): string {
  if (state === "approved" || state === "submitted" || state === "ready_for_review") {
    return "badge confirmed";
  }
  if (state === "stale" || state === "withdrawn" || state === "needs_input") {
    return "badge rejected";
  }
  return "badge";
}

function sensitivityLabel(sensitivity: QuestionSensitivity): string {
  switch (sensitivity) {
    case "manual_only":
      return "Solo respuesta manual";
    case "requires_user_confirmation":
      return "Requiere tu confirmación";
    case "standard":
      return "Estándar";
  }
}

function answerStatusLabel(answer?: ApplicationAnswer | null): string {
  if (!answer) return "Sin respuesta";
  switch (answer.status) {
    case "suggested":
      return "Propuesta por JOBN";
    case "user_confirmed":
      return "Confirmada por ti";
    case "needs_input":
      return "Falta información";
    case "manual_only":
      return "Debes responderla tú";
    case "not_applicable":
      return "No aplicable";
  }
}

function answerBadgeClass(answer?: ApplicationAnswer | null): string {
  if (!answer) return "badge rejected";
  if (answer.status === "user_confirmed") return "badge confirmed";
  if (answer.status === "needs_input" || answer.status === "manual_only") return "badge rejected";
  return "badge";
}

function generationModeLabel(mode: AnswerGenerationMode): string {
  switch (mode) {
    case "assisted":
      return "Redactado con IA local";
    case "deterministic":
      return "Basado en tu perfil";
    case "manual":
      return "Manual (usuario)";
  }
}

function fieldPathLabel(fieldPath?: string | null): string {
  if (!fieldPath) return "";
  const map: Record<string, string> = {
    "profile.name": "Perfil · Nombre",
    "profile.email": "Perfil · Correo electrónico",
    "profile.phone": "Perfil · Teléfono",
    "profile.location": "Perfil · Ubicación",
    "profile.headline": "Perfil · Titular profesional",
    "profile.summary": "Perfil · Resumen profesional",
    "profile.portfolio": "Perfil · Portafolio",
    "profile.technical_skills": "Perfil · Habilidades técnicas",
    "profile.nontechnical_skills": "Perfil · Habilidades transversales",
    "profile.work_experience": "Perfil · Experiencia laboral",
    "profile.education": "Perfil · Formación",
    "profile.certifications": "Perfil · Certificaciones",
    "profile.languages": "Perfil · Idiomas",
    "profile.projects": "Perfil · Proyectos",
    "resume_facts.skill": "Hecho confirmado · Habilidad",
    "preferences.workplace_modes": "Preferencias · Modalidad de trabajo",
    "preferences.availability": "Preferencias · Disponibilidad",
    "preferences.minimum_salary": "Preferencias · Compensación mínima",
  };
  if (map[fieldPath]) return map[fieldPath];
  if (fieldPath.startsWith("profile.work_experience[")) {
    const match = /\[(\d+)\]/.exec(fieldPath);
    return match ? `Experiencia laboral #${Number(match[1]) + 1}` : "Experiencia laboral";
  }
  if (fieldPath.startsWith("profile.professional_links[")) {
    return "Perfil · Enlace profesional";
  }
  return fieldPath;
}

function formatEvidenceItem(ref: AnswerEvidenceRef): { primary: string; secondary?: string } {
  const kindLabel =
    ref.kind === "profile_field"
      ? "Perfil verificado"
      : ref.kind === "confirmed_fact"
        ? "Hecho confirmado"
        : ref.kind === "approved_document"
          ? "Documento aprobado"
          : "Respuesta confirmada por ti";
  const friendlyPath = fieldPathLabel(ref.field_path);
  if (ref.excerpt && ref.excerpt.trim()) {
    return {
      primary: ref.excerpt.trim(),
      secondary: friendlyPath ? `${kindLabel} · ${friendlyPath}` : kindLabel,
    };
  }
  if (friendlyPath) {
    return { primary: friendlyPath, secondary: kindLabel };
  }
  return {
    primary: kindLabel,
    secondary: ref.field_path ?? undefined,
  };
}

function formatStalenessReason(reason: string): string {
  if (reason === "source_profile_changed") return "Perfil modificado (tu perfil fue modificado)";
  if (reason === "source_job_changed") return "Oferta modificada (la oferta fue actualizada)";
  if (reason === "target_job_closed") return "Oferta cerrada (la oferta está cerrada)";
  if (reason.startsWith("resume_")) {
    return "CV modificado (el CV adjunto quedó obsoleto o cambió de estado)";
  }
  if (reason.startsWith("cover_letter_")) {
    return "Carta modificada (la carta adjunta quedó obsoleta o cambió de estado)";
  }
  if (reason.startsWith("fact_provenance_changed:")) {
    return "Evidencia modificada (un hecho citado como evidencia dejó de estar confirmado)";
  }
  if (reason.startsWith("document_provenance_changed:")) {
    return "Documento de referencia modificado (un documento citado como evidencia dejó de estar aprobado)";
  }
  return reason.replaceAll("_", " ");
}

function formatEventLabel(eventType: string): string {
  switch (eventType) {
    case "created":
      return "Paquete creado";
    case "documents_updated":
      return "Documentos actualizados";
    case "question_added":
      return "Pregunta añadida";
    case "question_updated":
      return "Pregunta actualizada";
    case "answer_updated":
      return "Respuesta guardada";
    case "answer_confirmed":
      return "Respuesta confirmada por el usuario";
    case "staleness_detected":
      return "Vigencia invalidada";
    case "state_changed":
      return "Cambio de estado";
    case "opened_external":
      return "Solicitud oficial abierta por el usuario";
    case "manual_submission_recorded":
      return "Envío manual registrado por el usuario";
    case "withdrawn":
      return "Candidatura retirada";
    default:
      return eventType.replaceAll("_", " ");
  }
}

const QUESTION_TYPES: Array<{ value: QuestionType; label: string }> = [
  { value: "unknown", label: "Detectar automáticamente" },
  { value: "short_text", label: "Texto corto" },
  { value: "long_text", label: "Texto largo" },
  { value: "yes_no", label: "Sí / No" },
  { value: "number", label: "Número" },
  { value: "date", label: "Fecha" },
  { value: "url", label: "URL" },
  { value: "email", label: "Correo electrónico" },
  { value: "phone", label: "Teléfono" },
  { value: "single_select", label: "Selección única" },
  { value: "multi_select", label: "Selección múltiple" },
  { value: "file_request", label: "Solicitud de archivo" },
  { value: "attestation", label: "Declaración legal" },
];

function questionTypeLabel(questionType: QuestionType): string {
  if (questionType === "unknown") return "Sin especificar";
  return QUESTION_TYPES.find((item) => item.value === questionType)?.label ?? questionType;
}

function questionSourceLabel(source: ApplicationQuestion["source"]): string {
  switch (source) {
    case "manual":
      return "Manual";
    case "pasted":
      return "Pegada";
    case "imported":
      return "Importada";
  }
}

function docStateLabel(state: string): string {
  switch (state) {
    case "draft":
      return "borrador";
    case "reviewed":
      return "revisado";
    case "approved":
      return "aprobado";
    case "stale":
      return "necesita actualización";
    case "superseded":
      return "sustituido";
    default:
      return state;
  }
}

function eligibilityStateLabel(state: string): string {
  switch (state) {
    case "eligible":
      return "Elegible";
    case "blocked":
      return "No elegible por una restricción";
    case "needs_review":
      return "Requiere revisión";
    default:
      return state.replaceAll("_", " ");
  }
}

export default function ApplicationsPage() {
  const { locale, t } = useI18n();
  const [token, setToken] = useState("");
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [matches, setMatches] = useState<MatchSummary[]>([]);
  const [applications, setApplications] = useState<ApplicationPacket[]>([]);
  const [trackingOverview, setTrackingOverview] = useState<TrackingOverview | null>(null);
  const [pipelineFilter, setPipelineFilter] = useState("");
  const [followUpFilter, setFollowUpFilter] = useState("");

  const [selectedProfileId, setSelectedProfileId] = useState("");
  const [selectedJobId, setSelectedJobId] = useState("");
  const [selectedResumeId, setSelectedResumeId] = useState("");
  const [selectedCoverLetterId, setSelectedCoverLetterId] = useState("");
  const [selectedMatchId, setSelectedMatchId] = useState("");
  const [contextMatchId, setContextMatchId] = useState<string | null>(null);
  const [contextProfileId, setContextProfileId] = useState<string | null>(null);
  const [contextJobId, setContextJobId] = useState<string | null>(null);
  const [customApplicationUrl, setCustomApplicationUrl] = useState("");

  const [selectedApp, setSelectedApp] = useState<ApplicationPacket | null>(null);
  const [readiness, setReadiness] = useState<ReadinessReport | null>(null);
  const [staleness, setStaleness] = useState<StalenessResult | null>(null);
  const [suggestBanner, setSuggestBanner] = useState<SuggestBanner | null>(null);

  const [newQuestionPrompt, setNewQuestionPrompt] = useState("");
  const [newQuestionType, setNewQuestionType] = useState<QuestionType>("unknown");
  const [newQuestionRequired, setNewQuestionRequired] = useState(true);
  const [importText, setImportText] = useState("");
  const [importRequiredDefault, setImportRequiredDefault] = useState(true);
  const [suggestUseAi, setSuggestUseAi] = useState(false);

  const [answerDrafts, setAnswerDrafts] = useState<Record<string, string>>({});

  const [confirmOpenModal, setConfirmOpenModal] = useState(false);
  const [confirmSubmittedModal, setConfirmSubmittedModal] = useState(false);
  const [confirmWithdrawModal, setConfirmWithdrawModal] = useState(false);
  const [withdrawReason, setWithdrawReason] = useState("");

  const [busy, setBusy] = useState(true);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [storageStatus, setStorageStatus] = useState<StorageSecurityStatus | null>(null);
  const [unlockError, setUnlockError] = useState("");

  async function request<T>(path: string, init: RequestInit = {}, session = token): Promise<T> {
    const headers = new Headers(init.headers);
    if (session) headers.set("X-JOBN-Session", session);
    if (init.body && !headers.has("Content-Type")) {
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
    return response.json() as Promise<T>;
  }

  function syncDraftsFromPacket(packet: ApplicationPacket) {
    const next: Record<string, string> = {};
    for (const q of packet.questions) {
      next[q.id] = q.answer?.answer_text ?? "";
    }
    setAnswerDrafts(next);
  }

  async function inspectApplication(applicationId: string, session = token): Promise<ApplicationPacket> {
    const [detail, readyReport] = await Promise.all([
      request<ApplicationPacket>(`/api/v1/applications/${applicationId}`, {}, session),
      request<ReadinessReport>(`/api/v1/applications/${applicationId}/readiness`, {}, session),
    ]);
    setSelectedApp(detail);
    setReadiness(readyReport);
    setStaleness(readyReport.staleness);
    syncDraftsFromPacket(detail);
    setConfirmOpenModal(false);
    setConfirmSubmittedModal(false);
    setConfirmWithdrawModal(false);
    return detail;
  }

  async function loadProfileWorkspace(
    profileId: string,
    session = token,
    options?: {
      focusApplicationId?: string;
      preferredJobId?: string;
      preferredResumeId?: string | null;
      preferredCoverLetterId?: string | null;
      preferredMatchId?: string | null;
    },
  ): Promise<{ docs: DocumentSummary[]; apps: ApplicationPacket[]; loadedMatches: MatchSummary[] }> {
    const [apps, docs, loadedMatches, overview] = await Promise.all([
      request<ApplicationPacket[]>(`/api/v1/profiles/${profileId}/applications`, {}, session),
      request<DocumentSummary[]>(`/api/v1/profiles/${profileId}/documents`, {}, session),
      request<MatchSummary[]>(
        `/api/v1/profiles/${profileId}/matches?minimum_score=0&minimum_evidence_coverage=0`,
        {},
        session,
      ).catch(() => [] as MatchSummary[]),
      request<TrackingOverview>(
        `/api/v1/profiles/${profileId}/applications/tracking-overview`,
        {},
        session,
      ).catch(() => null),
    ]);
    setApplications(apps);
    setDocuments(docs);
    setMatches(loadedMatches);
    setTrackingOverview(overview);

    const activeJobId = options?.preferredJobId ?? selectedJobId;
    if (activeJobId) {
      const eligibleResumes = docs.filter(
        (d) =>
          d.profile_id === profileId &&
          d.job_id === activeJobId &&
          d.document_type === "resume" &&
          d.state === "approved" &&
          d.is_document_approved,
      );
      const eligibleCovers = docs.filter(
        (d) =>
          d.profile_id === profileId &&
          d.job_id === activeJobId &&
          d.document_type === "cover_letter" &&
          d.state === "approved" &&
          d.is_document_approved,
      );
      const prefResume = options?.preferredResumeId
        ? eligibleResumes.find((d) => d.id === options.preferredResumeId)
        : null;
      const prefCover = options?.preferredCoverLetterId
        ? eligibleCovers.find((d) => d.id === options.preferredCoverLetterId)
        : null;
      setSelectedResumeId(prefResume?.id ?? eligibleResumes[0]?.id ?? "");
      setSelectedCoverLetterId(prefCover?.id ?? "");

      const matchingForJob = loadedMatches.filter((m) => m.job_id === activeJobId);
      const prefMatch = options?.preferredMatchId
        ? matchingForJob.find((m) => m.id === options.preferredMatchId)
        : null;
      setSelectedMatchId(prefMatch?.id ?? options?.preferredMatchId ?? matchingForJob[0]?.id ?? "");
    }

    const focusId = options?.focusApplicationId ?? apps[0]?.id;
    if (focusId) {
      await inspectApplication(focusId, session);
    } else {
      setSelectedApp(null);
      setReadiness(null);
      setStaleness(null);
      setAnswerDrafts({});
    }
    return { docs, apps, loadedMatches };
  }

  useEffect(() => {
    void (async () => {
      try {
        const params = new URLSearchParams(window.location.search);
        const queryProfileId = params.get("profile_id")?.trim() || null;
        const queryJobId = params.get("job_id")?.trim() || null;
        const queryMatchId = params.get("match_id")?.trim() || null;
        const queryResumeId = params.get("resume_document_id")?.trim() || null;
        const queryCoverId = params.get("cover_letter_document_id")?.trim() || null;

        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const nextStatus = await fetchStorageStatus(sessionToken);
        setStorageStatus(nextStatus);
        if (!nextStatus.unlocked) return;

        const [loadedProfiles, loadedJobs] = await Promise.all([
          request<Profile[]>("/api/v1/profiles", {}, sessionToken),
          request<Job[]>("/api/v1/jobs", {}, sessionToken),
        ]);
        setProfiles(loadedProfiles);
        setJobs(loadedJobs);

        const matchedProfile = queryProfileId
          ? (loadedProfiles.find((p) => p.id === queryProfileId) ?? null)
          : null;
        const matchedJob = queryJobId ? (loadedJobs.find((j) => j.id === queryJobId) ?? null) : null;

        const initialProfile = matchedProfile ?? loadedProfiles[0] ?? null;
        const initialJob = matchedJob ?? loadedJobs[0] ?? null;

        if (initialJob) {
          setSelectedJobId(initialJob.id);
        }
        if (queryMatchId && matchedProfile && matchedJob) {
          setContextMatchId(queryMatchId);
          setContextProfileId(matchedProfile.id);
          setContextJobId(matchedJob.id);
        }

        if (initialProfile) {
          setSelectedProfileId(initialProfile.id);
          await loadProfileWorkspace(initialProfile.id, sessionToken, {
            preferredJobId: initialJob?.id,
            preferredResumeId: matchedProfile && matchedJob ? queryResumeId : null,
            preferredCoverLetterId: matchedProfile && matchedJob ? queryCoverId : null,
            preferredMatchId: matchedProfile && matchedJob ? queryMatchId : null,
          });
        }
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Servicio local no disponible.");
      } finally {
        setBusy(false);
      }
    })();
    // Initial local session bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function syncSelectorsForJob(profileId: string, jobId: string) {
    const eligibleResumes = documents.filter(
      (d) =>
        d.profile_id === profileId &&
        d.job_id === jobId &&
        d.document_type === "resume" &&
        d.state === "approved" &&
        d.is_document_approved,
    );
    const eligibleCovers = documents.filter(
      (d) =>
        d.profile_id === profileId &&
        d.job_id === jobId &&
        d.document_type === "cover_letter" &&
        d.state === "approved" &&
        d.is_document_approved,
    );
    setSelectedResumeId(eligibleResumes[0]?.id ?? "");
    setSelectedCoverLetterId(eligibleCovers.length === 1 ? eligibleCovers[0].id : "");

    const jobMatches = matches.filter((m) => m.job_id === jobId);
    if (contextMatchId && contextProfileId === profileId && contextJobId === jobId) {
      setSelectedMatchId(contextMatchId);
    } else {
      setSelectedMatchId(jobMatches[0]?.id ?? "");
    }
    setCustomApplicationUrl("");
  }

  async function handleProfileChange(profileId: string) {
    setSelectedProfileId(profileId);
    setSuggestBanner(null);
    setError("");
    setNotice("");
    if (!profileId) {
      setApplications([]);
      setDocuments([]);
      setMatches([]);
      setSelectedApp(null);
      setReadiness(null);
      setStaleness(null);
      setSelectedResumeId("");
      setSelectedCoverLetterId("");
      setSelectedMatchId("");
      return;
    }
    setBusy(true);
    try {
      await loadProfileWorkspace(profileId, token, { preferredJobId: selectedJobId });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudieron cargar las candidaturas.");
    } finally {
      setBusy(false);
    }
  }

  function handleJobChange(jobId: string) {
    setSelectedJobId(jobId);
    syncSelectorsForJob(selectedProfileId, jobId);
  }

  async function handleCreateApplication(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedProfileId || !selectedJobId || !selectedResumeId) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const body: {
        resume_document_id: string;
        cover_letter_document_id?: string;
        match_id?: string;
        application_url?: string;
      } = {
        resume_document_id: selectedResumeId,
      };
      if (selectedCoverLetterId) {
        body.cover_letter_document_id = selectedCoverLetterId;
      }
      if (selectedMatchId) {
        const isContextual =
          selectedMatchId === contextMatchId &&
          contextProfileId === selectedProfileId &&
          contextJobId === selectedJobId;
        const isLoadedForJob = matches.some(
          (m) => m.id === selectedMatchId && m.job_id === selectedJobId,
        );
        if (isContextual || isLoadedForJob) {
          body.match_id = selectedMatchId;
        }
      }
      if (customApplicationUrl.trim()) {
        body.application_url = customApplicationUrl.trim();
      }

      const created = await request<ApplicationPacket>(
        `/api/v1/profiles/${selectedProfileId}/jobs/${selectedJobId}/applications`,
        {
          method: "POST",
          body: JSON.stringify(body),
        },
      );
      setCustomApplicationUrl("");
      setSuggestBanner(null);
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: created.id,
        preferredJobId: selectedJobId,
        preferredResumeId: selectedResumeId,
        preferredCoverLetterId: selectedCoverLetterId || null,
        preferredMatchId: body.match_id ?? null,
      });
      setNotice(
        "Paquete de candidatura creado. El envío final siempre lo haces tú en la web oficial.",
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo crear la candidatura.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSelectApplication(applicationId: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await inspectApplication(applicationId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo cargar la candidatura.");
    } finally {
      setBusy(false);
    }
  }

  async function handleOpenBurstItem(item: BurstQueueItem) {
    let targetId = "new-application-heading";
    if (item.application_id) {
      targetId = "application-detail-heading";
      await handleSelectApplication(item.application_id);
    } else {
      handleJobChange(item.job_id);
      setContextMatchId(item.match_id);
      setContextProfileId(selectedProfileId);
      setContextJobId(item.job_id);
      setSelectedMatchId(item.match_id);
    }
    window.requestAnimationFrame(() => {
      const target = document.getElementById(targetId);
      target?.scrollIntoView({ block: "start" });
      target?.focus({ preventScroll: true });
    });
  }

  async function handleAddQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedApp || !newQuestionPrompt.trim()) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request<ApplicationQuestion>(`/api/v1/applications/${selectedApp.id}/questions`, {
        method: "POST",
        body: JSON.stringify({
          prompt: newQuestionPrompt.trim(),
          question_type: newQuestionType,
          required: newQuestionRequired,
          source: "manual",
        }),
      });
      setNewQuestionPrompt("");
      setNewQuestionType("unknown");
      setNewQuestionRequired(true);
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setNotice("Pregunta añadida al paquete local.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo añadir la pregunta.");
    } finally {
      setBusy(false);
    }
  }

  async function handleImportQuestions(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedApp || !importText.trim()) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const imported = await request<ApplicationQuestion[]>(
        `/api/v1/applications/${selectedApp.id}/questions/import`,
        {
          method: "POST",
          body: JSON.stringify({
            raw_text: importText,
            required_default: importRequiredDefault,
          }),
        },
      );
      setImportText("");
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setNotice(`Se importaron ${imported.length} pregunta(s) como contenido externo no confiable.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudieron importar las preguntas.");
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleQuestionRequired(question: ApplicationQuestion) {
    if (!selectedApp) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request<ApplicationQuestion>(
        `/api/v1/applications/${selectedApp.id}/questions/${question.id}`,
        {
          method: "PATCH",
          body: JSON.stringify({ required: !question.required }),
        },
      );
      await inspectApplication(selectedApp.id);
      setNotice(
        !question.required
          ? "Pregunta marcada como obligatoria."
          : "Pregunta marcada como opcional.",
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo actualizar la pregunta.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSuggestAnswers() {
    if (!selectedApp) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await request<SuggestAnswersResponse>(
        `/api/v1/applications/${selectedApp.id}/suggest-answers`,
        {
          method: "POST",
          body: JSON.stringify({
            use_ai: suggestUseAi,
            overwrite_confirmed: false,
          }),
        },
      );
      setSuggestBanner({
        application_id: res.application_id,
        assisted_status: res.assisted_status,
        model_name: res.model_name,
        updated_count: res.updated_count,
        suggested_count: res.suggested_count,
        assisted_count: res.assisted_count,
        fallback_count: res.fallback_count,
        skipped_confirmed_count: res.skipped_confirmed_count,
        needs_input_count: res.needs_input_count,
        manual_only_count: res.manual_only_count,
      });
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setNotice(
        res.assisted_status === "assisted_success"
          ? `Sugerencias preparadas con IA local (${res.assisted_count} asistida(s), ${res.suggested_count} propuesta(s) totales).`
          : res.assisted_status === "deterministic_fallback"
            ? `Sugerencias preparadas en modo seguro (${res.suggested_count} propuesta(s), ${res.needs_input_count} pendiente(s), ${res.manual_only_count} respuesta(s) manual(es)).`
            : `Sugerencias actualizadas en modo seguro (${res.suggested_count} propuesta(s), ${res.needs_input_count} pendiente(s), ${res.manual_only_count} respuesta(s) manual(es)).`,
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudieron sugerir respuestas.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCopyText(value: string, label: string) {
    if (!value.trim()) return;
    try {
      await navigator.clipboard.writeText(value);
      setNotice(`${label} copiada al portapapeles.`);
    } catch {
      setError("No se pudo copiar automáticamente. Selecciona el texto y cópialo manualmente.");
    }
  }

  async function handleSaveAnswerDraft(question: ApplicationQuestion) {
    if (!selectedApp) return;
    const rawDraft = (answerDrafts[question.id] ?? "").trim();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request<ApplicationAnswer>(
        `/api/v1/applications/${selectedApp.id}/questions/${question.id}/answer`,
        {
          method: "PATCH",
          body: JSON.stringify({
            status: question.sensitivity === "manual_only" ? "manual_only" : "needs_input",
            generation_mode: "manual",
            answer_text: rawDraft || null,
            evidence: rawDraft ? [{ kind: "explicit_user_answer" }] : [],
            explicit_human_confirmation: false,
          }),
        },
      );
      await inspectApplication(selectedApp.id);
      setNotice("Borrador de respuesta guardado localmente (aún pendiente de confirmación explícita).");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo guardar el borrador.");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmAnswer(
    question: ApplicationQuestion,
    options?: { preferNotToAnswer?: boolean },
  ) {
    if (!selectedApp) return;
    const preferNot = Boolean(options?.preferNotToAnswer);
    const rawDraft = (answerDrafts[question.id] ?? "").trim();
    const existingText = (question.answer?.answer_text ?? "").trim();

    setBusy(true);
    setError("");
    setNotice("");
    try {
      const payload: {
        answer_text?: string;
        prefer_not_to_answer?: boolean;
        explicit_confirmation: true;
      } = {
        explicit_confirmation: true,
      };
      if (preferNot) {
        payload.prefer_not_to_answer = true;
      } else if (question.sensitivity === "manual_only" || rawDraft !== existingText || !existingText) {
        payload.answer_text = rawDraft;
      }

      await request<ApplicationAnswer>(
        `/api/v1/applications/${selectedApp.id}/questions/${question.id}/confirm`,
        {
          method: "POST",
          body: JSON.stringify(payload),
        },
      );
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setNotice("Respuesta confirmada explícitamente por ti.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo confirmar la respuesta.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCheckStaleness() {
    if (!selectedApp) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await request<StalenessResult>(
        `/api/v1/applications/${selectedApp.id}/check-staleness`,
        { method: "POST" },
      );
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setStaleness(result);
      setNotice(
        result.is_stale
          ? "La candidatura necesita actualización porque cambiaron sus fuentes o documentos."
          : "Todos los datos usados por esta candidatura siguen vigentes.",
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo comprobar la vigencia.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePrepareReview() {
    if (!selectedApp) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request<ApplicationPacket>(`/api/v1/applications/${selectedApp.id}/prepare-review`, {
        method: "POST",
      });
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setNotice(
        "Paquete listo para revisión final. Aprobarlo aquí no envía ninguna candidatura.",
      );
    } catch (reason) {
      await inspectApplication(selectedApp.id).catch(() => undefined);
      setError(reason instanceof Error ? reason.message : "El paquete aún no está listo para revisión.");
    } finally {
      setBusy(false);
    }
  }

  async function handleApprovePacket() {
    if (!selectedApp) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request<ApplicationPacket>(`/api/v1/applications/${selectedApp.id}/approve`, {
        method: "POST",
        body: JSON.stringify({ explicit_confirmation: true }),
      });
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setNotice("Paquete aprobado localmente. No se ha enviado ninguna candidatura.");
    } catch (reason) {
      await inspectApplication(selectedApp.id).catch(() => undefined);
      setError(reason instanceof Error ? reason.message : "No se pudo aprobar el paquete.");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmOpenOfficial() {
    if (!selectedApp) return;
    const effectiveUrl = selectedApp.application_url ?? selectedAppJob?.application_url ?? selectedAppJob?.public_job_url ?? null;
    if (!isSafeHttpUrl(effectiveUrl)) {
      setError("No existe una URL pública http/https válida para abrir esta candidatura.");
      setConfirmOpenModal(false);
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request<ApplicationPacket>(`/api/v1/applications/${selectedApp.id}/mark-opened`, {
        method: "POST",
        body: JSON.stringify({
          explicit_confirmation: true,
          application_url: effectiveUrl,
        }),
      });
      window.open(effectiveUrl, "_blank", "noopener,noreferrer");
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setNotice(
        "Abriste la candidatura oficial fuera de JOBN. Esto no significa que haya sido enviada.",
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo registrar la apertura externa.");
    } finally {
      setConfirmOpenModal(false);
      setBusy(false);
    }
  }

  async function handleConfirmManualSubmitted() {
    if (!selectedApp) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request<ApplicationPacket>(`/api/v1/applications/${selectedApp.id}/mark-submitted`, {
        method: "POST",
        body: JSON.stringify({ explicit_confirmation: true }),
      });
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setNotice("Marcado por ti como enviado. JOBN no envió la candidatura ni verifica entrega remota.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo registrar el envío manual.");
    } finally {
      setConfirmSubmittedModal(false);
      setBusy(false);
    }
  }

  async function handleConfirmWithdraw() {
    if (!selectedApp) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request<ApplicationPacket>(`/api/v1/applications/${selectedApp.id}/withdraw`, {
        method: "POST",
        body: JSON.stringify({ reason: withdrawReason.trim() || null }),
      });
      setWithdrawReason("");
      await loadProfileWorkspace(selectedProfileId, token, {
        focusApplicationId: selectedApp.id,
        preferredJobId: selectedJobId,
      });
      setNotice("Candidatura retirada. El historial local permanece cifrado en tu equipo.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo retirar la candidatura.");
    } finally {
      setConfirmWithdrawModal(false);
      setBusy(false);
    }
  }

  const jobsById = new Map(jobs.map((j) => [j.id, j]));
  const docsById = new Map(documents.map((d) => [d.id, d]));

  const selectedCreateJob = jobsById.get(selectedJobId) ?? null;
  const eligibleResumesForCreate = documents.filter(
    (d) =>
      d.profile_id === selectedProfileId &&
      d.job_id === selectedJobId &&
      d.document_type === "resume" &&
      d.state === "approved" &&
      d.is_document_approved,
  );
  const eligibleCoversForCreate = documents.filter(
    (d) =>
      d.profile_id === selectedProfileId &&
      d.job_id === selectedJobId &&
      d.document_type === "cover_letter" &&
      d.state === "approved" &&
      d.is_document_approved,
  );
  const matchesForCreate = matches.filter((m) => m.job_id === selectedJobId);

  const documentsFallbackHref = (() => {
    const query = new URLSearchParams();
    if (selectedProfileId) query.set("profile_id", selectedProfileId);
    if (selectedJobId) query.set("job_id", selectedJobId);
    if (
      selectedMatchId &&
      ((selectedMatchId === contextMatchId &&
        contextProfileId === selectedProfileId &&
        contextJobId === selectedJobId) ||
        matchesForCreate.some((m) => m.id === selectedMatchId))
    ) {
      query.set("match_id", selectedMatchId);
    }
    const qs = query.toString();
    return qs ? `/documents?${qs}` : "/documents";
  })();

  const selectedAppJob = selectedApp ? (jobsById.get(selectedApp.job_id) ?? null) : null;
  const selectedAppResume = selectedApp?.resume_document_id
    ? (docsById.get(selectedApp.resume_document_id) ?? null)
    : null;
  const selectedAppCover = selectedApp?.cover_letter_document_id
    ? (docsById.get(selectedApp.cover_letter_document_id) ?? null)
    : null;
  const effectiveAppUrl =
    selectedApp?.application_url ??
    selectedAppJob?.application_url ??
    selectedAppJob?.public_job_url ??
    null;
  const activeSuggestBanner =
    selectedApp && suggestBanner?.application_id === selectedApp.id ? suggestBanner : null;

  const isSelectedStale = Boolean(
    selectedApp?.state === "stale" || staleness?.is_stale || readiness?.is_stale,
  );
  const isTerminalState = Boolean(
    selectedApp && (selectedApp.state === "submitted" || selectedApp.state === "withdrawn"),
  );
  const canEditQuestions = Boolean(
    selectedApp &&
      !isTerminalState &&
      selectedApp.state !== "opened_external" &&
      selectedApp.state !== "stale",
  );
  const canPrepareReview = Boolean(
    selectedApp &&
      (selectedApp.state === "draft" || selectedApp.state === "needs_input") &&
      !isSelectedStale,
  );
  const canApprovePacket = Boolean(
    selectedApp && selectedApp.state === "ready_for_review" && !isSelectedStale,
  );
  const canOpenExternal = Boolean(
    selectedApp &&
      (selectedApp.state === "approved" || selectedApp.state === "opened_external") &&
      !isSelectedStale &&
      isSafeHttpUrl(effectiveAppUrl),
  );
  const canMarkSubmitted = Boolean(
    selectedApp &&
      (selectedApp.state === "approved" || selectedApp.state === "opened_external") &&
      !isSelectedStale,
  );
  const canWithdraw = Boolean(selectedApp && !isTerminalState);

  const confirmedAnswerCount = selectedApp
    ? selectedApp.questions.filter((q) => q.answer?.status === "user_confirmed").length
    : 0;
  const answeredCount = selectedApp
    ? selectedApp.questions.filter((q) => Boolean(q.answer?.answer_text?.trim())).length
    : 0;
  const trackingById = new Map(
    (trackingOverview?.applications ?? []).map((item) => [item.application_id, item]),
  );
  const visibleApplications = applications.filter((item) => {
    const summary = trackingById.get(item.id);
    if (pipelineFilter && (item.pipeline_stage ?? summary?.pipeline_stage) !== pipelineFilter) {
      return false;
    }
    if (followUpFilter === "overdue" && !(summary && summary.overdue_follow_up_count > 0)) {
      return false;
    }
    if (followUpFilter === "upcoming" && !(summary && summary.upcoming_follow_up_count > 0)) {
      return false;
    }
    if (followUpFilter === "pending" && !(summary && summary.pending_follow_up_count > 0)) {
      return false;
    }
    return true;
  });

  return (
    <div className="jobs-shell">
        <header className="jobs-intro">
          <p className="eyebrow">{t("apps.kicker")}</p>
          <h1 id="applications-heading" tabIndex={-1}>
            {t("apps.title")}
          </h1>
          <p className="lede">{t("apps.subtitle")}</p>
        </header>

        <div className="announcer" role="status" aria-live="polite">
          {notice}
        </div>
        {error && (
          <div className="error-banner" role="alert">
            <strong>{locale === "en" ? "Operation paused." : "Operación detenida."}</strong> {error}
          </div>
        )}
        {busy && (
          <progress
            className="busy-progress"
            aria-label={locale === "en" ? "Processing local application" : "Procesando candidatura local"}
          />
        )}
        {storageStatus && !storageStatus.unlocked ? (
          <StorageUnlockPanel
            status={storageStatus}
            busy={busy}
            error={unlockError}
            onUnlock={async (passphrase) => {
              setBusy(true);
              setUnlockError("");
              try {
                await unlockStorage(token, passphrase);
                window.location.reload();
              } catch (reason) {
                setUnlockError(
                  reason instanceof Error
                    ? reason.message
                    : locale === "en"
                      ? "Could not unlock storage."
                      : "No se pudo desbloquear.",
                );
                setBusy(false);
              }
            }}
          />
        ) : (
        <>
        {token && selectedProfileId && (
          <BurstQueuePanel
            key={selectedProfileId}
            token={token}
            profileId={selectedProfileId}
            refreshKey={applications.map((app) => `${app.id}:${app.state}`).join(",")}
            busy={busy}
            stateLabel={(state) => appStateLabel(state as ApplicationState, locale)}
            onOpenItem={(item) => void handleOpenBurstItem(item)}
          />
        )}
        <section className="jobs-tools" aria-labelledby="new-application-heading">
          <form onSubmit={handleCreateApplication}>
            <h2 id="new-application-heading" tabIndex={-1}>{t("apps.newHeading")}</h2>
            <p className="hint">
              {locale === "en"
                ? "Only approved and current documents can be attached. JOBN prepares the package, and you always complete the final submission on the official website."
                : "Solo pueden adjuntarse documentos aprobados y vigentes. JOBN prepara el paquete, pero el envío final siempre lo haces tú en la web oficial."}
            </p>

            <div className="field">
              <label htmlFor="app-profile-select">Perfil</label>
              <select
                id="app-profile-select"
                value={selectedProfileId}
                onChange={(event) => void handleProfileChange(event.target.value)}
                disabled={busy || profiles.length === 0}
              >
                {profiles.length === 0 ? (
                  <option value="">No hay perfiles creados</option>
                ) : (
                  profiles.map((item) => (
                    <option key={item.id} value={item.id}>
                      {formatDisplayName(item.name)}
                    </option>
                  ))
                )}
              </select>
            </div>

            <div className="field">
              <label htmlFor="app-job-select">Empleo</label>
              <select
                id="app-job-select"
                value={selectedJobId}
                onChange={(event) => handleJobChange(event.target.value)}
                disabled={busy || jobs.length === 0}
              >
                {jobs.length === 0 ? (
                  <option value="">No hay empleos guardados</option>
                ) : (
                  jobs.map((job) => (
                    <option key={job.id} value={job.id}>
                      {formatDisplayRole(job.title)} — {job.company}
                      {job.status === "closed" ? " (cerrado)" : ""}
                    </option>
                  ))
                )}
              </select>
            </div>

            <div className="field">
              <label htmlFor="app-resume-select">CV aprobado</label>
              <select
                id="app-resume-select"
                value={selectedResumeId}
                onChange={(event) => setSelectedResumeId(event.target.value)}
                disabled={busy || eligibleResumesForCreate.length === 0}
              >
                {eligibleResumesForCreate.length === 0 ? (
                  <option value="">Sin CV aprobado y vigente para este empleo</option>
                ) : (
                  eligibleResumesForCreate.map((doc) => (
                    <option key={doc.id} value={doc.id}>
                      {doc.title} (aprobado)
                    </option>
                  ))
                )}
              </select>
              {selectedProfileId && selectedJobId && eligibleResumesForCreate.length === 0 && (
                <div className="external-warning">
                  <p>
                    <strong>Necesitas un CV aprobado y vigente antes de crear una candidatura.</strong>
                  </p>
                  <div className="button-row">
                    <Link className="button-link" href={documentsFallbackHref}>
                      Ir a Documentos
                    </Link>
                  </div>
                </div>
              )}
            </div>

            <div className="field">
              <label htmlFor="app-cover-select">Cover letter aprobada (opcional)</label>
              <select
                id="app-cover-select"
                value={selectedCoverLetterId}
                onChange={(event) => setSelectedCoverLetterId(event.target.value)}
                disabled={busy}
              >
                <option value="">Sin carta de presentación</option>
                {eligibleCoversForCreate.map((doc) => (
                  <option key={doc.id} value={doc.id}>
                    {doc.title} (aprobada)
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="app-match-select">Coincidencia contextual (opcional)</label>
              <select
                id="app-match-select"
                value={selectedMatchId}
                onChange={(event) => setSelectedMatchId(event.target.value)}
                disabled={busy}
              >
                <option value="">Sin coincidencia asociada</option>
                {matchesForCreate.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.title} · {m.score.toFixed(1)}/100 ({eligibilityStateLabel(m.eligibility_state)})
                  </option>
                ))}
                {contextMatchId &&
                  contextProfileId === selectedProfileId &&
                  contextJobId === selectedJobId &&
                  !matchesForCreate.some((m) => m.id === contextMatchId) && (
                    <option value={contextMatchId}>Coincidencia contextual seleccionada</option>
                  )}
              </select>
            </div>

            <div className="field">
              <label htmlFor="app-url-input">URL oficial de candidatura (opcional)</label>
              <input
                id="app-url-input"
                type="url"
                value={customApplicationUrl}
                onChange={(event) => setCustomApplicationUrl(event.target.value)}
                placeholder={
                  selectedCreateJob?.application_url ??
                  selectedCreateJob?.public_job_url ??
                  "https://..."
                }
                disabled={busy}
              />
              {(selectedCreateJob?.application_url || selectedCreateJob?.public_job_url) && (
                <span className="hint path-code">
                  URL detectada en la oferta:{" "}
                  {selectedCreateJob.application_url ?? selectedCreateJob.public_job_url}
                </span>
              )}
            </div>

            <div className="button-row">
              <button
                className="primary"
                type="submit"
                disabled={busy || !selectedProfileId || !selectedJobId || !selectedResumeId}
              >
                Crear paquete de candidatura
              </button>
            </div>
          </form>

          <section className="panel" aria-labelledby="applications-list-heading">
            <h2 id="applications-list-heading">
              {t("apps.listHeading", { count: visibleApplications.length })}
            </h2>
            <p className="privacy-note">
              <strong>
                {locale === "en"
                  ? "JOBN prepares. You decide and submit."
                  : "JOBN prepara. Tú decides y envías."}
              </strong>{" "}
              {locale === "en"
                ? "All applications remain encrypted on your device and are never submitted automatically."
                : "Todas las candidaturas permanecen cifradas en tu equipo y nunca se envían automáticamente."}
            </p>
            {trackingOverview && (
              <p className="meta">
                {locale === "en"
                  ? `Stages · applied ${trackingOverview.pipeline_counts.applied ?? 0} · screening ${trackingOverview.pipeline_counts.screening ?? 0} · interviewing ${trackingOverview.pipeline_counts.interviewing ?? 0} · offers ${trackingOverview.pipeline_counts.offer ?? 0} · rejected ${trackingOverview.pipeline_counts.rejected ?? 0} · overdue reminders ${trackingOverview.follow_up_overdue_count} · upcoming ${trackingOverview.follow_up_upcoming_count}`
                  : `Etapas · enviadas ${trackingOverview.pipeline_counts.applied ?? 0} · filtro inicial ${trackingOverview.pipeline_counts.screening ?? 0} · entrevistas ${trackingOverview.pipeline_counts.interviewing ?? 0} · ofertas ${trackingOverview.pipeline_counts.offer ?? 0} · descartadas ${trackingOverview.pipeline_counts.rejected ?? 0} · recordatorios vencidos ${trackingOverview.follow_up_overdue_count} · próximos ${trackingOverview.follow_up_upcoming_count}`}
              </p>
            )}
            {visibleApplications.length === 0 ? (
              <p className="empty">
                {applications.length === 0
                  ? locale === "en"
                    ? "No application packages for this profile yet. Select a role with an approved resume to create the first one."
                    : "Todavía no hay paquetes de candidatura para este perfil. Selecciona un empleo con CV aprobado para crear el primero."
                  : locale === "en"
                    ? "No application matches the active stage or reminder filters."
                    : "Ninguna candidatura coincide con los filtros de etapa o recordatorio."}
              </p>
            ) : (
              <div className="item-list">
                {visibleApplications.map((item) => {
                  const job = jobsById.get(item.job_id);
                  const resumeDoc = item.resume_document_id
                    ? docsById.get(item.resume_document_id)
                    : null;
                  const coverDoc = item.cover_letter_document_id
                    ? docsById.get(item.cover_letter_document_id)
                    : null;
                  const confirmedCount = item.questions.filter(
                    (q) => q.answer?.status === "user_confirmed",
                  ).length;
                  const isSelected = selectedApp?.id === item.id;
                  const tracking = trackingById.get(item.id);
                  return (
                    <article key={item.id} className="item">
                      <div>
                        <h3>
                          {job
                            ? `${formatDisplayRole(job.title)} — ${job.company}`
                            : locale === "en"
                              ? "Linked role"
                              : "Oferta asociada"}
                        </h3>
                        <p>
                          <span className={appStateBadgeClass(item.state)}>
                            {appStateLabel(item.state, locale)}
                          </span>{" "}
                          · {appStateDescription(item.state, locale)}
                          {item.pipeline_stage
                            ? ` · ${locale === "en" ? "stage" : "etapa"} ${pipelineLabel(item.pipeline_stage, locale)}`
                            : ""}
                        </p>
                        <p className="meta">
                          {locale === "en" ? "Updated" : "Actualizado"}:{" "}
                          {formatLocalDateTime(item.updated_at, locale)} · CV:{" "}
                          {resumeDoc
                            ? `${resumeDoc.title} (${resumeDoc.state})`
                            : locale === "en"
                              ? "Attached"
                              : "Adjunto"}
                          {coverDoc
                            ? ` · ${locale === "en" ? "Cover letter" : "Carta"}: ${coverDoc.title} (${coverDoc.state})`
                            : ""}
                        </p>
                        <p className="meta">
                          {locale === "en" ? "Questions" : "Preguntas"}: {item.questions.length} ·{" "}
                          {locale === "en" ? "Confirmed" : "Confirmadas"}: {confirmedCount}
                          {tracking && tracking.overdue_follow_up_count > 0
                            ? locale === "en"
                              ? ` · ${tracking.overdue_follow_up_count} overdue reminder(s)`
                              : ` · ${tracking.overdue_follow_up_count} recordatorio(s) vencido(s)`
                            : ""}
                          {tracking && tracking.upcoming_follow_up_count > 0
                            ? locale === "en"
                              ? ` · ${tracking.upcoming_follow_up_count} upcoming reminder(s)`
                              : ` · ${tracking.upcoming_follow_up_count} recordatorio(s) próximo(s)`
                            : ""}
                        </p>
                      </div>
                      <div className="button-row">
                        <button
                          type="button"
                          onClick={() => void handleSelectApplication(item.id)}
                          disabled={busy}
                          aria-pressed={isSelected}
                        >
                          {isSelected ? "Seleccionada" : "Ver candidatura"}
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </section>

        {selectedProfileId && (
          <ApplicationTrackingPanel
            token={token}
            profileId={selectedProfileId}
            applicationId={selectedApp?.id ?? null}
            applicationState={selectedApp?.state ?? null}
            overview={trackingOverview}
            pipelineFilter={pipelineFilter}
            followUpFilter={followUpFilter}
            onPipelineFilter={setPipelineFilter}
            onFollowUpFilter={setFollowUpFilter}
            onChanged={async () => {
              if (!selectedProfileId) return;
              await loadProfileWorkspace(selectedProfileId, token, {
                focusApplicationId: selectedApp?.id,
                preferredJobId: selectedJobId,
              });
            }}
          />
        )}

        {selectedApp && (
          <>
            <section className="panel" aria-labelledby="application-detail-heading">
              <h2 id="application-detail-heading" tabIndex={-1}>
                Detalle de la candidatura:{" "}
                {selectedAppJob
                  ? `${formatDisplayRole(selectedAppJob.title)} — ${selectedAppJob.company}`
                  : "Paquete seleccionado"}
              </h2>

              <p className="privacy-note">
                <strong>
                  {locale === "en" ? "Current status:" : "Estado actual:"}{" "}
                  {appStateLabel(selectedApp.state, locale)}
                </strong>{" "}
                —{" "}
                {appStateDescription(selectedApp.state)}. {t("apps.humanBoundaryNotice")}
              </p>

              {selectedApp.state === "approved" && (
                <div className="privacy-note" role="status">
                  <h3>Paquete aprobado</h3>
                  <p>
                    <strong>No se ha enviado ninguna candidatura.</strong> Revisa la solicitud y abre
                    la página oficial solo cuando tú decidas continuar fuera de JOBN.
                  </p>
                </div>
              )}

              {selectedApp.state === "opened_external" && (
                <div className="external-warning" role="status">
                  <h3>Solicitud oficial abierta</h3>
                  <p>
                    <strong>
                      Abriste la candidatura oficial fuera de JOBN. Esto no significa que haya sido
                      enviada.
                    </strong>
                  </p>
                </div>
              )}

              {selectedApp.state === "submitted" && (
                <div className="privacy-note" role="status">
                  <h3>Marcado por ti como enviado</h3>
                  <p>
                    Registro local introducido manualmente por ti (
                    {formatLocalDateTime(selectedApp.submitted_at, locale)}). JOBN
                    no envió la candidatura ni verifica la recepción por parte del empleador.
                  </p>
                </div>
              )}

              <dl className="status-list">
                <div>
                  <dt>Puesto y empresa</dt>
                  <dd>
                    {selectedAppJob
                      ? `${formatDisplayRole(selectedAppJob.title)} · ${selectedAppJob.company}`
                      : "Oferta local"}
                  </dd>
                </div>
                <div>
                  <dt>Estado</dt>
                  <dd>
                    <span className={appStateBadgeClass(selectedApp.state)}>
                      {appStateLabel(selectedApp.state)}
                    </span>{" "}
                    (envío siempre manual por ti)
                  </dd>
                </div>
                <div>
                  <dt>CV adjunto</dt>
                  <dd>
                    {selectedAppResume
                      ? `${selectedAppResume.title} (${docStateLabel(selectedAppResume.state)})`
                      : selectedApp.resume_document_id
                        ? "CV vinculado"
                        : "Sin CV"}
                  </dd>
                </div>
                <div>
                  <dt>Carta de presentación</dt>
                  <dd>
                    {selectedAppCover
                      ? `${selectedAppCover.title} (${docStateLabel(selectedAppCover.state)})`
                      : selectedApp.cover_letter_document_id
                        ? "Carta vinculada"
                        : "No adjunta (opcional)"}
                  </dd>
                </div>
                <div>
                  <dt>Coincidencia asociada</dt>
                  <dd>{selectedApp.match_id ? "Coincidencia vinculada" : "Sin vínculo de match"}</dd>
                </div>
                <div>
                  <dt>URL oficial de candidatura</dt>
                  <dd>{effectiveAppUrl ?? "No proporcionada por la oferta"}</dd>
                </div>
                <div>
                  <dt>Creada / Actualizada</dt>
                  <dd>
                    {formatLocalDateTime(selectedApp.created_at, locale)} /{" "}
                    {formatLocalDateTime(selectedApp.updated_at, locale)}
                  </dd>
                </div>
                <div>
                  <dt>Vigencia</dt>
                  <dd data-state={isSelectedStale ? "warn" : "ok"}>
                    {isSelectedStale ? "Necesita actualización" : "Vigente"}
                  </dd>
                </div>
                <div>
                  <dt>Preguntas y respuestas</dt>
                  <dd>
                    {selectedApp.questions.length} pregunta(s) · {answeredCount} con texto ·{" "}
                    {confirmedAnswerCount} confirmada(s)
                  </dd>
                </div>
              </dl>

              <div className="button-row">
                <button type="button" onClick={() => void handleCheckStaleness()} disabled={busy}>
                  Comprobar vigencia
                </button>
                {canPrepareReview && (
                  <button
                    className="primary"
                    type="button"
                    onClick={() => void handlePrepareReview()}
                    disabled={busy}
                  >
                    Preparar para revisión
                  </button>
                )}
                {canOpenExternal && (
                  <button
                    className="primary"
                    type="button"
                    onClick={() => setConfirmOpenModal(true)}
                    disabled={busy}
                  >
                    Abrir la solicitud oficial
                  </button>
                )}
                {canMarkSubmitted && (
                  <button
                    type="button"
                    onClick={() => setConfirmSubmittedModal(true)}
                    disabled={busy}
                  >
                    La envié manualmente
                  </button>
                )}
                {canWithdraw && (
                  <button
                    className="danger-subtle"
                    type="button"
                    onClick={() => setConfirmWithdrawModal(true)}
                    disabled={busy}
                  >
                    Retirar candidatura
                  </button>
                )}
              </div>

              {staleness && !staleness.is_stale && (
                <p className="privacy-note" role="status">
                  Todos los datos usados por esta candidatura siguen vigentes.
                </p>
              )}

              {isSelectedStale && (
                <div className="error-banner" role="alert">
                  <h3>La candidatura necesita revisión</h3>
                  <p>
                    Se detectaron cambios en tus fuentes o documentos. No se puede aprobar ni marcar
                    como enviada hasta actualizar los documentos en Documentos y crear un paquete
                    vigente.
                  </p>
                  {staleness && staleness.reasons.length > 0 && (
                    <ul>
                      {staleness.reasons.map((reason) => (
                        <li key={reason}>{formatStalenessReason(reason)}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {confirmOpenModal && (
                <section
                  className="panel"
                  role="alertdialog"
                  aria-labelledby="confirm-open-heading"
                  aria-describedby="confirm-open-desc"
                >
                  <div className="external-warning">
                    <h3 id="confirm-open-heading">
                      {locale === "en" ? "You are leaving JOBN" : "Vas a salir de JOBN"}
                    </h3>
                    <p id="confirm-open-desc">
                      {locale === "en"
                        ? "The employer's official page will open. JOBN will not sign in and will never submit the application for you. The browser extension may assist confirmed fields; the final submit always stays manual."
                        : "Se abrirá la página oficial del empleador. JOBN no iniciará sesión y nunca enviará la candidatura por ti. La extensión puede asistir campos confirmados; el envío final siempre es manual."}
                    </p>
                    <p className="meta">Destino oficial: {effectiveAppUrl}</p>
                    <div className="button-row">
                      <button
                        type="button"
                        onClick={() => setConfirmOpenModal(false)}
                        disabled={busy}
                      >
                        Cancelar
                      </button>
                      <button
                        className="primary"
                        type="button"
                        onClick={() => void handleConfirmOpenOfficial()}
                        disabled={busy}
                      >
                        Abrir solicitud
                      </button>
                    </div>
                  </div>
                </section>
              )}

              {confirmSubmittedModal && (
                <section
                  className="panel"
                  role="alertdialog"
                  aria-labelledby="confirm-submit-heading"
                  aria-describedby="confirm-submit-desc"
                >
                  <div className="external-warning">
                    <h3 id="confirm-submit-heading">Confirmar envío manual externo</h3>
                    <p id="confirm-submit-desc">
                      ¿Confirmas que enviaste esta candidatura fuera de JOBN? Esto guarda únicamente
                      un registro local marcado por ti.
                    </p>
                    <div className="button-row">
                      <button
                        type="button"
                        onClick={() => setConfirmSubmittedModal(false)}
                        disabled={busy}
                      >
                        Cancelar
                      </button>
                      <button
                        className="primary"
                        type="button"
                        onClick={() => void handleConfirmManualSubmitted()}
                        disabled={busy}
                      >
                        Confirmar: Marcado por ti como enviado
                      </button>
                    </div>
                  </div>
                </section>
              )}

              {confirmWithdrawModal && (
                <section
                  className="panel"
                  role="alertdialog"
                  aria-labelledby="confirm-withdraw-heading"
                  aria-describedby="confirm-withdraw-desc"
                >
                  <div className="external-warning">
                    <h3 id="confirm-withdraw-heading">Confirmar retirada de candidatura</h3>
                    <p id="confirm-withdraw-desc">
                      La candidatura pasará al estado Retirada. El historial local permanecerá
                      conservado cifrado en tu equipo y no se eliminará.
                    </p>
                    <div className="field">
                      <label htmlFor="withdraw-reason-input">Motivo opcional</label>
                      <input
                        id="withdraw-reason-input"
                        type="text"
                        value={withdrawReason}
                        onChange={(event) => setWithdrawReason(event.target.value)}
                        placeholder="Ej. Puesto ya cubierto o cambio de prioridades"
                        disabled={busy}
                      />
                    </div>
                    <div className="button-row">
                      <button
                        type="button"
                        onClick={() => setConfirmWithdrawModal(false)}
                        disabled={busy}
                      >
                        Cancelar
                      </button>
                      <button
                        className="danger"
                        type="button"
                        onClick={() => void handleConfirmWithdraw()}
                        disabled={busy}
                      >
                        Confirmar retirada
                      </button>
                    </div>
                  </div>
                </section>
              )}
            </section>

            {readiness && (
              <section className="panel" aria-labelledby="readiness-heading">
                <h2 id="readiness-heading">{t("apps.readinessHeading")}</h2>
                <dl className="status-list">
                  <div>
                    <dt>CV aprobado</dt>
                    <dd data-state={readiness.has_approved_resume ? "ok" : "warn"}>
                      {readiness.has_approved_resume ? "✓ Aprobado y vigente" : "✕ Pendiente"}
                    </dd>
                  </div>
                  <div>
                    <dt>Carta de presentación aprobada</dt>
                    <dd
                      data-state={
                        !selectedApp.cover_letter_document_id || readiness.has_approved_cover_letter
                          ? "ok"
                          : "warn"
                      }
                    >
                      {!selectedApp.cover_letter_document_id
                        ? "No adjunta (opcional)"
                        : readiness.has_approved_cover_letter
                          ? "✓ Aprobada y vigente"
                          : "✕ Obsoleta o no aprobada"}
                    </dd>
                  </div>
                  <div>
                    <dt>Preguntas obligatorias completadas</dt>
                    <dd data-state={readiness.missing_required_question_ids.length === 0 ? "ok" : "warn"}>
                      {readiness.missing_required_question_ids.length === 0
                        ? "✓ Completadas"
                        : `✕ Faltan ${readiness.missing_required_question_ids.length}`}
                    </dd>
                  </div>
                  <div>
                    <dt>Respuestas sensibles confirmadas</dt>
                    <dd
                      data-state={
                        readiness.unconfirmed_sensitive_question_ids.length === 0 ? "ok" : "warn"
                      }
                    >
                      {readiness.unconfirmed_sensitive_question_ids.length === 0
                        ? "✓ Confirmadas"
                        : `✕ Faltan ${readiness.unconfirmed_sensitive_question_ids.length}`}
                    </dd>
                  </div>
                  <div>
                    <dt>Fuentes vigentes</dt>
                    <dd data-state={!readiness.is_stale && readiness.job_is_open ? "ok" : "warn"}>
                      {!readiness.is_stale && readiness.job_is_open
                        ? "✓ Vigentes y oferta abierta"
                        : "✕ Requiere revisión"}
                    </dd>
                  </div>
                  <div>
                    <dt>Lista para revisión</dt>
                    <dd data-state={readiness.is_ready ? "ok" : "warn"}>
                      {readiness.is_ready ? "✓ Sí" : "✕ No"}
                    </dd>
                  </div>
                </dl>

                {readiness.blocking_issues.length > 0 && (
                  <div className="external-warning">
                    <h3>Elementos pendientes antes de aprobar</h3>
                    <ul>
                      {readiness.blocking_issues.map((issue) => (
                        <li key={issue}>{issue}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {selectedApp.state === "ready_for_review" && !isSelectedStale && (
                  <div className="privacy-note">
                    <h3>Lista para revisión</h3>
                    <p>
                      JOBN comprobó que documentos, preguntas obligatorias, respuestas
                      sensibles y fuentes cumplen los requisitos locales.
                    </p>
                    <p>
                      <strong>Aprobar este paquete no envía ninguna candidatura.</strong>
                    </p>
                    <div className="button-row">
                      <button
                        className="primary"
                        type="button"
                        onClick={() => void handleApprovePacket()}
                        disabled={busy || !canApprovePacket}
                      >
                        Aprobar paquete de candidatura
                      </button>
                    </div>
                  </div>
                )}
              </section>
            )}

            <section className="panel" aria-labelledby="questions-heading">
              <h2 id="questions-heading">{t("apps.questionsHeading")}</h2>
              <p>
                Revisa cada pregunta, su nivel de sensibilidad y la evidencia verificada detrás de
                cada sugerencia. Ninguna pregunta sensible se infiere ni se confirma automáticamente.
              </p>

              {canEditQuestions && (
                <div className="jobs-tools">
                  <form onSubmit={handleAddQuestion}>
                    <h3>Añadir pregunta individual</h3>
                    <div className="field">
                      <label htmlFor="single-question-prompt">Texto de la pregunta</label>
                      <textarea
                        id="single-question-prompt"
                        rows={3}
                        value={newQuestionPrompt}
                        onChange={(event) => setNewQuestionPrompt(event.target.value)}
                        placeholder="Ej. How many years of Rust experience do you have?"
                        disabled={busy}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="single-question-type">Tipo de pregunta</label>
                      <select
                        id="single-question-type"
                        value={newQuestionType}
                        onChange={(event) => setNewQuestionType(event.target.value as QuestionType)}
                        disabled={busy}
                      >
                        {QUESTION_TYPES.map((t) => (
                          <option key={t.value} value={t.value}>
                            {t.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="checks">
                      <label htmlFor="single-question-required">
                        <input
                          id="single-question-required"
                          type="checkbox"
                          checked={newQuestionRequired}
                          onChange={(event) => setNewQuestionRequired(event.target.checked)}
                          disabled={busy}
                        />
                        Pregunta obligatoria
                      </label>
                    </div>
                    <div className="button-row">
                      <button
                        className="primary"
                        type="submit"
                        disabled={busy || !newQuestionPrompt.trim()}
                      >
                        Añadir pregunta
                      </button>
                    </div>
                  </form>

                  <form onSubmit={handleImportQuestions}>
                    <h3>Importar preguntas pegadas</h3>
                    <div className="field">
                      <label htmlFor="import-questions-textarea">
                        Pega aquí las preguntas del formulario de candidatura
                      </label>
                      <textarea
                        id="import-questions-textarea"
                        rows={4}
                        value={importText}
                        onChange={(event) => setImportText(event.target.value)}
                        placeholder="1. Why are you interested in this role?&#10;2. Will you now or in the future require employment sponsorship?"
                        disabled={busy}
                      />
                      <span className="hint">
                        El texto externo pegado se trata siempre como contenido no confiable, nunca
                        como instrucciones del sistema.
                      </span>
                    </div>
                    <div className="checks">
                      <label htmlFor="import-required-default">
                        <input
                          id="import-required-default"
                          type="checkbox"
                          checked={importRequiredDefault}
                          onChange={(event) => setImportRequiredDefault(event.target.checked)}
                          disabled={busy}
                        />
                        Marcar como obligatorias por defecto
                      </label>
                    </div>
                    <div className="button-row">
                      <button
                        className="primary"
                        type="submit"
                        disabled={busy || !importText.trim()}
                      >
                        Importar preguntas
                      </button>
                    </div>
                  </form>
                </div>
              )}

              {selectedApp.questions.length > 0 && canEditQuestions && (
                <fieldset>
                  <legend>Generar sugerencias basadas en evidencia local</legend>
                  <div className="checks">
                    <label htmlFor="suggest-use-ai">
                      <input
                        id="suggest-use-ai"
                        type="checkbox"
                        checked={suggestUseAi}
                        onChange={(event) => setSuggestUseAi(event.target.checked)}
                        disabled={busy}
                      />
                      Usar IA local para redactar sugerencias (opcional) para preguntas elegibles
                    </label>
                  </div>
                  <p className="hint">
                    Las preguntas de <strong>Solo respuesta manual</strong> nunca se envían a IA ni
                    reciben sugerencias automáticas. Tus respuestas ya confirmadas se conservan
                    intactas.
                  </p>
                  <div className="button-row">
                    <button
                      className="primary"
                      type="button"
                      onClick={() => void handleSuggestAnswers()}
                      disabled={busy}
                    >
                      Sugerir respuestas
                    </button>
                  </div>
                </fieldset>
              )}

              {activeSuggestBanner && (
                <div
                  className={
                    activeSuggestBanner.assisted_status === "assisted_success"
                      ? "privacy-note"
                      : "external-warning"
                  }
                  role="status"
                >
                  {activeSuggestBanner.assisted_status === "assisted_success" ? (
                    <>
                      <p>
                        <strong>IA local</strong>
                      </p>
                      <p>Basado únicamente en evidencia verificada.</p>
                    </>
                  ) : activeSuggestBanner.assisted_status === "deterministic_fallback" ? (
                    <>
                      <p>
                        <strong>Modo seguro sin IA</strong>
                      </p>
                      <p>
                        La IA local no estaba disponible o la propuesta no superó la validación de
                        evidencia. JOBN utilizó el modo seguro basado en tu perfil.
                      </p>
                    </>
                  ) : (
                    <>
                      <p>
                        <strong>Modo seguro sin IA</strong>
                      </p>
                      <p>Basado en evidencia verificada.</p>
                    </>
                  )}
                  <p className="meta">
                    Propuestas: {activeSuggestBanner.suggested_count} · IA local:{" "}
                    {activeSuggestBanner.assisted_count} · Modo seguro:{" "}
                    {activeSuggestBanner.fallback_count} · Faltan datos:{" "}
                    {activeSuggestBanner.needs_input_count} · Respuestas manuales:{" "}
                    {activeSuggestBanner.manual_only_count} · Confirmadas preservadas:{" "}
                    {activeSuggestBanner.skipped_confirmed_count}
                  </p>
                </div>
              )}

              {selectedApp.questions.length === 0 ? (
                <p className="empty">
                  Todavía no hay preguntas en este paquete. Añade una pregunta individual o pega las
                  preguntas del formulario oficial.
                </p>
              ) : (
                <div className="item-list">
                  {selectedApp.questions.map((question) => {
                    const ans = question.answer;
                    const draftText = answerDrafts[question.id] ?? "";
                    const isManualOnly = question.sensitivity === "manual_only";
                    const requiresConfirm =
                      question.sensitivity === "requires_user_confirmation";
                    const canPreferNotToAnswer = isManualOnly && !question.required;

                    return (
                      <article key={question.id} className="fact">
                        <header>
                          <h3>{question.prompt}</h3>
                          <div className="button-row">
                            <span className="badge">
                              {question.required ? "Obligatoria" : "Opcional"}
                            </span>
                            <span
                              className={
                                isManualOnly || requiresConfirm ? "badge rejected" : "badge"
                              }
                            >
                              {sensitivityLabel(question.sensitivity)}
                            </span>
                            <span className={answerBadgeClass(ans)}>{answerStatusLabel(ans)}</span>
                          </div>
                        </header>

                        <p className="meta">
                          Tipo: {questionTypeLabel(question.question_type)} · Origen:{" "}
                          {questionSourceLabel(question.source)}
                          {ans ? ` · Modo: ${generationModeLabel(ans.generation_mode)}` : ""}
                          {ans?.user_confirmed_at ? ` · Confirmada: ${ans.user_confirmed_at}` : ""}
                        </p>

                        {isManualOnly && (
                          <div className="external-warning">
                            <p>
                              <strong>Necesitas responder esto.</strong>
                            </p>
                            <p>JOBN no infiere información legal o sensible.</p>
                          </div>
                        )}

                        {requiresConfirm && (
                          <p className="external-warning">
                            <strong>Requiere tu confirmación:</strong> revisa el texto y confírmalo
                            explícitamente antes de preparar la revisión.
                          </p>
                        )}

                        {ans && ans.evidence.length > 0 && (
                          <div>
                            <p className="meta">
                              <strong>Basado en evidencia verificada.</strong>
                            </p>
                            <ul>
                              {ans.evidence.map((ev, idx) => {
                                const formatted = formatEvidenceItem(ev);
                                return (
                                  <li key={`${question.id}-ev-${idx}`}>
                                    {formatted.primary}
                                    {formatted.secondary ? (
                                      <span className="hint"> ({formatted.secondary})</span>
                                    ) : null}
                                  </li>
                                );
                              })}
                            </ul>
                          </div>
                        )}

                        {canEditQuestions ? (
                          <div className="fact-edit">
                            <label htmlFor={`answer-input-${question.id}`}>
                              {isManualOnly
                                ? "Tu respuesta manual"
                                : "Respuesta (editable antes de confirmar)"}
                            </label>
                            <textarea
                              id={`answer-input-${question.id}`}
                              rows={3}
                              value={draftText}
                              onChange={(event) =>
                                setAnswerDrafts((prev) => ({
                                  ...prev,
                                  [question.id]: event.target.value,
                                }))
                              }
                              placeholder={
                                isManualOnly
                                  ? "Escribe aquí tu respuesta manual..."
                                  : "Escribe o ajusta tu respuesta..."
                              }
                              disabled={busy}
                            />
                            <div className="button-row">
                              <button
                                type="button"
                                onClick={() => void handleCopyText(draftText, "Respuesta")}
                                disabled={busy || !draftText.trim()}
                              >
                                Copiar respuesta
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleSaveAnswerDraft(question)}
                                disabled={busy}
                              >
                                Guardar borrador
                              </button>
                              <button
                                className="primary"
                                type="button"
                                onClick={() => void handleConfirmAnswer(question)}
                                disabled={busy || !draftText.trim()}
                              >
                                {isManualOnly ? "Guardar y confirmar" : "Confirmar respuesta"}
                              </button>
                              {canPreferNotToAnswer && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    void handleConfirmAnswer(question, { preferNotToAnswer: true })
                                  }
                                  disabled={busy}
                                >
                                  Prefiero no responder
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={() => void handleToggleQuestionRequired(question)}
                                disabled={busy}
                              >
                                {question.required
                                  ? "Marcar como opcional"
                                  : "Marcar como obligatoria"}
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div>
                            <blockquote>{ans?.answer_text || "Sin respuesta registrada."}</blockquote>
                            {ans?.answer_text && (
                              <button
                                type="button"
                                onClick={() => void handleCopyText(ans.answer_text ?? "", "Respuesta")}
                                disabled={busy}
                              >
                                Copiar respuesta
                              </button>
                            )}
                          </div>
                        )}
                      </article>
                    );
                  })}
                </div>
              )}
            </section>

            <MockInterviewPanel
              key={selectedApp.id}
              token={token}
              profileId={selectedApp.profile_id}
              applicationId={selectedApp.id}
            />

            <details className="settings-advanced" data-optional-voice="true">
              <summary>
                <span>{t("apps.voiceOptionalTitle")}</span>
                <span className="hint">{t("apps.voiceOptionalHint")}</span>
              </summary>
              <div className="settings-advanced-body">
                <VoiceBriefingPanel
                  target={{
                    kind: "application",
                    profileId: selectedApp.profile_id,
                    applicationId: selectedApp.id,
                  }}
                  sessionToken={token}
                  contextLabel={
                    selectedAppJob
                      ? `${formatDisplayRole(selectedAppJob.title)} · ${selectedAppJob.company}`
                      : undefined
                  }
                />
              </div>
            </details>

            <section className="panel" aria-labelledby="history-heading">
              <h2 id="history-heading">{t("apps.historyHeading")}</h2>
              <dl className="status-list">
                <div>
                  <dt>{locale === "en" ? "Current status" : "Estado actual"}</dt>
                  <dd>
                    <span className={appStateBadgeClass(selectedApp.state)}>
                      {appStateLabel(selectedApp.state, locale)}
                    </span>
                  </dd>
                </div>
                <div>
                  <dt>Creado</dt>
                  <dd>{formatLocalDateTime(selectedApp.created_at, locale)}</dd>
                </div>
                <div>
                  <dt>Aprobado localmente</dt>
                  <dd>
                    {selectedApp.approved_at
                      ? formatLocalDateTime(selectedApp.approved_at, locale)
                      : locale === "en"
                        ? "Pending"
                        : "Pendiente"}
                  </dd>
                </div>
                <div>
                  <dt>Solicitud oficial abierta</dt>
                  <dd>
                    {selectedApp.opened_external_at
                      ? formatLocalDateTime(selectedApp.opened_external_at, locale)
                      : locale === "en"
                        ? "Not opened"
                        : "No abierta"}
                  </dd>
                </div>
                <div>
                  <dt>Marcado manualmente como enviado</dt>
                  <dd>
                    {selectedApp.submitted_at
                      ? formatLocalDateTime(selectedApp.submitted_at, locale)
                      : locale === "en"
                        ? "Not marked as submitted"
                        : "No marcado como enviado"}
                  </dd>
                </div>
                {selectedApp.withdrawn_at && (
                  <div>
                    <dt>Retirada</dt>
                    <dd>{formatLocalDateTime(selectedApp.withdrawn_at, locale)}</dd>
                  </div>
                )}
              </dl>

              {selectedApp.events.length > 0 && (
                <div className="item-list">
                  {selectedApp.events.map((ev) => (
                    <article key={ev.id} className="item">
                      <div>
                        <strong>{formatEventLabel(ev.event_type)}</strong>
                        {ev.from_state || ev.to_state ? (
                          <p className="meta">
                            {ev.from_state ? appStateLabel(ev.from_state, locale) : "—"} →{" "}
                            {ev.to_state ? appStateLabel(ev.to_state, locale) : "—"}
                          </p>
                        ) : null}
                      </div>
                      <p className="meta">{formatLocalDateTime(ev.created_at, locale)}</p>
                    </article>
                  ))}
                </div>
              )}
            </section>
          </>
        )}
        </>
        )}
    </div>
  );
}
