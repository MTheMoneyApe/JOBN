"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useI18n, type TranslateFn } from "../_components/app-preferences-provider";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { formatLocalDateTime } from "../_lib/date-format";
import { formatDisplayName, formatDisplayRole } from "../_lib/display-format";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type Profile = { id: string; name: string };
type Job = { id: string; title: string; company: string; status?: string };
type StoredResume = {
  id: string;
  file_name: string;
  extracted_text?: string | null;
  created_at?: string;
};
type LocalAiLightStatus = {
  ollama?: { reachable?: boolean };
  required_models?: Array<{ present?: boolean; role?: string }>;
};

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

type EvidenceErrorNotice = {
  kind: "inflation" | "evidence";
  detail: string;
};

function messageFrom(value: unknown, fallback: string): string {
  if (typeof value === "object" && value) {
    const payload = value as {
      detail?: unknown;
      error?: { message?: unknown; code?: unknown };
    };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
    if (typeof payload.detail === "object" && payload.detail) {
      const nested = payload.detail as { error?: { message?: unknown } };
      if (typeof nested.error?.message === "string") return nested.error.message;
    }
  }
  return fallback;
}

function classifyEvidenceError(message: string): EvidenceErrorNotice | null {
  const normalized = message.toUpperCase();
  if (normalized.includes("EXPERIENCE_INFLATION")) {
    return { kind: "inflation", detail: message };
  }
  if (
    normalized.includes("HTTP 422") ||
    normalized.includes("EVIDENCE") ||
    normalized.includes("EVIDENCIA") ||
    normalized.includes("UNVERIFIED")
  ) {
    return { kind: "evidence", detail: message };
  }
  return null;
}

function docTypeLabel(docType: DocumentType, t: TranslateFn): string {
  return docType === "resume" ? t("docs.typeResume") : t("docs.typeCoverLetter");
}

function stateBadgeClass(state: DocumentState): string {
  if (state === "approved") return "badge confirmed";
  if (state === "stale" || state === "superseded") return "badge rejected";
  return "badge";
}

function documentStateLabel(state: DocumentState, t: TranslateFn): string {
  switch (state) {
    case "draft":
      return t("docs.stateDraft");
    case "reviewed":
      return t("docs.stateReviewed");
    case "approved":
      return t("docs.stateApproved");
    case "stale":
      return t("docs.stateStale");
    case "superseded":
      return t("docs.stateSuperseded");
  }
}

function generationModeLabel(mode: GenerationMode, t: TranslateFn): string {
  switch (mode) {
    case "assisted":
      return t("docs.modeBadgeAssisted");
    case "deterministic":
      return t("docs.modeBadgeDeterministic");
    case "manual":
      return t("docs.modeBadgeManual");
  }
}

function diffOperationLabel(operation: string, t: TranslateFn): string {
  switch (operation) {
    case "ADD_FROM_VERIFIED_SOURCE":
      return t("docs.diffOpAdd");
    case "KEEP":
      return t("docs.diffOpKeep");
    case "REORDER":
      return t("docs.diffOpReorder");
    case "REPHRASE":
      return t("docs.diffOpRephrase");
    case "SHORTEN":
      return t("docs.diffOpShorten");
    case "OMIT":
      return t("docs.diffOpOmit");
    default:
      return operation.replaceAll("_", " ");
  }
}

function fallbackReasonText(reasonCode: string | null | undefined, t: TranslateFn): string | null {
  if (!reasonCode) return null;
  const normalized = reasonCode.trim().toLowerCase();
  if (!normalized) return null;
  if (normalized === "timeout") return t("docs.fallbackReasonTimeout");
  if (normalized === "model_unavailable" || normalized === "ollama_unavailable") {
    return t("docs.fallbackReasonUnavailable");
  }
  if (
    normalized === "validation_failed" ||
    normalized === "missing_evidence" ||
    normalized === "invalid_evidence_id" ||
    normalized === "silent_omission"
  ) {
    return t("docs.fallbackReasonValidation");
  }
  return t("docs.fallbackReasonGeneric");
}

