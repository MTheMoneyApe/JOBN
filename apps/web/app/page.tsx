"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useRef, useState } from "react";

import { useI18n } from "./_components/app-preferences-provider";
import { StorageUnlockPanel } from "./_components/storage-unlock-panel";
import { bootstrapLocalSession, localFetch } from "./_lib/local-api";
import { formatDisplayName, formatDisplayRole } from "./_lib/display-format";
import { classifyFactsError } from "./_lib/facts-vault";

type WorkExperience = {
  employer: string;
  title: string;
  start_date?: string | null;
  end_date?: string | null;
  location?: string | null;
  description?: string | null;
};

type Education = {
  institution: string;
  credential?: string | null;
  field_of_study?: string | null;
  start_date?: string | null;
  end_date?: string | null;
};

type Language = {
  name: string;
  proficiency: "basic" | "conversational" | "professional" | "native";
};

type Profile = {
  id: string;
  name: string;
  email: string;
  phone?: string | null;
  location?: string | null;
  headline?: string | null;
  summary?: string | null;
  work_experience: WorkExperience[];
  education: Education[];
  technical_skills: string[];
  nontechnical_skills: string[];
  languages: Language[];
  professional_links: string[];
  updated_at?: string;
};

type Resume = {
  id: string;
  file_name: string;
  extracted_text: string;
  extractable: boolean;
  is_active: boolean;
};

type Preferences = {
  desired_roles: string[];
  industries: string[];
  countries: string[];
  cities: string[];
  workplace_modes: string[];
  employment_types: string[];
  working_hours?: string | null;
  experience_level?: string | null;
  minimum_salary?: number | null;
  currency?: string | null;
  languages: string[];
  availability?: string | null;
  conventional_jobs: boolean;
  web3_jobs: boolean;
  freelance: boolean;
  excluded_employers: string[];
  excluded_industries: string[];
  mandatory_requirements: string[];
};

type SystemStatus = {
  storage: {
    encrypted: boolean;
    unlocked: boolean;
    mode?: string;
    passphrase_configured?: boolean;
  };
  ollama: { available: boolean; models: string[] };
  hardware: { ram_available_gib: number; ram_total_gib: number };
  ready: boolean;
  blockers: string[];
};

type DashboardJob = {
  id: string;
  title: string;
  company: string;
  status: string;
  last_verified: string;
};

type DashboardMatch = {
  id: string;
  job_id: string;
  title: string;
  company: string;
  score: number;
  evidence_coverage: number;
  eligibility_state: string;
};

type DashboardDocument = {
  id: string;
  job_id: string;
  document_type: "resume" | "cover_letter";
  state: "draft" | "reviewed" | "approved" | "stale" | "superseded";
  updated_at: string;
  is_document_approved: boolean;
};

type DashboardApplication = {
  id: string;
  job_id: string;
  state:
    | "draft"
    | "needs_input"
    | "ready_for_review"
    | "approved"
    | "stale"
    | "opened_external"
    | "submitted"
    | "withdrawn";
  updated_at: string;
};

type DraftEvidence = {
  field: string;
  source_excerpt: string;
  source_locator: string;
};

type ProfileDraftResponse = {
  file_name: string;
  media_type: string;
  sha256: string;
  extraction_mode: "deterministic" | "assisted" | "deterministic_fallback";
  name?: string | null;
  email?: string | null;
  phone?: string | null;
  location?: string | null;
  headline?: string | null;
  summary?: string | null;
  work_experience: WorkExperience[];
  education: Education[];
  technical_skills: string[];
  nontechnical_skills: string[];
  languages: Language[];
  professional_links: string[];
  evidence: DraftEvidence[];
  warnings: string[];
};

type EditableDraft = {
  name: string;
  email: string;
  phone: string;
  location: string;
  headline: string;
  summary: string;
  work_experience: WorkExperience[];
  education: Education[];
  technical_skills: string[];
  nontechnical_skills: string[];
  languages: Language[];
  professional_links: string[];
  evidence: DraftEvidence[];
  warnings: string[];
  file_name?: string;
};

function messageFrom(value: unknown): string {
  if (typeof value === "object" && value) {
    const data = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof data.error?.message === "string") return data.error.message;
    if (typeof data.detail === "string") return data.detail;
  }
  return "La operación no pudo completarse.";
}

function toEditableDraft(draft: ProfileDraftResponse): EditableDraft {
  return {
    name: draft.name ?? "",
    email: draft.email ?? "",
    phone: draft.phone ?? "",
    location: draft.location ?? "",
    headline: draft.headline ?? "",
    summary: draft.summary ?? "",
    work_experience: draft.work_experience,
    education: draft.education,
    technical_skills: draft.technical_skills,
    nontechnical_skills: draft.nontechnical_skills,
    languages: draft.languages,
    professional_links: draft.professional_links,
    evidence: draft.evidence,
    warnings: draft.warnings,
    file_name: draft.file_name,
  };
}

function emptyDraft(): EditableDraft {
  return {
    name: "",
    email: "",
    phone: "",
    location: "",
    headline: "",
    summary: "",
    work_experience: [],
    education: [],
    technical_skills: [],
    nontechnical_skills: [],
    languages: [],
    professional_links: [],
    evidence: [],
    warnings: [],
  };
}

