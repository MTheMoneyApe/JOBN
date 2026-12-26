"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useI18n } from "../_components/app-preferences-provider";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { formatDisplayName, formatDisplayRole } from "../_lib/display-format";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type Profile = { id: string; name: string };
type Job = { id: string; title: string; company: string; status?: string };

type DocumentType = "resume" | "cover_letter";
type DocumentState = "draft" | "reviewed" | "approved" | "stale" | "superseded";
type GenerationMode = "deterministic" | "assisted" | "manual";
type AssistedStatus = "deterministic_only" | "assisted_success" | "deterministic_fallback";

type DocumentDiff = {
  id: string;
  document_id: string;
  section: string;
  operation: string;
  before_text?: string | null;
  after_text?: string | null;
  reason: string;
  created_at: string;
};

type DocumentExportMetadata = {
  id: string;
  document_id: string;
  export_type: string;
  content_hash: string;
  generated_at: string;
};

type DocumentRecord = {
  id: string;
  profile_id: string;
  job_id: string;
  match_id?: string | null;
  document_type: DocumentType;
  state: DocumentState;
  generation_mode: GenerationMode;
  source_profile_hash: string;
  source_job_hash: string;
  algorithm_version: string;
  title: string;
  content_json: Record<string, unknown>;
  plain_text: string;
  supersedes_document_id?: string | null;
  created_at: string;
  updated_at: string;
  approved_at?: string | null;
  is_document_approved: boolean;
  claims: Array<{ id: string; validation_state: string; generated_text?: string }>;
  diffs: DocumentDiff[];
  exports: DocumentExportMetadata[];
  validation_findings?: string[];
};

type EditDocumentResponse = {
  document: DocumentRecord;
  validation_findings: string[];
  is_valid: boolean;
};

type GenerateResponse = {
  document: DocumentRecord;
  generation_mode: GenerationMode;
  assisted_status: AssistedStatus;
  fallback_reason?: string | null;
  warnings?: string[];
};

type DiffListResponse = {
  document_id: string;
  diffs: DocumentDiff[];
};

type StalenessResult = {
  document_id: string;
  is_stale: boolean;
  profile_stale: boolean;
  job_stale: boolean;
  source_profile_hash: string;
  current_profile_hash?: string | null;
  source_job_hash: string;
  current_job_hash?: string | null;
};

type GenerationOutcomeBanner = {
  document_id: string;
  generation_mode: GenerationMode;
  assisted_status: AssistedStatus;
  fallback_reason?: string | null;
  warnings?: string[];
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

function docTypeLabel(docType: DocumentType): string {
  return docType === "resume" ? "CV ATS" : "Carta de presentación";
}

function stateBadgeClass(state: DocumentState): string {
  if (state === "approved") return "badge confirmed";
  if (state === "stale" || state === "superseded") return "badge rejected";
  return "badge";
}

function documentStateLabel(state: DocumentState): string {
  switch (state) {
    case "draft":
      return "Borrador";
    case "reviewed":
      return "Revisado";
    case "approved":
      return "Aprobado";
    case "stale":
      return "Necesita actualización";
    case "superseded":
      return "Sustituido por una versión nueva";
  }
}

function generationModeLabel(mode: GenerationMode): string {
  switch (mode) {
    case "assisted":
      return "Asistencia local";
    case "deterministic":
      return "Basado en evidencia";
    case "manual":
      return "Editado manualmente";
  }
}

function diffOperationLabel(operation: string): string {
  switch (operation) {
    case "ADD_FROM_VERIFIED_SOURCE":
      return "Añadido desde fuente verificada";
    case "KEEP":
      return "Conservado";
    case "REORDER":
      return "Reordenado";
    case "REPHRASE":
      return "Reformulado";
    case "SHORTEN":
      return "Resumido";
    case "OMIT":
      return "Omitido";
    default:
      return operation.replaceAll("_", " ");
  }
}

function formatGenerationBanner(outcome: GenerationOutcomeBanner): string {
  if (outcome.assisted_status === "assisted_success") {
    return "Asistencia local aplicada y validada contra tu evidencia confirmada.";
  }
  if (outcome.assisted_status === "deterministic_fallback") {
    return "Se usó el modo seguro basado en evidencia porque la asistencia local no estaba disponible o no superó la validación.";
  }
  return "Documento generado únicamente a partir de evidencia confirmada.";
}

function extractSkillGaps(contentJson: Record<string, unknown>): string[] {
  const gaps = contentJson?.skill_gaps;
  if (!Array.isArray(gaps)) return [];
  return gaps.filter((item): item is string => typeof item === "string" && item.trim().length > 0);
}

function extractFilenameFromHeader(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback;
  const match = /filename="([^"]+)"/.exec(disposition);
  if (!match?.[1]) return fallback;
  const candidate = match[1].trim();
  return /^[a-z0-9][a-z0-9-]*\.(txt|docx|pdf)$/.test(candidate) ? candidate : fallback;
}