function formatGenerationBanner(outcome: GenerationOutcomeBanner, t: TranslateFn): string {
  if (outcome.assisted_status === "assisted_success") {
    return t("docs.outcomeAssisted");
  }
  if (outcome.assisted_status === "deterministic_fallback") {
    const reason = fallbackReasonText(outcome.fallback_reason, t);
    return reason
      ? t("docs.outcomeFallbackWithReason", { reason })
      : t("docs.outcomeFallback");
  }
  return t("docs.outcomeDeterministic");
}

function formatDiffSection(section: string, t: TranslateFn): string {
  const raw = section.trim();
  const lower = raw.toLowerCase();
  if (lower === "headline") return t("docs.diffSectionHeadline");
  if (lower === "summary") return t("docs.diffSectionSummary");
  if (lower === "skills") return t("docs.diffSectionSkills");
  if (lower === "cover_letter") return t("docs.diffSectionCoverLetter");
  const indexed = /^(work_experience|education|certification|certifications|project|projects):(\d+)$/i.exec(
    raw,
  );
  if (indexed) {
    const kind = indexed[1].toLowerCase();
    const index = Number.parseInt(indexed[2], 10) + 1;
    if (kind === "work_experience") return t("docs.diffSectionWorkExperience", { index });
    if (kind === "education") return t("docs.diffSectionEducation", { index });
    if (kind === "certification" || kind === "certifications") {
      return t("docs.diffSectionCertification", { index });
    }
    return t("docs.diffSectionProject", { index });
  }
  return raw.replaceAll("_", " ");
}