function splitList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function splitLinks(value: string): string[] {
  return value
    .split(/[\n,]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function splitLines(value: string): string[] {
  return value
    .split(/\r?\n/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export default function Home() {
  const router = useRouter();
  const { t } = useI18n();
  const [token, setToken] = useState("");
  const [system, setSystem] = useState<SystemStatus | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [preferences, setPreferences] = useState<Preferences | null>(null);
  const [dashboardJobs, setDashboardJobs] = useState<DashboardJob[]>([]);
  const [dashboardMatches, setDashboardMatches] = useState<DashboardMatch[]>([]);
  const [dashboardDocuments, setDashboardDocuments] = useState<DashboardDocument[]>([]);
  const [dashboardApplications, setDashboardApplications] = useState<DashboardApplication[]>([]);
  const [setupActive, setSetupActive] = useState(true);
  const [step, setStep] = useState(0);
  const [draft, setDraft] = useState<EditableDraft | null>(null);
  const [pendingResume, setPendingResume] = useState<File | null>(null);
  const [extractedFactCount, setExtractedFactCount] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const headingRef = useRef<HTMLHeadingElement>(null);

  const onboardingSteps = [
    t("onboarding.stepResume"),
    t("onboarding.stepReview"),
    t("onboarding.stepPreferences"),
  ];

  async function request<T>(path: string, init: RequestInit = {}, session = token): Promise<T> {
    const headers = new Headers(init.headers);
    if (session) headers.set("X-JOBN-Session", session);
    if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
    const response = await localFetch(path, { ...init, headers });
    if (!response.ok) {
      let payload: unknown = null;
      try {
        payload = await response.json();
      } catch {
        /* HTTP status remains explicit. */
      }
      const raw = messageFrom(payload);
      const localized =
        response.status === 401 && /passphrase/i.test(raw)
          ? t("onboarding.errorWrongPassphrase")
          : raw;
      throw new Error(`${localized} (HTTP ${response.status})`);
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }

  async function loadProfileData(profileId: string, session = token) {
    const [
      loadedResumes,
      loadedPreferences,
      loadedJobs,
      loadedMatches,
      loadedDocuments,
      loadedApplications,
    ] = await Promise.all([
      request<Resume[]>(`/api/v1/profiles/${profileId}/resumes`, {}, session),
      request<Preferences>(`/api/v1/profiles/${profileId}/preferences`, {}, session),
      request<DashboardJob[]>("/api/v1/jobs?status=open", {}, session),
      request<DashboardMatch[]>(
        `/api/v1/profiles/${profileId}/matches?minimum_score=0&minimum_evidence_coverage=0`,
        {},
        session,
      ),
      request<DashboardDocument[]>(`/api/v1/profiles/${profileId}/documents`, {}, session),
      request<DashboardApplication[]>(`/api/v1/profiles/${profileId}/applications`, {}, session),
    ]);
    setResumes(loadedResumes);
    setPreferences(loadedPreferences);
    setDashboardJobs(loadedJobs);
    setDashboardMatches(loadedMatches);
    setDashboardDocuments(loadedDocuments);
    setDashboardApplications(loadedApplications);
  }

  useEffect(() => {
    void (async () => {
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const status = await request<SystemStatus>("/api/status", {}, sessionToken);
        setSystem(status);
        if (!status.storage.unlocked) return;

        const profiles = await request<Profile[]>("/api/v1/profiles", {}, sessionToken);
        if (profiles[0]) {
          setProfile(profiles[0]);
          setSetupActive(false);
          await loadProfileData(profiles[0].id, sessionToken);
        }
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : t("dashboard.backendUnavailable"));
      }
    })();
    // Initial local bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    function redirectIfProfileHash() {
      if (!setupActive && profile && window.location.hash === "#profile") {
        router.replace("/profile");
      }
    }
    redirectIfProfileHash();
    window.addEventListener("hashchange", redirectIfProfileHash);
    return () => {
      window.removeEventListener("hashchange", redirectIfProfileHash);
    };
  }, [setupActive, profile, router]);

  function goTo(nextStep: number) {
    setStep(nextStep);
    setNotice("");
    setError("");
    requestAnimationFrame(() => headingRef.current?.focus());
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("dashboard.unexpectedError"));
    } finally {
      setBusy(false);
    }
  }

  async function analyzeResume(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const file = form.get("document");
    if (!(file instanceof File) || file.size === 0) {
      setError(t("onboarding.errorInvalidCv"));
      return;
    }

    await run(async () => {
      const body = new FormData();
      body.set("document", file);
      const response = await request<ProfileDraftResponse>(
        "/api/v1/profile-drafts/from-resume",
        { method: "POST", body },
      );
      setPendingResume(file);
      setDraft(toEditableDraft(response));
      goTo(1);
      setNotice(t("onboarding.noticeDraftReady"));
    });
  }

  function startManualProfile() {
    setPendingResume(null);
    setDraft(emptyDraft());
    goTo(1);
    setNotice(t("onboarding.noticeManualMode"));
  }

  function updateDraftField(field: keyof Pick<
    EditableDraft,
    "name" | "email" | "phone" | "location" | "headline" | "summary"
  >, value: string) {
    setDraft((current) => current ? { ...current, [field]: value } : current);
  }

  function updateWork(index: number, patch: Partial<WorkExperience>) {
    setDraft((current) => {
      if (!current) return current;
      const next = [...current.work_experience];
      next[index] = { ...next[index], ...patch };
      return { ...current, work_experience: next };
    });
  }

  function updateEducation(index: number, patch: Partial<Education>) {
    setDraft((current) => {
      if (!current) return current;
      const next = [...current.education];
      next[index] = { ...next[index], ...patch };
      return { ...current, education: next };
    });
  }

  function updateLanguage(index: number, patch: Partial<Language>) {
    setDraft((current) => {
      if (!current) return current;
      const next = [...current.languages];
      next[index] = { ...next[index], ...patch };
      return { ...current, languages: next };
    });
  }

  async function confirmDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft) return;

    await run(async () => {
      const created = await request<Profile>("/api/v1/profiles", {
        method: "POST",
        body: JSON.stringify({
          name: draft.name,
          email: draft.email,
          phone: draft.phone || null,
          location: draft.location || null,
          headline: draft.headline || null,
          summary: draft.summary || null,
          work_experience: draft.work_experience,
          education: draft.education,
          technical_skills: draft.technical_skills,
          nontechnical_skills: draft.nontechnical_skills,
          languages: draft.languages,
          professional_links: draft.professional_links,
        }),
      });

      let importedResume: Resume | null = null;
      if (pendingResume) {
        const body = new FormData();
        body.set("document", pendingResume);
        importedResume = await request<Resume>(
          `/api/v1/profiles/${created.id}/resumes/import`,
          { method: "POST", body },
        );
      }

      let extractedCount = 0;
      let extractFailed = false;
      if (importedResume?.extractable) {
        try {
          const extracted = await request<unknown[]>(
            `/api/v1/resumes/${importedResume.id}/extract`,
            { method: "POST", body: JSON.stringify({ use_ai: false }) },
          );
          extractedCount = Array.isArray(extracted) ? extracted.length : 0;
        } catch (reason) {
          extractFailed = true;
          if (reason instanceof Error && classifyFactsError(reason.message) === "locked") {
            throw reason;
          }
        }
      }

      setExtractedFactCount(extractedCount);
      setProfile(created);
      setResumes(importedResume ? [importedResume] : []);
      setPreferences(await request<Preferences>(`/api/v1/profiles/${created.id}/preferences`));
      goTo(2);
      if (!importedResume) {
        setNotice(t("onboarding.noticeProfileManual"));
      } else if (!importedResume.extractable) {
        setNotice(t("onboarding.noticeResumeNotExtractable"));
      } else if (extractFailed) {
        setNotice(t("onboarding.noticeFactsExtractFailed"));
      } else if (extractedCount > 0) {
        setNotice(t("onboarding.noticeProfileWithCvFacts", { count: extractedCount }));
      } else {
        setNotice(t("onboarding.noticeProfileWithCv"));
      }
    });
  }

  function buildPreferencesPayload(form: FormData, current: Preferences | null): Preferences {
    const minimumSalaryRaw = String(form.get("minimum_salary") ?? "").trim();
    const parsedSalary = minimumSalaryRaw ? Number(minimumSalaryRaw) : null;
    return {
      desired_roles: splitList(String(form.get("desired_roles") ?? "")),
      industries: current?.industries ?? [],
      countries: splitList(String(form.get("countries") ?? "")),
      cities: splitList(String(form.get("cities") ?? "")),
      workplace_modes: form.getAll("workplace_modes").map(String),
      employment_types: current?.employment_types ?? [],
      working_hours: current?.working_hours ?? null,
      experience_level: current?.experience_level ?? null,
      minimum_salary: parsedSalary !== null && !Number.isNaN(parsedSalary) ? parsedSalary : null,
      currency: String(form.get("currency") ?? "").trim().toUpperCase() || null,
      languages: current?.languages ?? [],
      availability: current?.availability ?? null,
      conventional_jobs: current?.conventional_jobs ?? true,
      web3_jobs: current?.web3_jobs ?? false,
      freelance: current?.freelance ?? false,
      excluded_employers: splitList(String(form.get("excluded_employers") ?? "")),
      excluded_industries: current?.excluded_industries ?? [],
      mandatory_requirements: current?.mandatory_requirements ?? [],
    };
  }

  async function savePreferences(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const form = new FormData(event.currentTarget);
    const payload = buildPreferencesPayload(form, preferences);

    await run(async () => {
      const saved = await request<Preferences>(`/api/v1/profiles/${profile.id}/preferences`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      setPreferences(saved);
      await loadProfileData(profile.id);
      setSetupActive(false);
      setNotice(t("onboarding.noticeSetupComplete"));
    });
  }

  async function toggleStorage(passphrase?: string) {
    const isUnlocked = system?.storage.unlocked ?? false;
    await run(async () => {
      const state = await request<{ unlocked: boolean }>(
        `/api/v1/storage/${isUnlocked ? "lock" : "unlock"}`,
        {
          method: "POST",
          body:
            !isUnlocked && passphrase
              ? JSON.stringify({ passphrase })
              : undefined,
        },
      );
      if (!state.unlocked) {
        setSystem((current) =>
          current ? { ...current, storage: { ...current.storage, unlocked: false } } : current,
        );
        setProfile(null);
        setResumes([]);
        setPreferences(null);
        setDashboardJobs([]);
        setDashboardMatches([]);
        setDashboardDocuments([]);
        setDashboardApplications([]);
      } else {
        const refreshedStatus = await request<SystemStatus>("/api/status");
        setSystem(refreshedStatus);
        const profiles = await request<Profile[]>("/api/v1/profiles");
        if (profiles[0]) {
          setProfile(profiles[0]);
          setSetupActive(false);
          await loadProfileData(profiles[0].id);
        } else {
          setSetupActive(true);
          goTo(0);
        }
      }
      setNotice(state.unlocked ? t("dashboard.noticeUnlocked") : t("dashboard.noticeLocked"));
    });
  }

  const evidenceFields = new Set(draft?.evidence.map((item) => item.field) ?? []);
  const storageLocked = system ? !system.storage.unlocked : false;
  const localAiReady = Boolean(system?.ollama.available && system.ollama.models.length > 0);
  const ollamaDetectedWithoutModels = Boolean(
    system?.ollama.available && system.ollama.models.length === 0,
  );
  const statusBadgeText = localAiReady
    ? t("dashboard.statusAiReady")
    : t("dashboard.statusSafeMode");

  const firstName = formatDisplayName(profile?.name.trim().split(/\s+/)[0]);
  const topMatches = [...dashboardMatches]
    .sort((a, b) => b.score - a.score)
    .slice(0, 3);
  const staleDocuments = dashboardDocuments.filter((item) => item.state === "stale");
  const staleApplications = dashboardApplications.filter((item) => item.state === "stale");

  const preparedCount = dashboardApplications.filter(
    (item) =>
      item.state === "draft" ||
      item.state === "needs_input" ||
      item.state === "ready_for_review" ||
      item.state === "stale",
  ).length;
  const approvedCount = dashboardApplications.filter(
    (item) => item.state === "approved",
  ).length;
  const openedExternalCount = dashboardApplications.filter(
    (item) => item.state === "opened_external",
  ).length;
  const submittedCount = dashboardApplications.filter(
    (item) => item.state === "submitted",
  ).length;
  const totalTrackedApplications =
    preparedCount + approvedCount + openedExternalCount + submittedCount;

  const staleBannerText =
    staleDocuments.length > 0 && staleApplications.length > 0
      ? t("dashboard.staleBothAlert", {
          docs: staleDocuments.length,
          apps: staleApplications.length,
        })
      : staleDocuments.length > 0
        ? t("dashboard.staleDocumentsAlert", { count: staleDocuments.length })
        : t("dashboard.staleApplicationsAlert", { count: staleApplications.length });

  return (
    <div className="workspace">
      <div className="announcer" role="status" aria-live="polite">{notice}</div>
      {error && (
        <div className="error-banner" role="alert">
          <strong>{t("dashboard.errorPrefix")}</strong> {error}
        </div>
      )}
      {busy && <progress className="busy-progress" aria-label={t("dashboard.busyProgress")} />}

      {!system && !error && (
        <section className="panel">
          <p className="step-kicker">{t("dashboard.startingKicker")}</p>
          <h1 id="main-heading" tabIndex={-1}>{t("dashboard.starting")}</h1>
          <p>{t("dashboard.startingBody")}</p>
          <progress aria-label={t("dashboard.starting")} />
        </section>
      )}

      {storageLocked && (
        <>
          <header className="dashboard-hero">
            <div className="dashboard-hero-copy">
              <p className="eyebrow">{t("dashboard.kicker")}</p>
              <h1 id="main-heading" tabIndex={-1}>{t("dashboard.statusLocked")}</h1>
              <p className="lede">{t("dashboard.privacyLocalLine")}</p>
            </div>
            <span className="status-badge" data-state="locked">
              {t("dashboard.statusLocked")}
            </span>
          </header>
          <StorageUnlockPanel
            status={{
              encrypted: true,
              unlocked: false,
              mode: system?.storage.mode ?? "auto_key",
              passphrase_configured: Boolean(system?.storage.passphrase_configured),
            }}
            busy={busy}
            error={error}
            onUnlock={async (passphrase) => {
              await toggleStorage(passphrase);
            }}
          />
        </>
      )}

      {system && !storageLocked && setupActive && (
        <>
          <header className="dashboard-hero">
            <div className="dashboard-hero-copy">
              <p className="eyebrow">{t("shell.brandTagline")}</p>
              <h1 id="main-heading" tabIndex={-1}>{t("onboarding.step1Title")}</h1>
              <p className="lede">{t("dashboard.privacyLocalLine")}</p>
            </div>
            <span className="status-badge" data-state={localAiReady ? "ok" : "warn"}>
              {statusBadgeText}
            </span>
          </header>

          <nav aria-label={t("onboarding.progressAria")}>
            <ol className="steps" role="list">
              {onboardingSteps.map((label, index) => (
                <li
                  key={label}
                  className={index === step ? "active" : index < step ? "done" : ""}
                  aria-current={index === step ? "step" : undefined}
                >
                  <button
                    type="button"
                    onClick={() => index < step && goTo(index)}
                    disabled={index > step || (index === 1 && !draft)}
                  >
                    <span>{index < step ? "✓" : index + 1}</span>{label}
                  </button>
                </li>
              ))}
            </ol>
          </nav>
          <label className="progress-label" htmlFor="setup-progress">
            {t("onboarding.progressLabel", { step: step + 1, total: onboardingSteps.length })}
          </label>
          <progress id="setup-progress" max={onboardingSteps.length} value={step + 1} />

          <section className="panel" hidden={step !== 0}>
            <p className="step-kicker">{t("onboarding.step1Kicker")}</p>
            <h2 ref={step === 0 ? headingRef : undefined} tabIndex={-1}>
              {t("onboarding.step1Title")}
            </h2>
            <p>{t("onboarding.step1Body")}</p>
            <form
              action="/api/v1/profile-drafts/from-resume"
              method="post"
              encType="multipart/form-data"
              onSubmit={analyzeResume}
            >
              <div className="file-field">
                <label htmlFor="cv-first-document">{t("onboarding.step1FileLabel")}</label>
                <input
                  id="cv-first-document"
                  name="document"
                  type="file"
                  required
                  accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                />
              </div>
              <button className="primary" type="submit" disabled={busy}>
                {t("onboarding.step1Submit")}
              </button>
            </form>
            <div className="button-row">
              <button type="button" onClick={startManualProfile} disabled={busy}>
                {t("onboarding.step1Manual")}
              </button>
            </div>
          </section>

          <section className="panel" hidden={step !== 1 || !draft}>
            {draft && (
              <>
                <p className="step-kicker">{t("onboarding.step2Kicker")}</p>
                <h2 ref={step === 1 ? headingRef : undefined} tabIndex={-1}>
                  {t("onboarding.step2Title")}
                </h2>
                <p>{t("onboarding.step2Body")}</p>
                {draft.file_name && (
                  <p className="meta">{t("onboarding.fileAnalyzed", { file: draft.file_name })}</p>
                )}
                {draft.warnings.length > 0 && (
                  <ul className="item-list">
                    {draft.warnings.map((warning) => <li key={warning}>{warning}</li>)}
                  </ul>
                )}

                <form onSubmit={confirmDraft}>
                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="draft-name">{t("profile.fieldName")} *</label>
                      {evidenceFields.has("name") && (
                        <span className="hint">{t("onboarding.detectedFromCv")}</span>
                      )}
                      <input
                        id="draft-name"
                        required
                        value={draft.name}
                        onChange={(event) => updateDraftField("name", event.target.value)}
                        autoComplete="name"
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="draft-email">{t("profile.fieldEmail")} *</label>
                      {evidenceFields.has("email") && (
                        <span className="hint">{t("onboarding.detectedFromCv")}</span>
                      )}
                      <input
                        id="draft-email"
                        type="email"
                        required
                        value={draft.email}
                        onChange={(event) => updateDraftField("email", event.target.value)}
                        autoComplete="email"
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="draft-phone">{t("profile.fieldPhone")}</label>
                      {evidenceFields.has("phone") && (
                        <span className="hint">{t("onboarding.detectedFromCv")}</span>
                      )}
                      <input
                        id="draft-phone"
                        value={draft.phone}
                        onChange={(event) => updateDraftField("phone", event.target.value)}
                        autoComplete="tel"
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="draft-location">{t("profile.fieldLocation")}</label>
                      {evidenceFields.has("location") && (
                        <span className="hint">{t("onboarding.detectedFromCv")}</span>
                      )}
                      <input
                        id="draft-location"
                        value={draft.location}
                        onChange={(event) => updateDraftField("location", event.target.value)}
                      />
                    </div>
                  </div>

                  <div className="field">
                    <label htmlFor="draft-headline">{t("profile.fieldHeadline")}</label>
                    {evidenceFields.has("headline") && (
                      <span className="hint">{t("onboarding.detectedFromCv")}</span>
                    )}
                    <input
                      id="draft-headline"
                      value={draft.headline}
                      onChange={(event) => updateDraftField("headline", event.target.value)}
                    />
                  </div>

                  <div className="field">
                    <label htmlFor="draft-summary">{t("profile.fieldSummary")}</label>
                    {evidenceFields.has("summary") && (
                      <span className="hint">{t("onboarding.detectedFromCv")}</span>
                    )}
                    <textarea
                      id="draft-summary"
                      rows={4}
                      value={draft.summary}
                      onChange={(event) => updateDraftField("summary", event.target.value)}
                    />
                  </div>

                  <div className="field">
                    <label htmlFor="draft-technical-skills">{t("profile.fieldTechnicalSkills")}</label>
                    {evidenceFields.has("technical_skills") && (
                      <span className="hint">{t("onboarding.detectedFromCvSkills")}</span>
                    )}
                    <textarea
                      id="draft-technical-skills"
                      rows={6}
                      value={draft.technical_skills.join("\n")}
                      onChange={(event) =>
                        setDraft((current) =>
                          current
                            ? { ...current, technical_skills: splitLines(event.target.value) }
                            : current,
                        )
                      }
                    />
                  </div>

                  <div className="field">
                    <label htmlFor="draft-nontechnical-skills">{t("profile.fieldNontechnicalSkills")}</label>
                    <textarea
                      id="draft-nontechnical-skills"
                      rows={4}
                      value={draft.nontechnical_skills.join("\n")}
                      onChange={(event) =>
                        setDraft((current) =>
                          current
                            ? { ...current, nontechnical_skills: splitLines(event.target.value) }
                            : current,
                        )
                      }
                    />
                  </div>

                  <div className="field">
                    <label htmlFor="draft-professional-links">{t("profile.fieldLinks")}</label>
                    {evidenceFields.has("professional_links") && (
                      <span className="hint">{t("onboarding.detectedFromCvLines")}</span>
                    )}
                    <textarea
                      id="draft-professional-links"
                      rows={3}
                      value={draft.professional_links.join("\n")}
                      onChange={(event) =>
                        setDraft((current) =>
                          current
                            ? { ...current, professional_links: splitLinks(event.target.value) }
                            : current,
                        )
                      }
                    />
                  </div>

                  <section aria-labelledby="experience-review-title">
                    <h3 id="experience-review-title">{t("onboarding.experienceHeading")}</h3>
                    {draft.work_experience.length === 0 ? (
                      <p className="empty">{t("onboarding.experienceEmpty")}</p>
                    ) : (
                      <div className="item-list">
                        {draft.work_experience.map((item, index) => (
                          <article
                            className="experience-card"
                            key={`${item.employer}-${item.title}-${index}`}
                          >
                            <div className="field">
                              <label htmlFor={`work-title-${index}`}>{t("onboarding.workRole")}</label>
                              <input
                                id={`work-title-${index}`}
                                value={item.title}
                                onChange={(event) => updateWork(index, { title: event.target.value })}
                              />
                            </div>
                            <div className="field">
                              <label htmlFor={`work-employer-${index}`}>{t("onboarding.workEmployer")}</label>
                              <input
                                id={`work-employer-${index}`}
                                value={item.employer}
                                onChange={(event) => updateWork(index, { employer: event.target.value })}
                              />
                            </div>
                            <div className="field">
                              <label htmlFor={`work-start-${index}`}>{t("onboarding.workStart")}</label>
                              <input
                                id={`work-start-${index}`}
                                value={item.start_date ?? ""}
                                onChange={(event) => updateWork(index, { start_date: event.target.value || null })}
                              />
                            </div>
                            <div className="field">
                              <label htmlFor={`work-end-${index}`}>{t("onboarding.workEnd")}</label>
                              <input
                                id={`work-end-${index}`}
                                value={item.end_date ?? ""}
                                onChange={(event) => updateWork(index, { end_date: event.target.value || null })}
                              />
                            </div>
                            <div className="field experience-field-full">
                              <label htmlFor={`work-location-${index}`}>{t("onboarding.workLocation")}</label>
                              <input
                                id={`work-location-${index}`}
                                value={item.location ?? ""}
                                onChange={(event) => updateWork(index, { location: event.target.value || null })}
                              />
                            </div>
                            <div className="field experience-field-full">
                              <label htmlFor={`work-description-${index}`}>{t("onboarding.workDescription")}</label>
                              <textarea
                                id={`work-description-${index}`}
                                rows={5}
                                value={item.description ?? ""}
                                onChange={(event) => updateWork(index, { description: event.target.value || null })}
                              />
                            </div>
                          </article>
                        ))}
                      </div>
                    )}
                  </section>

                  <section aria-labelledby="education-review-title">
                    <h3 id="education-review-title">{t("onboarding.educationHeading")}</h3>
                    {draft.education.length === 0 ? (
                      <p className="empty">{t("onboarding.educationEmpty")}</p>
                    ) : (
                      <div className="item-list">
                        {draft.education.map((item, index) => (
                          <article className="item" key={`${item.institution}-${index}`}>
                            <div className="field-grid">
                              <div className="field">
                                <label htmlFor={`education-credential-${index}`}>
                                  {t("onboarding.eduCredential")}
                                </label>
                                <input
                                  id={`education-credential-${index}`}
                                  value={item.credential ?? ""}
                                  onChange={(event) =>
                                    updateEducation(index, { credential: event.target.value || null })
                                  }
                                />
                              </div>
                              <div className="field">
                                <label htmlFor={`education-institution-${index}`}>
                                  {t("onboarding.eduInstitution")}
                                </label>
                                <input
                                  id={`education-institution-${index}`}
                                  value={item.institution}
                                  onChange={(event) => updateEducation(index, { institution: event.target.value })}
                                />
                              </div>
                              <div className="field">
                                <label htmlFor={`education-start-${index}`}>{t("onboarding.workStart")}</label>
                                <input
                                  id={`education-start-${index}`}
                                  value={item.start_date ?? ""}
                                  onChange={(event) =>
                                    updateEducation(index, { start_date: event.target.value || null })
                                  }
                                />
                              </div>
                              <div className="field">
                                <label htmlFor={`education-end-${index}`}>{t("onboarding.workEnd")}</label>
                                <input
                                  id={`education-end-${index}`}
                                  value={item.end_date ?? ""}
                                  onChange={(event) =>
                                    updateEducation(index, { end_date: event.target.value || null })
                                  }
                                />
                              </div>
                            </div>
                          </article>
                        ))}
                      </div>
                    )}
                  </section>

                  <section aria-labelledby="languages-review-title">
                    <h3 id="languages-review-title">{t("onboarding.languagesHeading")}</h3>
                    {draft.languages.length === 0 ? (
                      <p className="empty">{t("onboarding.languagesEmpty")}</p>
                    ) : (
                      <div className="item-list">
                        {draft.languages.map((item, index) => (
                          <article className="item" key={`${item.name}-${index}`}>
                            <div className="field-grid">
                              <div className="field">
                                <label htmlFor={`language-name-${index}`}>{t("onboarding.langName")}</label>
                                <input
                                  id={`language-name-${index}`}
                                  value={item.name}
                                  onChange={(event) => updateLanguage(index, { name: event.target.value })}
                                />
                              </div>
                              <div className="field">
                                <label htmlFor={`language-level-${index}`}>{t("onboarding.langLevel")}</label>
                                <select
                                  id={`language-level-${index}`}
                                  value={item.proficiency}
                                  onChange={(event) =>
                                    updateLanguage(index, {
                                      proficiency: event.target.value as Language["proficiency"],
                                    })
                                  }
                                >
                                  <option value="basic">{t("onboarding.langBasic")}</option>
                                  <option value="conversational">{t("onboarding.langConversational")}</option>
                                  <option value="professional">{t("onboarding.langProfessional")}</option>
                                  <option value="native">{t("onboarding.langNative")}</option>
                                </select>
                              </div>
                            </div>
                          </article>
                        ))}
                      </div>
                    )}
                  </section>

                  <div className="button-row">
                    <button className="primary" type="submit" disabled={busy}>
                      {t("onboarding.confirmSave")}
                    </button>
                    <button type="button" onClick={() => goTo(0)} disabled={busy}>
                      {t("onboarding.uploadAnother")}
                    </button>
                  </div>
                </form>
              </>
            )}
          </section>

          <section className="panel" hidden={step !== 2 || !profile}>
            {profile && (
              <>
                <p className="step-kicker">{t("onboarding.step3Kicker")}</p>
                <h2 ref={step === 2 ? headingRef : undefined} tabIndex={-1}>
                  {t("onboarding.step3Title")}
                </h2>
                <p>{t("onboarding.step3Body")}</p>
                {extractedFactCount > 0 ? (
                  <p>
                    <Link href="/profile">{t("onboarding.factsReviewCta")}</Link>
                  </p>
                ) : null}
                <form key={preferences ? JSON.stringify(preferences) : "step3-prefs"} onSubmit={savePreferences}>
                  <div className="field">
                    <label htmlFor="desired-roles">{t("profile.prefRoles")}</label>
                    <input
                      id="desired-roles"
                      name="desired_roles"
                      defaultValue={preferences?.desired_roles.join(", ") || profile.headline || ""}
                    />
                  </div>
                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="countries">{t("profile.prefCountries")}</label>
                      <input id="countries" name="countries" defaultValue={preferences?.countries.join(", ") ?? ""} />
                    </div>
                    <div className="field">
                      <label htmlFor="cities">{t("profile.prefCities")}</label>
                      <input
                        id="cities"
                        name="cities"
                        defaultValue={preferences?.cities.join(", ") || profile.location || ""}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="minimum-salary">{t("profile.prefMinSalary")}</label>
                      <input
                        id="minimum-salary"
                        name="minimum_salary"
                        type="number"
                        min="0"
                        defaultValue={preferences?.minimum_salary ?? ""}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="currency">{t("profile.prefCurrency")}</label>
                      <input
                        id="currency"
                        name="currency"
                        maxLength={3}
                        placeholder="EUR"
                        defaultValue={preferences?.currency ?? ""}
                      />
                    </div>
                  </div>
                  <fieldset>
                    <legend>{t("profile.prefWorkplaceLegend")}</legend>
                    <div className="checks">
                      <label>
                        <input
                          type="checkbox"
                          name="workplace_modes"
                          value="remote"
                          defaultChecked={preferences?.workplace_modes.includes("remote") ?? false}
                        />{" "}
                        {t("profile.modeRemote")}
                      </label>
                      <label>
                        <input
                          type="checkbox"
                          name="workplace_modes"
                          value="hybrid"
                          defaultChecked={preferences?.workplace_modes.includes("hybrid") ?? false}
                        />{" "}
                        {t("profile.modeHybrid")}
                      </label>
                      <label>
                        <input
                          type="checkbox"
                          name="workplace_modes"
                          value="onsite"
                          defaultChecked={preferences?.workplace_modes.includes("onsite") ?? false}
                        />{" "}
                        {t("profile.modeOnsite")}
                      </label>
                    </div>
                  </fieldset>
                  <div className="field">
                    <label htmlFor="excluded-employers">{t("profile.prefExcludedEmployers")}</label>
                    <input
                      id="excluded-employers"
                      name="excluded_employers"
                      defaultValue={preferences?.excluded_employers.join(", ") ?? ""}
                    />
                  </div>
                  <button className="primary" type="submit" disabled={busy}>
                    {t("onboarding.finishSetup")}
                  </button>
                </form>
              </>
            )}
          </section>
        </>
      )}

      {system && !storageLocked && !setupActive && profile && (
        <>
          <header className="dashboard-hero">
            <div className="dashboard-hero-copy">
              <p className="eyebrow">{t("dashboard.kicker")}</p>
              <h1 id="dashboard-title" tabIndex={-1}>
                {firstName
                  ? t("dashboard.greeting", { name: firstName })
                  : t("dashboard.greetingFallback")}
              </h1>
              <p className="lede">{t("dashboard.subtitle")}</p>
            </div>
            <span className="status-badge" data-state={localAiReady ? "ok" : "warn"}>
              {statusBadgeText}
            </span>
          </header>

          {(staleDocuments.length > 0 || staleApplications.length > 0) && (
            <div className="dashboard-stale-banner" role="status">
              <p>
                <strong>{t("dashboard.staleTitle")}.</strong> {staleBannerText}
              </p>
              <div className="actions">
                {staleDocuments.length > 0 && (
                  <Link className="button-link" href="/documents">
                    {t("dashboard.reviewDocuments")}
                  </Link>
                )}
                {staleApplications.length > 0 && (
                  <Link className="button-link" href="/applications">
                    {t("dashboard.reviewApplications")}
                  </Link>
                )}
              </div>
            </div>
          )}

          <section className="work-grid three" aria-label={t("dashboard.cardsAriaLabel")}>
            <article className="work-card" aria-labelledby="card-matches-title">
              <div className="dashboard-card-head">
                <h2 id="card-matches-title">{t("dashboard.bestMatches")}</h2>
                <p>{t("dashboard.bestMatchesSubtitle")}</p>
              </div>

              {topMatches.length > 0 ? (
                <ul className="dashboard-match-list" role="list">
                  {topMatches.map((match) => (
                    <li key={match.id} className="dashboard-match-item">
                      <div className="dashboard-match-meta">
                        <strong>{formatDisplayRole(match.title)}</strong>
                        <span>{match.company}</span>
                      </div>
                      <span
                        className={
                          match.eligibility_state === "eligible"
                            ? "badge confirmed"
                            : match.eligibility_state === "blocked"
                              ? "badge rejected"
                              : "badge"
                        }
                      >
                        {t("dashboard.matchScore", { score: Math.round(match.score) })}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="empty">
                  {resumes.length === 0
                    ? t("dashboard.matchesEmptyNoCv")
                    : dashboardJobs.length === 0
                      ? t("dashboard.matchesEmptyNoJobs")
                      : t("dashboard.matchesEmptyNotRun")}
                </p>
              )}

              <div className="dashboard-card-footer">
                {topMatches.length > 0 ? (
                  <Link className="primary" href="/matches">
                    {t("dashboard.viewMatches")}
                  </Link>
                ) : resumes.length === 0 ? (
                  <>
                    <Link className="primary" href="/profile">
                      {t("dashboard.ctaUploadCv")}
                    </Link>
                    <Link className="button-link" href="/jobs">
                      {t("dashboard.ctaDiscover")}
                    </Link>
                  </>
                ) : dashboardJobs.length === 0 ? (
                  <Link className="primary" href="/jobs">
                    {t("dashboard.ctaDiscover")}
                  </Link>
                ) : (
                  <Link className="primary" href="/matches">
                    {t("dashboard.ctaRunMatching")}
                  </Link>
                )}
              </div>
            </article>

            <article className="work-card" aria-labelledby="card-applications-title">
              <div className="dashboard-card-head">
                <h2 id="card-applications-title">{t("dashboard.applications")}</h2>
                <p>{t("dashboard.applicationsSubtitle")}</p>
              </div>

              <dl className="dashboard-counters">
                <div className="dashboard-counter">
                  <dt>{t("dashboard.prepared")}</dt>
                  <dd>{preparedCount}</dd>
                </div>
                <div className="dashboard-counter">
                  <dt>{t("dashboard.approved")}</dt>
                  <dd>{approvedCount}</dd>
                </div>
                <div className="dashboard-counter">
                  <dt>{t("dashboard.openedExternally")}</dt>
                  <dd>{openedExternalCount}</dd>
                </div>
                <div className="dashboard-counter">
                  <dt>{t("dashboard.submitted")}</dt>
                  <dd>{submittedCount}</dd>
                </div>
              </dl>

              {totalTrackedApplications === 0 && (
                <p className="hint">{t("dashboard.applicationsEmpty")}</p>
              )}

              <div className="dashboard-card-footer">
                <Link className="primary" href="/applications">
                  {t("dashboard.openApplications")}
                </Link>
              </div>
            </article>

            <article className="work-card" aria-labelledby="card-local-ai-title">
              <div className="dashboard-card-head">
                <h2 id="card-local-ai-title">{t("dashboard.localAi")}</h2>
              </div>

              <div className="dashboard-ai-body">
                <div>
                  <span className="status-badge" data-state={localAiReady ? "ok" : "warn"}>
                    {statusBadgeText}
                  </span>
                </div>
                <p>
                  {localAiReady
                    ? t("dashboard.localAiReadyDesc")
                    : t("dashboard.localAiSafeModeDesc")}
                </p>
                {ollamaDetectedWithoutModels && (
                  <p className="hint">{t("dashboard.localAiNoModelsHint")}</p>
                )}
                <p>{t("dashboard.privacyLocalLine")}</p>
                <p className="hint">{t("dashboard.humanControlLine")}</p>
              </div>

              <div className="dashboard-card-footer">
                <Link className="primary" href="/agent">
                  {t("dashboard.aiEngine")}
                </Link>
                <Link className="button-link" href="/settings">
                  {t("dashboard.settings")}
                </Link>
                <button type="button" onClick={() => void toggleStorage()} disabled={busy}>
                  {t("dashboard.lockData")}
                </button>
              </div>
            </article>
          </section>
        </>
      )}
    </div>
  );
}