export default function DocumentsPage() {
  const { locale } = useI18n();
  const [token, setToken] = useState("");
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selectedProfileId, setSelectedProfileId] = useState("");
  const [selectedJobId, setSelectedJobId] = useState("");
  const [contextMatchId, setContextMatchId] = useState<string | null>(null);
  const [contextProfileId, setContextProfileId] = useState<string | null>(null);
  const [contextJobId, setContextJobId] = useState<string | null>(null);

  const [documentType, setDocumentType] = useState<DocumentType>("resume");
  const [useAi, setUseAi] = useState(false);

  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [selectedDoc, setSelectedDoc] = useState<DocumentRecord | null>(null);
  const [selectedDiffs, setSelectedDiffs] = useState<DocumentDiff[]>([]);
  const [staleness, setStaleness] = useState<StalenessResult | null>(null);
  const [lastOutcome, setLastOutcome] = useState<GenerationOutcomeBanner | null>(null);

  const [busy, setBusy] = useState(true);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [storageStatus, setStorageStatus] = useState<StorageSecurityStatus | null>(null);
  const [unlockError, setUnlockError] = useState("");
  const [editing, setEditing] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editPlainText, setEditPlainText] = useState("");
  const [editSummary, setEditSummary] = useState("");
  const [editFindings, setEditFindings] = useState<string[]>([]);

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

  async function inspectDocument(documentId: string, session = token): Promise<DocumentRecord> {
    const [detail, diffPayload] = await Promise.all([
      request<DocumentRecord>(`/api/v1/documents/${documentId}`, {}, session),
      request<DiffListResponse>(`/api/v1/documents/${documentId}/diff`, {}, session),
    ]);
    setSelectedDoc(detail);
    setSelectedDiffs(diffPayload.diffs);
    setStaleness(null);
    setEditing(false);
    setEditTitle(detail.title);
    setEditPlainText(detail.plain_text);
    setEditSummary(typeof detail.content_json.summary === "string" ? detail.content_json.summary : "");
    setEditFindings(detail.validation_findings ?? []);
    return detail;
  }

  async function loadProfileDocuments(
    profileId: string,
    session = token,
    focusDocumentId?: string,
  ): Promise<DocumentRecord[]> {
    const loaded = await request<DocumentRecord[]>(
      `/api/v1/profiles/${profileId}/documents`,
      {},
      session,
    );
    setDocuments(loaded);
    const targetId = focusDocumentId ?? loaded[0]?.id;
    if (targetId) {
      await inspectDocument(targetId, session);
    } else {
      setSelectedDoc(null);
      setSelectedDiffs([]);
      setStaleness(null);
    }
    return loaded;
  }

  useEffect(() => {
    void (async () => {
      try {
        const params = new URLSearchParams(window.location.search);
        const queryProfileId = params.get("profile_id");
        const queryJobId = params.get("job_id");
        const queryMatchId = params.get("match_id");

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

        const matchedQueryProfile = queryProfileId
          ? (loadedProfiles.find((item) => item.id === queryProfileId) ?? null)
          : null;
        const matchedQueryJob = queryJobId
          ? (loadedJobs.find((item) => item.id === queryJobId) ?? null)
          : null;

        const initialProfile = matchedQueryProfile ?? loadedProfiles[0] ?? null;
        const initialJob = matchedQueryJob ?? loadedJobs[0] ?? null;

        if (initialJob) {
          setSelectedJobId(initialJob.id);
        }
        if (
          queryMatchId &&
          queryMatchId.trim().length > 0 &&
          matchedQueryProfile &&
          matchedQueryJob
        ) {
          setContextMatchId(queryMatchId.trim());
          setContextProfileId(matchedQueryProfile.id);
          setContextJobId(matchedQueryJob.id);
        }
        if (initialProfile) {
          setSelectedProfileId(initialProfile.id);
          await loadProfileDocuments(initialProfile.id, sessionToken);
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

  async function handleProfileChange(profileId: string) {
    setSelectedProfileId(profileId);
    setLastOutcome(null);
    setError("");
    setNotice("");
    if (!profileId) {
      setDocuments([]);
      setSelectedDoc(null);
      setSelectedDiffs([]);
      setStaleness(null);
      return;
    }
    setBusy(true);
    try {
      await loadProfileDocuments(profileId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudieron cargar los documentos.");
    } finally {
      setBusy(false);
    }
  }

  async function generateDraft(supersedesDocumentId?: string) {
    if (!selectedProfileId || !selectedJobId) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const payload: {
        document_type: DocumentType;
        use_ai: boolean;
        match_id?: string;
        supersedes_document_id?: string;
      } = {
        document_type: documentType,
        use_ai: useAi,
      };
      if (
        contextMatchId &&
        contextProfileId === selectedProfileId &&
        contextJobId === selectedJobId
      ) {
        payload.match_id = contextMatchId;
      }
      if (supersedesDocumentId) {
        payload.supersedes_document_id = supersedesDocumentId;
      }

      const created = await request<GenerateResponse>(
        `/api/v1/profiles/${selectedProfileId}/jobs/${selectedJobId}/documents/generate`,
        {
          method: "POST",
          body: JSON.stringify(payload),
        },
      );
      const outcome: GenerationOutcomeBanner = {
        document_id: created.document.id,
        generation_mode: created.generation_mode,
        assisted_status: created.assisted_status,
        fallback_reason: created.fallback_reason,
        warnings: created.warnings ?? [],
      };
      setLastOutcome(outcome);
      await loadProfileDocuments(selectedProfileId, token, created.document.id);
      setNotice(
        `Borrador generado (${docTypeLabel(created.document.document_type)}). ${formatGenerationBanner(outcome)}`,
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo generar el borrador.");
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void generateDraft();
  }

  async function handleSelectDocument(documentId: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await inspectDocument(documentId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo cargar el documento.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCheckStaleness() {
    if (!selectedDoc) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await request<StalenessResult>(
        `/api/v1/documents/${selectedDoc.id}/check-staleness`,
        { method: "POST" },
      );
      await loadProfileDocuments(selectedProfileId, token, selectedDoc.id);
      setStaleness(result);
      setNotice(
        result.is_stale
          ? "El documento necesita actualización porque cambió tu perfil o el empleo. Genera una nueva versión."
          : "Comprobación completada: el documento sigue vigente respecto a tu perfil y al empleo.",
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo comprobar la vigencia.");
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove() {
    if (!selectedDoc) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const approved = await request<DocumentRecord>(
        `/api/v1/documents/${selectedDoc.id}/approve`,
        { method: "POST" },
      );
      await loadProfileDocuments(selectedProfileId, token, approved.id);
      setNotice(
        "Redacción del documento aprobada explícitamente. Ya puedes descargar TXT, DOCX o PDF. Esto no envía ninguna candidatura.",
      );
    } catch (reason) {
      await loadProfileDocuments(selectedProfileId, token, selectedDoc.id).catch(() => undefined);
      setError(reason instanceof Error ? reason.message : "No se pudo aprobar el documento.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCopyDocument() {
    if (!selectedDoc) return;
    try {
      await navigator.clipboard.writeText(selectedDoc.plain_text);
      setNotice("Texto del documento copiado al portapapeles.");
    } catch {
      setError("No se pudo copiar automáticamente. Selecciona el texto y cópialo manualmente.");
    }
  }

  async function handleSaveEdit() {
    if (!selectedDoc) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const payload: { title: string; plain_text?: string; content_json?: Record<string, unknown> } = {
        title: editTitle,
      };
      const originalSummary =
        typeof selectedDoc.content_json.summary === "string" ? selectedDoc.content_json.summary : "";
      if (selectedDoc.document_type === "resume" && editSummary.trim() !== originalSummary) {
        payload.content_json = { summary: editSummary.trim() };
      }
      if (editPlainText !== selectedDoc.plain_text) {
        payload.plain_text = editPlainText;
      }
      if (!payload.plain_text && !payload.content_json) {
        payload.plain_text = editPlainText;
      }
      const saved = await request<EditDocumentResponse>(`/api/v1/documents/${selectedDoc.id}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      await loadProfileDocuments(selectedProfileId, token, saved.document.id);
      setEditFindings(saved.validation_findings);
      setNotice(
        saved.is_valid
          ? "Cambios guardados. La aprobación anterior se anuló; revisa y vuelve a aprobar antes de exportar."
          : "Cambios guardados con hallazgos de evidencia. Corrige el texto y vuelve a validar antes de aprobar.",
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo guardar la edición.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteDocument() {
    if (!selectedDoc) return;
    if (
      !window.confirm(
        "¿Eliminar definitivamente este documento ATS? El perfil maestro no se modificará. Las candidaturas vinculadas perderán esta referencia.",
      )
    ) {
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await localFetch(`/api/v1/documents/${selectedDoc.id}`, {
        method: "DELETE",
        headers: {
          "X-JOBN-Session": token,
          "X-JOBN-Confirm": "delete-document",
        },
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
      await loadProfileDocuments(selectedProfileId, token);
      setNotice("Documento eliminado. El perfil maestro permanece intacto.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo eliminar el documento.");
    } finally {
      setBusy(false);
    }
  }

  async function handleExport(format: "txt" | "docx" | "pdf") {
    if (!selectedDoc || selectedDoc.state !== "approved" || !selectedDoc.is_document_approved) {
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await localFetch(`/api/v1/documents/${selectedDoc.id}/export/${format}`, {
        method: "GET",
        headers: { "X-JOBN-Session": token },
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
      const filename = extractFilenameFromHeader(
        response.headers.get("content-disposition"),
        `document.${format}`,
      );
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);

      await loadProfileDocuments(selectedProfileId, token, selectedDoc.id);
      setNotice(`Exportación ${format.toUpperCase()} descargada localmente (${filename}).`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : `No se pudo descargar el ${format.toUpperCase()}.`);
    } finally {
      setBusy(false);
    }
  }

  const selectedFindings = selectedDoc?.validation_findings ?? editFindings;
  const canApprove = Boolean(
    selectedDoc &&
      (selectedDoc.state === "draft" || selectedDoc.state === "reviewed") &&
      !staleness?.is_stale &&
      selectedFindings.length === 0,
  );
  const canExport = Boolean(
    selectedDoc &&
      selectedDoc.state === "approved" &&
      selectedDoc.is_document_approved &&
      !staleness?.is_stale,
  );
  const canSupersedeSelected = Boolean(
    selectedDoc &&
      selectedDoc.profile_id === selectedProfileId &&
      selectedDoc.job_id === selectedJobId &&
      selectedDoc.document_type === documentType &&
      selectedDoc.state !== "superseded",
  );
  const selectedSkillGaps = selectedDoc ? extractSkillGaps(selectedDoc.content_json) : [];
  const activeOutcome =
    selectedDoc && lastOutcome?.document_id === selectedDoc.id ? lastOutcome : null;
  const prepareApplicationHref = (() => {
    if (
      !selectedDoc ||
      selectedDoc.state !== "approved" ||
      !selectedDoc.is_document_approved ||
      staleness?.is_stale ||
      selectedDoc.profile_id !== selectedProfileId ||
      selectedDoc.job_id !== selectedJobId
    ) {
      return null;
    }
    const query = new URLSearchParams({
      profile_id: selectedDoc.profile_id,
      job_id: selectedDoc.job_id,
    });
    const boundMatchId =
      selectedDoc.match_id ??
      (contextMatchId &&
      contextProfileId === selectedDoc.profile_id &&
      contextJobId === selectedDoc.job_id
        ? contextMatchId
        : null);
    if (boundMatchId) {
      query.set("match_id", boundMatchId);
    }
    if (selectedDoc.document_type === "resume") {
      query.set("resume_document_id", selectedDoc.id);
      return `/applications?${query.toString()}`;
    }
    // Cover letter must never be passed as resume_document_id; only attach a compatible approved
    // resume when unequivocally identified for the same profile and job.
    const compatibleApprovedResumes = documents.filter(
      (doc) =>
        doc.document_type === "resume" &&
        doc.profile_id === selectedDoc.profile_id &&
        doc.job_id === selectedDoc.job_id &&
        doc.state === "approved" &&
        doc.is_document_approved,
    );
    if (compatibleApprovedResumes.length !== 1) {
      return null;
    }
    query.set("resume_document_id", compatibleApprovedResumes[0].id);
    query.set("cover_letter_document_id", selectedDoc.id);
    return `/applications?${query.toString()}`;
  })();

  return (
    <div className="jobs-shell">
        <header className="jobs-intro">
          <p className="eyebrow">Documentos ATS con evidencia</p>
          <h1 id="documents-heading" tabIndex={-1}>
            CV y carta sin invenciones.
          </h1>
          <p className="lede">
            Genera borradores locales trazables desde tu perfil confirmado y revísalos antes de
            aprobar su redacción. Puedes editar el texto en esta pantalla; cada cambio vuelve a
            validar la evidencia. La aprobación habilita únicamente la descarga local en TXT, DOCX
            o PDF compatible con ATS y nunca envía candidaturas.
          </p>
        </header>

        <div className="announcer" role="status" aria-live="polite">
          {notice}
        </div>
        {error && (
          <div className="error-banner" role="alert">
            <strong>Operación detenida.</strong> {error}
          </div>
        )}
        {busy && <progress className="busy-progress" aria-label="Procesando documento local" />}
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
                  reason instanceof Error ? reason.message : "No se pudo desbloquear.",
                );
                setBusy(false);
              }
            }}
          />
        ) : (
        <>
        <section className="jobs-tools" aria-labelledby="generate-doc-heading">
          <form onSubmit={handleSubmit}>
            <h2 id="generate-doc-heading">Generar borrador</h2>
            <p className="hint">
              {locale === "en"
                ? "Pending or rejected facts are never used. If local AI is inactive, JOBN uses safe mode based strictly on your confirmed profile."
                : "Los hechos pendientes o rechazados nunca se usan. Si la IA local no está activa, JOBN usa el modo seguro basado únicamente en tu perfil confirmado."}
            </p>

            <div className="field">
              <label htmlFor="doc-profile-select">Perfil profesional</label>
              <select
                id="doc-profile-select"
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
              <label htmlFor="doc-job-select">Empleo objetivo</label>
              <select
                id="doc-job-select"
                value={selectedJobId}
                onChange={(event) => setSelectedJobId(event.target.value)}
                disabled={busy || jobs.length === 0}
              >
                {jobs.length === 0 ? (
                  <option value="">No hay empleos guardados</option>
                ) : (
                  jobs.map((job) => (
                    <option key={job.id} value={job.id}>
                      {formatDisplayRole(job.title)} — {job.company}
                    </option>
                  ))
                )}
              </select>
              {contextMatchId &&
                contextProfileId === selectedProfileId &&
                contextJobId === selectedJobId && (
                <span className="hint">
                  {locale === "en"
                    ? "Automatically linked to the match selected in Matches."
                    : "Asociado automáticamente a la coincidencia seleccionada en Coincidencias."}
                </span>
              )}
            </div>

            <div className="field">
              <label htmlFor="doc-type-select">Tipo de documento</label>
              <select
                id="doc-type-select"
                value={documentType}
                onChange={(event) => setDocumentType(event.target.value as DocumentType)}
                disabled={busy}
              >
                <option value="resume">CV ATS</option>
                <option value="cover_letter">Carta de presentación</option>
              </select>
            </div>

            <fieldset>
              <legend>Asistencia local opcional</legend>
              <div className="checks">
                <label htmlFor="doc-use-ai">
                  <input
                    id="doc-use-ai"
                    type="checkbox"
                    checked={useAi}
                    onChange={(event) => setUseAi(event.target.checked)}
                    disabled={busy}
                  />
                  {locale === "en"
                    ? "Use local AI to refine wording (optional)"
                    : "Usar IA local para mejorar la redacción (opcional)"}
                </label>
              </div>
              <p className="hint">
                {locale === "en"
                  ? "If local AI is unavailable or a draft does not pass strict evidence verification, JOBN automatically uses safe mode based strictly on confirmed evidence."
                  : "Si la IA local no está disponible, o si la propuesta no supera la validación estricta de evidencia, JOBN volverá automáticamente al modo seguro basado únicamente en evidencia confirmada."}
              </p>
            </fieldset>

            <div className="button-row">
              <button
                className="primary"
                type="submit"
                disabled={busy || !selectedProfileId || !selectedJobId}
              >
                Generar {docTypeLabel(documentType)}
              </button>
              {canSupersedeSelected && selectedDoc && (
                <button
                  type="button"
                  onClick={() => void generateDraft(selectedDoc.id)}
                  disabled={busy}
                >
                  Generar nueva versión (sustituir actual)
                </button>
              )}
            </div>
          </form>

          <section className="panel" aria-labelledby="doc-status-heading">
            <h2 id="doc-status-heading">Modo y trazabilidad</h2>
            <p className="privacy-note">
              <strong>Privacidad local:</strong>{" "}
              {locale === "en"
                ? "All your documents remain encrypted on this device and are only exported after your approval."
                : "Todos tus documentos permanecen cifrados en este equipo y solo se descargan tras tu aprobación explícita."}
            </p>
            {activeOutcome && (
              <p className="external-warning" role="status">
                <strong>{formatGenerationBanner(activeOutcome)}</strong>
              </p>
            )}
            {activeOutcome?.warnings && activeOutcome.warnings.length > 0 && (
              <div className="external-warning" role="status">
                <strong>Aviso de evidencia:</strong>
                <ul>
                  {activeOutcome.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              </div>
            )}
            {selectedDoc ? (
              <dl className="status-list">
                <div>
                  <dt>Estado actual</dt>
                  <dd>
                    <span className={stateBadgeClass(selectedDoc.state)}>
                      {documentStateLabel(selectedDoc.state)}
                    </span>
                  </dd>
                </div>
                <div>
                  <dt>Modo de generación</dt>
                  <dd>
                    {activeOutcome
                      ? generationModeLabel(selectedDoc.generation_mode)
                      : generationModeLabel(selectedDoc.generation_mode)}
                  </dd>
                </div>
                <div>
                  <dt>Aprobación del documento</dt>
                  <dd data-state={selectedDoc.is_document_approved ? "ok" : "warn"}>
                    {selectedDoc.is_document_approved
                      ? `Aprobado (${selectedDoc.approved_at ?? "vigente"})`
                      : "Pendiente de aprobación humana"}
                  </dd>
                </div>
                <div>
                  <dt>Evidencia y cambios</dt>
                  <dd>
                    {selectedDoc.claims.length} afirmaciones · {selectedDiffs.length} cambios ·{" "}
                    {selectedDoc.exports.length} exportaciones
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="empty">
                Genera o selecciona un borrador para revisar su contenido, cambios, vigencia y
                descarga.
              </p>
            )}
            {staleness && (
              <p className={staleness.is_stale ? "external-warning" : "privacy-note"}>
                <strong>Comprobación de vigencia:</strong>{" "}
                {staleness.is_stale
                  ? `Obsoleto (perfil cambiado: ${staleness.profile_stale ? "sí" : "no"}, empleo cambiado: ${staleness.job_stale ? "sí" : "no"}).`
                  : "Vigente respecto al perfil y al empleo actuales."}
              </p>
            )}
          </section>
        </section>

        {selectedDoc && (
          <section className="panel" aria-labelledby="doc-preview-heading">
            <h2 id="doc-preview-heading">
              Previsualización: {selectedDoc.title} ({docTypeLabel(selectedDoc.document_type)})
            </h2>
            <p>
              Revisa el documento línea por línea. Puedes editar la redacción; guardar anula la
              aprobación previa. Aprobar confirma únicamente el documento para habilitar la descarga
              en TXT, DOCX o PDF; nunca autoriza envíos externos.
            </p>

            {selectedSkillGaps.length > 0 && (
              <p className="external-warning">
                <strong>Brechas de skills detectadas (no añadidas al documento):</strong>{" "}
                {selectedSkillGaps.join(", ")}
              </p>
            )}

            <div className="button-row">
              <button type="button" onClick={() => void handleCheckStaleness()} disabled={busy}>
                Comprobar vigencia
              </button>
              <button
                className="primary"
                type="button"
                onClick={() => void handleApprove()}
                disabled={busy || !canApprove}
              >
                Aprobar redacción del documento
              </button>
              <button
                type="button"
                onClick={() => void handleCopyDocument()}
                disabled={busy}
              >
                Copiar texto
              </button>
              <button
                type="button"
                onClick={() => void handleExport("txt")}
                disabled={busy || !canExport}
              >
                Descargar TXT
              </button>
              <button
                type="button"
                onClick={() => void handleExport("docx")}
                disabled={busy || !canExport}
              >
                Descargar DOCX (ATS)
              </button>
              <button
                type="button"
                onClick={() => void handleExport("pdf")}
                disabled={busy || !canExport}
              >
                Descargar PDF (ATS)
              </button>
              <button
                type="button"
                onClick={() => setEditing((value) => !value)}
                disabled={busy || selectedDoc.state === "stale" || selectedDoc.state === "superseded"}
              >
                {editing ? "Cerrar editor" : "Editar documento"}
              </button>
              <button
                type="button"
                onClick={() => void handleDeleteDocument()}
                disabled={busy}
              >
                Eliminar documento
              </button>
              {prepareApplicationHref && (
                <Link className="button-link" href={prepareApplicationHref}>
                  Preparar candidatura
                </Link>
              )}
            </div>
            {!canExport && (
              <p className="hint">
                La descarga en TXT, DOCX y PDF está bloqueada hasta que el documento esté vigente y
                aprobado explícitamente.
              </p>
            )}

            {selectedFindings.length > 0 && (
              <div className="external-warning" role="status">
                <strong>
                  {locale === "en"
                    ? "Evidence verification warnings:"
                    : "Avisos de verificación de evidencia:"}
                </strong>
                <ul>
                  {selectedFindings.map((finding) => (
                    <li key={finding}>{finding}</li>
                  ))}
                </ul>
              </div>
            )}

            {editing && (
              <section className="panel" aria-labelledby="doc-editor-heading">
                <h3 id="doc-editor-heading">Editor local del documento</h3>
                <p className="hint">
                  Los cambios se revalidan contra tu evidencia confirmada. El perfil maestro no se
                  modifica. Tras guardar deberás aprobar de nuevo antes de exportar.
                </p>
                <div className="field">
                  <label htmlFor="doc-edit-title">Título</label>
                  <input
                    id="doc-edit-title"
                    value={editTitle}
                    onChange={(event) => setEditTitle(event.target.value)}
                    disabled={busy}
                  />
                </div>
                {selectedDoc.document_type === "resume" && (
                  <div className="field">
                    <label htmlFor="doc-edit-summary">Resumen profesional</label>
                    <textarea
                      id="doc-edit-summary"
                      value={editSummary}
                      onChange={(event) => setEditSummary(event.target.value)}
                      disabled={busy}
                      rows={4}
                    />
                  </div>
                )}
                <div className="field">
                  <label htmlFor="doc-edit-plain-text">Texto completo</label>
                  <textarea
                    id="doc-edit-plain-text"
                    value={editPlainText}
                    onChange={(event) => setEditPlainText(event.target.value)}
                    disabled={busy}
                    rows={16}
                  />
                </div>
                <div className="button-row">
                  <button
                    className="primary"
                    type="button"
                    onClick={() => void handleSaveEdit()}
                    disabled={busy || !editPlainText.trim() || !editTitle.trim()}
                  >
                    Guardar y revalidar
                  </button>
                </div>
              </section>
            )}

            <div className="item-list">
              <article className="item resume-item">
                <div>
                  <h3>Texto del documento</h3>
                  <pre>{selectedDoc.plain_text}</pre>
                </div>
              </article>
            </div>

            <section aria-labelledby="doc-diffs-heading">
              <h3 id="doc-diffs-heading">Cambios registrados ({selectedDiffs.length})</h3>
              {selectedDiffs.length === 0 ? (
                <p className="empty">Este borrador no tiene cambios registrados.</p>
              ) : (
                <div className="item-list">
                  {selectedDiffs.map((diff) => (
                    <article key={diff.id} className="fact">
                      <header>
                        <strong>{diff.section}</strong>
                        <span className="badge">{diffOperationLabel(diff.operation)}</span>
                      </header>
                      <p className="meta">{diff.reason}</p>
                      {diff.before_text && (
                        <blockquote>
                          <strong>Antes:</strong> {diff.before_text}
                        </blockquote>
                      )}
                      {diff.after_text && (
                        <p className="fact-value">
                          <strong>Después:</strong> {diff.after_text}
                        </p>
                      )}
                    </article>
                  ))}
                </div>
              )}
            </section>
          </section>
        )}

        <section className="panel" aria-labelledby="doc-history-heading">
          <h2 id="doc-history-heading">Documentos anteriores ({documents.length})</h2>
          {documents.length === 0 ? (
            <p className="empty">
              Todavía no hay documentos generados para el perfil seleccionado.
            </p>
          ) : (
            <div className="item-list">
              {documents.map((doc) => {
                const isSelected = selectedDoc?.id === doc.id;
                return (
                  <article key={doc.id} className="item">
                    <div>
                      <h3>{doc.title}</h3>
                      <p>
                        {docTypeLabel(doc.document_type)} · {generationModeLabel(doc.generation_mode)} ·
                        exportaciones: {doc.exports.length} · creado: {doc.created_at}
                      </p>
                    </div>
                    <div className="button-row">
                      <span className={stateBadgeClass(doc.state)}>{documentStateLabel(doc.state)}</span>
                      <button
                        type="button"
                        onClick={() => void handleSelectDocument(doc.id)}
                        disabled={busy}
                        aria-pressed={isSelected}
                      >
                        {isSelected ? "Seleccionado" : "Ver documento"}
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
        </>
        )}
    </div>
  );
}