function formatDiffReason(reason: string, t: TranslateFn): string {
  const normalized = reason.trim().toLowerCase();
  if (normalized === "preserved candidate headline") return t("docs.diffReasonHeadline");
  if (normalized === "tailored summary highlighting verified experience") {
    return t("docs.diffReasonSummary");
  }
  if (normalized === "prioritized verified matched skills relevant to job requirements") {
    return t("docs.diffReasonSkills");
  }
  if (normalized === "preserved verified employment history and dates") {
    return t("docs.diffReasonExperience");
  }
  if (normalized === "preserved verified education credentials") {
    return t("docs.diffReasonEducation");
  }
  if (normalized === "preserved verified certification") {
    return t("docs.diffReasonCertification");
  }
  if (normalized === "preserved verified project") {
    return t("docs.diffReasonProject");
  }
  if (normalized === "generated tailored cover letter grounded in verified candidate profile") {
    return t("docs.diffReasonCoverLetter");
  }
  return reason;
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

function buildOriginalReference(
  resumes: StoredResume[],
  diffs: DocumentDiff[],
  docType: DocumentType,
  t: TranslateFn,
): { subtitle: string; text: string | null } {
  const latestWithText = resumes.find(
    (item) => typeof item.extracted_text === "string" && item.extracted_text.trim().length > 0,
  );
  if (docType === "resume" && latestWithText?.extracted_text) {
    return {
      subtitle: t("docs.compareOriginalFile", { file: latestWithText.file_name }),
      text: latestWithText.extracted_text.trim(),
    };
  }
  const beforeBlocks = diffs
    .filter((diff) => typeof diff.before_text === "string" && diff.before_text.trim().length > 0)
    .map((diff) => `${diff.section.toUpperCase()}\n${diff.before_text?.trim()}`);
  if (beforeBlocks.length > 0) {
    return {
      subtitle: t("docs.compareOriginalFromDiffs"),
      text: beforeBlocks.join("\n\n"),
    };
  }
  if (latestWithText?.extracted_text) {
    return {
      subtitle: t("docs.compareOriginalFile", { file: latestWithText.file_name }),
      text: latestWithText.extracted_text.trim(),
    };
  }
  return {
    subtitle: t("docs.compareOriginalFromDiffs"),
    text: null,
  };
}

export default function DocumentsPage() {
  const { locale, t } = useI18n();
  const [token, setToken] = useState("");
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [resumes, setResumes] = useState<StoredResume[]>([]);
  const [localAiReady, setLocalAiReady] = useState(false);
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
  const [generating, setGenerating] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [evidenceNotice, setEvidenceNotice] = useState<EvidenceErrorNotice | null>(null);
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
      throw new Error(`${messageFrom(payload, t("docs.operationFailed"))} (HTTP ${response.status})`);
    }
    return response.json() as Promise<T>;
  }

  async function inspectDocument(documentId: string, session = token): Promise<DocumentRecord> {
    const [detail, diffPayload] = await Promise.all([
      request<DocumentRecord>(`/api/v1/documents/${documentId}`, {}, session),
      request<DiffListResponse>(`/api/v1/documents/${documentId}/diff`, {}, session),
    ]);
    setSelectedDoc(detail);
    if (detail.job_id) {
      setSelectedJobId(detail.job_id);
    }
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
    const [loaded, loadedResumes] = await Promise.all([
      request<DocumentRecord[]>(`/api/v1/profiles/${profileId}/documents`, {}, session),
      request<StoredResume[]>(`/api/v1/profiles/${profileId}/resumes`, {}, session).catch(
        () => [] as StoredResume[],
      ),
    ]);
    setDocuments(loaded);
    setResumes(loadedResumes);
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

        const [loadedProfiles, loadedJobs, aiStatus] = await Promise.all([
          request<Profile[]>("/api/v1/profiles", {}, sessionToken),
          request<Job[]>("/api/v1/jobs", {}, sessionToken),
          request<LocalAiLightStatus>("/api/v1/local-ai/status", {}, sessionToken).catch(
            () => null,
          ),
        ]);
        setProfiles(loadedProfiles);
        setJobs(loadedJobs);
        const generationModelReady = Boolean(
          aiStatus?.ollama?.reachable &&
            aiStatus.required_models?.some((item) => item.role === "generation" && item.present),
        );
        setLocalAiReady(generationModelReady);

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
        setError(reason instanceof Error ? reason.message : t("docs.serviceUnavailable"));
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
    setEvidenceNotice(null);
    setNotice("");
    if (!profileId) {
      setDocuments([]);
      setResumes([]);
      setSelectedDoc(null);
      setSelectedDiffs([]);
      setStaleness(null);
      return;
    }
    setBusy(true);
    try {
      await loadProfileDocuments(profileId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("docs.loadError"));
    } finally {
      setBusy(false);
    }
  }

  async function generateDraft(supersedesDocumentId?: string) {
    if (!selectedProfileId || !selectedJobId) return;
    setBusy(true);
    setGenerating(true);
    setError("");
    setEvidenceNotice(null);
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
        t("docs.noticeGenerated", {
          type: docTypeLabel(created.document.document_type, t),
          outcome: formatGenerationBanner(outcome, t),
        }),
      );
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : t("docs.generateError");
      const classified = classifyEvidenceError(message);
      if (classified) {
        setEvidenceNotice(classified);
      } else {
        setError(message);
      }
    } finally {
      setGenerating(false);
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
    setEvidenceNotice(null);
    setNotice("");
    try {
      await inspectDocument(documentId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("docs.selectError"));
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
      setNotice(result.is_stale ? t("docs.noticeStale") : t("docs.noticeCurrent"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("docs.stalenessError"));
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove() {
    if (!selectedDoc) return;
    setBusy(true);
    setError("");
    setEvidenceNotice(null);
    setNotice("");
    try {
      const approved = await request<DocumentRecord>(
        `/api/v1/documents/${selectedDoc.id}/approve`,
        { method: "POST" },
      );
      await loadProfileDocuments(selectedProfileId, token, approved.id);
      setNotice(t("docs.noticeApproved"));
    } catch (reason) {
      await loadProfileDocuments(selectedProfileId, token, selectedDoc.id).catch(() => undefined);
      const message = reason instanceof Error ? reason.message : t("docs.approveError");
      const classified = classifyEvidenceError(message);
      if (classified) {
        setEvidenceNotice(classified);
      } else {
        setError(message);
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleCopyDocument() {
    if (!selectedDoc) return;
    try {
      await navigator.clipboard.writeText(selectedDoc.plain_text);
      setNotice(t("docs.noticeCopied"));
    } catch {
      setError(t("docs.copyFallbackError"));
    }
  }

  async function handleSaveEdit() {
    if (!selectedDoc) return;
    setBusy(true);
    setError("");
    setEvidenceNotice(null);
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
      setNotice(saved.is_valid ? t("docs.noticeEditValid") : t("docs.noticeEditFindings"));
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : t("docs.editError");
      const classified = classifyEvidenceError(message);
      if (classified) {
        setEvidenceNotice(classified);
      } else {
        setError(message);
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteDocument() {
    if (!selectedDoc) return;
    if (!window.confirm(t("docs.confirmDelete"))) {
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
        throw new Error(`${messageFrom(payload, t("docs.deleteError"))} (HTTP ${response.status})`);
      }
      await loadProfileDocuments(selectedProfileId, token);
      setNotice(t("docs.noticeDeleted"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("docs.deleteError"));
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
        throw new Error(
          `${messageFrom(payload, t("docs.exportError", { format: format.toUpperCase() }))} (HTTP ${response.status})`,
        );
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
      setNotice(
        t("docs.noticeExported", { format: format.toUpperCase(), file: filename }),
      );
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : t("docs.exportError", { format: format.toUpperCase() }),
      );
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
  const originalReference = selectedDoc
    ? buildOriginalReference(resumes, selectedDiffs, selectedDoc.document_type, t)
    : null;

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
        <p className="eyebrow">{t("docs.kicker")}</p>
        <h1 id="documents-heading" tabIndex={-1}>
          {t("docs.title")}
        </h1>
        <p className="lede">{t("docs.subtitle")}</p>
      </header>

      <div className="announcer" role="status" aria-live="polite">
        {notice}
      </div>

      {evidenceNotice && (
        <section className="evidence-notice-card" role="alert" aria-labelledby="evidence-notice-title">
          <h3 id="evidence-notice-title">{t("docs.evidenceNoticeTitle")}</h3>
          <p>
            {evidenceNotice.kind === "inflation"
              ? t("docs.evidenceNoticeInflation")
              : t("docs.evidenceNoticeGeneric")}
          </p>
          <div className="button-row">
            <Link className="button-link primary" href="/profile">
              {t("docs.evidenceNoticeAction")}
            </Link>
          </div>
        </section>
      )}

      {error && (
        <div className="error-banner" role="alert">
          <strong>{t("docs.errorStopped")}</strong> {error}
        </div>
      )}

      {busy && <progress className="busy-progress" aria-label={t("docs.busyLabel")} />}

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
                reason instanceof Error ? reason.message : t("docs.unlockError"),
              );
              setBusy(false);
            }
          }}
        />
      ) : (
        <>
          <section className="jobs-tools" aria-labelledby="generate-doc-heading">
            <form onSubmit={handleSubmit}>
              <h2 id="generate-doc-heading">{t("docs.generateHeading")}</h2>
              <p className="hint">{t("docs.generateHint")}</p>

              <div className="field">
                <label htmlFor="doc-profile-select">{t("docs.profileLabel")}</label>
                <select
                  id="doc-profile-select"
                  value={selectedProfileId}
                  onChange={(event) => void handleProfileChange(event.target.value)}
                  disabled={busy || profiles.length === 0}
                >
                  {profiles.length === 0 ? (
                    <option value="">{t("docs.noProfiles")}</option>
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
                <label htmlFor="doc-job-select">{t("docs.jobLabel")}</label>
                <select
                  id="doc-job-select"
                  value={selectedJobId}
                  onChange={(event) => setSelectedJobId(event.target.value)}
                  disabled={busy || jobs.length === 0}
                >
                  {jobs.length === 0 ? (
                    <option value="">{t("docs.noJobs")}</option>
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
                    <span className="hint">{t("docs.linkedMatchHint")}</span>
                  )}
              </div>

              <div className="field">
                <label htmlFor="doc-type-select">{t("docs.typeLabel")}</label>
                <select
                  id="doc-type-select"
                  value={documentType}
                  onChange={(event) => setDocumentType(event.target.value as DocumentType)}
                  disabled={busy}
                >
                  <option value="resume">{t("docs.typeResume")}</option>
                  <option value="cover_letter">{t("docs.typeCoverLetter")}</option>
                </select>
              </div>

              <fieldset>
                <legend>{t("docs.modeLegend")}</legend>
                <div className="mode-toggle" role="radiogroup" aria-label={t("docs.modeLegend")}>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={!useAi}
                    className="mode-toggle-option"
                    onClick={() => setUseAi(false)}
                    disabled={busy}
                  >
                    <span className="mode-toggle-head">
                      <strong>{t("docs.modeDeterministic")}</strong>
                      <span className="badge confirmed">{t("docs.modeAiSafePill")}</span>
                    </span>
                    <span className="mode-toggle-desc">{t("docs.modeDeterministicDesc")}</span>
                  </button>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={useAi}
                    className="mode-toggle-option"
                    onClick={() => setUseAi(true)}
                    disabled={busy}
                  >
                    <span className="mode-toggle-head">
                      <strong>{t("docs.modeAssisted")}</strong>
                      <span className={localAiReady ? "badge confirmed" : "badge"}>
                        {localAiReady ? t("docs.modeAiReadyPill") : t("docs.modeAiSafePill")}
                      </span>
                    </span>
                    <span className="mode-toggle-desc">{t("docs.modeAssistedDesc")}</span>
                  </button>
                </div>
              </fieldset>

              <div className="button-row">
                <button
                  className="primary"
                  type="submit"
                  disabled={busy || !selectedProfileId || !selectedJobId}
                  aria-busy={generating}
                >
                  {generating
                    ? t("docs.generatingCta")
                    : t("docs.generateCta", { type: docTypeLabel(documentType, t) })}
                </button>
                {canSupersedeSelected && selectedDoc && (
                  <button
                    type="button"
                    onClick={() => void generateDraft(selectedDoc.id)}
                    disabled={busy}
                  >
                    {t("docs.supersedeCta")}
                  </button>
                )}
              </div>
              {generating && (
                <div className="status-banner" role="status" aria-live="polite">
                  <p className="hint">
                    {useAi ? t("docs.generatingHintAi") : t("docs.generatingHint")}
                  </p>
                  <progress aria-label={t("docs.generatingCta")} />
                </div>
              )}
            </form>

            <section className="panel" aria-labelledby="doc-status-heading">
              <h2 id="doc-status-heading">{t("docs.statusHeading")}</h2>
              <p className="privacy-note">
                <strong>{t("docs.privacyLabel")}</strong> {t("docs.privacyBody")}
              </p>
              {activeOutcome && (
                <p className="external-warning" role="status">
                  <strong>{formatGenerationBanner(activeOutcome, t)}</strong>
                </p>
              )}
              {activeOutcome?.warnings && activeOutcome.warnings.length > 0 && (
                <div className="evidence-notice-card" role="status">
                  <h3>{t("docs.warningsHeading")}</h3>
                  <ul>
                    {activeOutcome.warnings.map((warning) => (
                      <li key={warning}>{warning}</li>
                    ))}
                  </ul>
                  <div className="button-row">
                    <Link className="button-link" href="/profile">
                      {t("docs.evidenceNoticeAction")}
                    </Link>
                  </div>
                </div>
              )}
              {selectedDoc ? (
                <dl className="status-list">
                  <div>
                    <dt>{t("docs.stateLabel")}</dt>
                    <dd>
                      <span className={stateBadgeClass(selectedDoc.state)}>
                        {documentStateLabel(selectedDoc.state, t)}
                      </span>
                    </dd>
                  </div>
                  <div>
                    <dt>{t("docs.generationModeLabel")}</dt>
                    <dd>{generationModeLabel(selectedDoc.generation_mode, t)}</dd>
                  </div>
                  <div>
                    <dt>{t("docs.approvalLabel")}</dt>
                    <dd data-state={selectedDoc.is_document_approved ? "ok" : "warn"}>
                      {selectedDoc.is_document_approved
                        ? t("docs.approvalApproved", {
                            date: selectedDoc.approved_at
                              ? formatLocalDateTime(selectedDoc.approved_at, locale)
                              : t("docs.approvalActive"),
                          })
                        : t("docs.approvalPending")}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("docs.traceabilityLabel")}</dt>
                    <dd>
                      {t("docs.traceabilitySummary", {
                        claims: selectedDoc.claims.length,
                        diffs: selectedDiffs.length,
                        exports: selectedDoc.exports.length,
                      })}
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="empty">{t("docs.emptySelection")}</p>
              )}
              {staleness && (
                <p className={staleness.is_stale ? "external-warning" : "privacy-note"}>
                  <strong>{t("docs.stalenessLabel")}</strong>{" "}
                  {staleness.is_stale
                    ? t("docs.stalenessStale", {
                        profile: staleness.profile_stale ? t("docs.yes") : t("docs.no"),
                        job: staleness.job_stale ? t("docs.yes") : t("docs.no"),
                      })
                    : t("docs.stalenessCurrent")}
                </p>
              )}
            </section>
          </section>

          {selectedDoc && (
            <section className="panel" aria-labelledby="doc-preview-heading">
              <h2 id="doc-preview-heading">
                {t("docs.previewHeading", { title: selectedDoc.title })} (
                {docTypeLabel(selectedDoc.document_type, t)})
              </h2>
              <p>{t("docs.previewSubtitle")}</p>

              {selectedSkillGaps.length > 0 && (
                <div className="evidence-notice-card" role="status">
                  <h3>{t("docs.skillGapsTitle")}</h3>
                  <p>{selectedSkillGaps.join(", ")}</p>
                  <div className="button-row">
                    <Link className="button-link" href="/profile">
                      {t("docs.evidenceNoticeAction")}
                    </Link>
                  </div>
                </div>
              )}

              <div className="button-row">
                <button type="button" onClick={() => void handleCheckStaleness()} disabled={busy}>
                  {t("docs.actionCheckStaleness")}
                </button>
                <button
                  className="primary"
                  type="button"
                  onClick={() => void handleApprove()}
                  disabled={busy || !canApprove}
                >
                  {t("docs.actionApprove")}
                </button>
                <button type="button" onClick={() => void handleCopyDocument()} disabled={busy}>
                  {t("docs.actionCopy")}
                </button>
                <button
                  type="button"
                  onClick={() => void handleExport("txt")}
                  disabled={busy || !canExport}
                >
                  {t("docs.actionExportTxt")}
                </button>
                <button
                  type="button"
                  onClick={() => void handleExport("docx")}
                  disabled={busy || !canExport}
                >
                  {t("docs.actionExportDocx")}
                </button>
                <button
                  type="button"
                  onClick={() => void handleExport("pdf")}
                  disabled={busy || !canExport}
                >
                  {t("docs.actionExportPdf")}
                </button>
                <button
                  type="button"
                  onClick={() => setEditing((value) => !value)}
                  disabled={
                    busy || selectedDoc.state === "stale" || selectedDoc.state === "superseded"
                  }
                >
                  {editing ? t("docs.actionEditClose") : t("docs.actionEditOpen")}
                </button>
                <button
                  type="button"
                  className="danger-subtle"
                  onClick={() => void handleDeleteDocument()}
                  disabled={busy}
                >
                  {t("docs.actionDelete")}
                </button>
                {prepareApplicationHref && (
                  <Link className="button-link primary" href={prepareApplicationHref}>
                    {t("docs.actionPrepareApp")}
                  </Link>
                )}
              </div>

              {!canExport && <p className="hint">{t("docs.exportLockedHint")}</p>}

              {selectedFindings.length > 0 && (
                <div className="evidence-notice-card" role="status">
                  <h3>{t("docs.findingsHeading")}</h3>
                  <ul>
                    {selectedFindings.map((finding) => (
                      <li key={finding}>{finding}</li>
                    ))}
                  </ul>
                  <div className="button-row">
                    <Link className="button-link" href="/profile">
                      {t("docs.evidenceNoticeAction")}
                    </Link>
                  </div>
                </div>
              )}

              {editing && (
                <section className="panel" aria-labelledby="doc-editor-heading">
                  <h3 id="doc-editor-heading">{t("docs.editorHeading")}</h3>
                  <p className="hint">{t("docs.editorHint")}</p>
                  <div className="field">
                    <label htmlFor="doc-edit-title">{t("docs.editorTitleLabel")}</label>
                    <input
                      id="doc-edit-title"
                      value={editTitle}
                      onChange={(event) => setEditTitle(event.target.value)}
                      disabled={busy}
                    />
                  </div>
                  {selectedDoc.document_type === "resume" && (
                    <div className="field">
                      <label htmlFor="doc-edit-summary">{t("docs.editorSummaryLabel")}</label>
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
                    <label htmlFor="doc-edit-plain-text">{t("docs.editorPlainTextLabel")}</label>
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
                      {t("docs.editorSave")}
                    </button>
                  </div>
                </section>
              )}

              <section aria-labelledby="doc-compare-heading">
                <h3 id="doc-compare-heading">{t("docs.compareHeading")}</h3>
                <div className="doc-compare-grid">
                  <article className="doc-compare-col" data-compare="original">
                    <header className="doc-compare-head">
                      <span className="badge">{t("docs.compareOriginalLabel")}</span>
                      <span className="hint">{originalReference?.subtitle}</span>
                    </header>
                    {originalReference?.text ? (
                      <pre>{originalReference.text}</pre>
                    ) : (
                      <p className="empty">{t("docs.compareOriginalEmpty")}</p>
                    )}
                  </article>
                  <article className="doc-compare-col doc-compare-col-jobn" data-compare="jobn">
                    <header className="doc-compare-head">
                      <span className="badge confirmed">{t("docs.compareJobnLabel")}</span>
                      <span className="hint">
                        {generationModeLabel(selectedDoc.generation_mode, t)} ·{" "}
                        {t("docs.compareClaimsVerified", { count: selectedDoc.claims.length })}
                      </span>
                    </header>
                    <pre>{selectedDoc.plain_text}</pre>
                  </article>
                </div>
              </section>

              <section aria-labelledby="doc-diffs-heading">
                <h3 id="doc-diffs-heading">
                  {t("docs.diffsHeading", { count: selectedDiffs.length })}
                </h3>
                {selectedDiffs.length === 0 ? (
                  <p className="empty">{t("docs.diffsEmpty")}</p>
                ) : (
                  <div className="item-list">
                    {selectedDiffs.map((diff) => (
                      <article key={diff.id} className="fact">
                        <header>
                          <strong>{formatDiffSection(diff.section, t)}</strong>
                          <span className="badge">{diffOperationLabel(diff.operation, t)}</span>
                        </header>
                        <p className="meta">{formatDiffReason(diff.reason, t)}</p>
                        {diff.before_text && (
                          <blockquote>
                            <strong>{t("docs.diffBefore")}</strong> {diff.before_text}
                          </blockquote>
                        )}
                        {diff.after_text && (
                          <p className="fact-value">
                            <strong>{t("docs.diffAfter")}</strong> {diff.after_text}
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
            <h2 id="doc-history-heading">
              {t("docs.historyHeading", { count: documents.length })}
            </h2>
            {documents.length === 0 ? (
              <p className="empty">{t("docs.historyEmpty")}</p>
            ) : (
              <div className="item-list">
                {documents.map((doc) => {
                  const isSelected = selectedDoc?.id === doc.id;
                  return (
                    <article key={doc.id} className="item">
                      <div>
                        <h3>{doc.title}</h3>
                        <p>
                          {t("docs.historyMeta", {
                            type: docTypeLabel(doc.document_type, t),
                            mode: generationModeLabel(doc.generation_mode, t),
                            exports: doc.exports.length,
                          })}{" "}
                          · {formatLocalDateTime(doc.created_at, locale)}
                        </p>
                      </div>
                      <div className="button-row">
                        <span className={stateBadgeClass(doc.state)}>
                          {documentStateLabel(doc.state, t)}
                        </span>
                        <button
                          type="button"
                          onClick={() => void handleSelectDocument(doc.id)}
                          disabled={busy}
                          aria-pressed={isSelected}
                        >
                          {isSelected ? t("docs.historySelected") : t("docs.historyView")}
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
