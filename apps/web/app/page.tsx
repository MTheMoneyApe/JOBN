"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";

import { LocalAiPanel } from "./_components/local-ai-panel";
import { MainNav } from "./_components/main-nav";
import { StorageUnlockPanel } from "./_components/storage-unlock-panel";
import { bootstrapLocalSession, localFetch } from "./_lib/local-api";

const onboardingSteps = ["Currículum", "Revisar perfil", "Qué buscas"];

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
  data_dir?: string;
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
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const headingRef = useRef<HTMLHeadingElement>(null);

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
          ? "Frase de acceso incorrecta o ausente."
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
        setError(reason instanceof Error ? reason.message : "Backend local no disponible.");
      }
    })();
    // Initial local bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
      setError(reason instanceof Error ? reason.message : "Error inesperado.");
    } finally {
      setBusy(false);
    }
  }

  async function analyzeResume(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const file = form.get("document");
    if (!(file instanceof File) || file.size === 0) {
      setError("Selecciona un PDF o DOCX válido.");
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
      setNotice("JOBN preparó un borrador local. Revísalo antes de guardar nada.");
    });
  }

  function startManualProfile() {
    setPendingResume(null);
    setDraft(emptyDraft());
    goTo(1);
    setNotice("Modo manual. Solo guardaremos lo que confirmes.");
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

      setProfile(created);
      setResumes(importedResume ? [importedResume] : []);
      setPreferences(await request<Preferences>(`/api/v1/profiles/${created.id}/preferences`));
      goTo(2);
      setNotice(
        importedResume
          ? "Perfil confirmado y CV guardado cifrado localmente."
          : "Perfil manual guardado cifrado localmente.",
      );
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
      setNotice("Configuración lista. Tu dashboard ya está preparado.");
    });
  }

  async function saveExistingPreferences(event: FormEvent<HTMLFormElement>) {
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
      let matchesRecalculated = false;
      if (dashboardJobs.length > 0) {
        try {
          await request(`/api/v1/profiles/${profile.id}/matches/refresh`, { method: "POST" });
          matchesRecalculated = true;
        } catch {
          /* Matching refresh failure should not block saving preferences. */
        }
      }
      await loadProfileData(profile.id);
      setNotice(
        matchesRecalculated
          ? "Preferencias guardadas y coincidencias recalculadas. JOBN revisará la vigencia de las candidaturas que dependan de estos datos."
          : "Preferencias guardadas. JOBN las usará al calcular nuevas coincidencias.",
      );
    });
  }

  async function saveExistingProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const form = new FormData(event.currentTarget);
    await run(async () => {
      const updated = await request<Profile>(`/api/v1/profiles/${profile.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: String(form.get("name") ?? ""),
          email: String(form.get("email") ?? ""),
          phone: String(form.get("phone") ?? "") || null,
          location: String(form.get("location") ?? "") || null,
          headline: String(form.get("headline") ?? "") || null,
          summary: String(form.get("summary") ?? "") || null,
          technical_skills: splitLines(String(form.get("technical_skills") ?? "")),
          nontechnical_skills: splitLines(String(form.get("nontechnical_skills") ?? "")),
          professional_links: splitLinks(String(form.get("professional_links") ?? "")),
        }),
      });
      setProfile(updated);
      await loadProfileData(updated.id);
      setNotice("Perfil actualizado. JOBN revisará la vigencia de lo que dependa de estos datos.");
    });
  }

  async function importAdditionalResume(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const form = new FormData(event.currentTarget);
    const file = form.get("document");
    if (!(file instanceof File) || file.size === 0) {
      setError("Selecciona un PDF o DOCX válido.");
      return;
    }
    await run(async () => {
      const body = new FormData();
      body.set("document", file);
      await request<Resume>(`/api/v1/profiles/${profile.id}/resumes/import`, {
        method: "POST",
        body,
      });
      await loadProfileData(profile.id);
      event.currentTarget.reset();
      setNotice("Currículum guardado cifrado localmente.");
    });
  }

  async function exportProfile() {
    if (!profile) return;
    await run(async () => {
      const data = await request<Record<string, unknown>>(`/api/v1/profiles/${profile.id}/export`);
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = "jobn-profile-export.json";
      link.click();
      URL.revokeObjectURL(url);
      setNotice("Exportación en texto plano descargada. Guárdala con cuidado.");
    });
  }

  async function deleteProfile() {
    if (!profile || !window.confirm("¿Eliminar definitivamente el perfil y todos sus datos?")) return;
    await run(async () => {
      await request(`/api/v1/profiles/${profile.id}`, {
        method: "DELETE",
        headers: { "X-JOBN-Confirm": "delete-profile" },
      });
      setProfile(null);
      setResumes([]);
      setPreferences(null);
      setDraft(null);
      setPendingResume(null);
      setSetupActive(true);
      goTo(0);
      setNotice("Perfil y datos asociados eliminados.");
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
      setNotice(state.unlocked ? "Almacenamiento desbloqueado." : "Almacenamiento bloqueado.");
    });
  }

  const evidenceFields = new Set(draft?.evidence.map((item) => item.field) ?? []);
  const storageLocked = system ? !system.storage.unlocked : false;

  const topMatches = [...dashboardMatches]
    .sort((a, b) => b.score - a.score)
    .slice(0, 3);
  const staleDocuments = dashboardDocuments.filter((item) => item.state === "stale");
  const staleApplications = dashboardApplications.filter((item) => item.state === "stale");
  const activeApplications = dashboardApplications.filter(
    (item) => item.state !== "submitted" && item.state !== "withdrawn",
  );
  const applicationsNeedingInput = activeApplications.filter(
    (item) => item.state === "draft" || item.state === "needs_input" || item.state === "stale",
  );
  const approvedDocuments = dashboardDocuments.filter(
    (item) => item.state === "approved" && item.is_document_approved,
  );
  const topMatch = topMatches[0] ?? null;
  const approvedResumeForTopMatch = topMatch
    ? approvedDocuments.some(
        (item) => item.job_id === topMatch.job_id && item.document_type === "resume",
      )
    : false;

  const nextAction = (() => {
    if (dashboardJobs.length === 0) {
      return {
        href: "/jobs",
        label: "Añadir o sincronizar empleos",
        description: "Conecta una fuente pública para traer oportunidades reales.",
      };
    }
    if (dashboardMatches.length === 0) {
      return {
        href: "/matches",
        label: "Calcular coincidencias",
        description: "Analiza tus empleos guardados contra el perfil confirmado.",
      };
    }
    if (!approvedResumeForTopMatch && topMatch) {
      const query = new URLSearchParams({
        profile_id: profile?.id ?? "",
        job_id: topMatch.job_id,
        match_id: topMatch.id,
      });
      return {
        href: `/documents?${query.toString()}`,
        label: "Preparar documentos para tu mejor match",
        description: `${topMatch.title} · ${topMatch.company} · ${topMatch.score.toFixed(1)}/100`,
      };
    }
    if (activeApplications.length === 0 && topMatch) {
      const query = new URLSearchParams({
        profile_id: profile?.id ?? "",
        job_id: topMatch.job_id,
        match_id: topMatch.id,
      });
      return {
        href: `/applications?${query.toString()}`,
        label: "Preparar una candidatura",
        description: "Crea el paquete local y revisa cada respuesta antes de abrir la solicitud oficial.",
      };
    }
    if (applicationsNeedingInput.length > 0) {
      return {
        href: "/applications",
        label: "Continuar candidaturas pendientes",
        description: `${applicationsNeedingInput.length} candidatura(s) requieren revisión o datos.`,
      };
    }
    return {
      href: "/matches",
      label: "Revisar mejores coincidencias",
      description: "Explora nuevos matches y decide cuál preparar después.",
    };
  })();

  return (
    <>
      <a className="skip-link" href="#main-heading">Saltar al contenido</a>
      <header className="site-header">
        <Link className="brand" href="/">
          <span className="brand-mark" aria-hidden="true">J</span> JOBN
        </Link>
        <MainNav current="dashboard" />
        <div className="privacy-pill"><span aria-hidden="true">●</span> Local y cifrado</div>
      </header>

      <main className="shell">
        <aside className="system-card" aria-labelledby="system-title">
          <div>
            <p className="eyebrow">Agente profesional local</p>
            <h1 id="main-heading" tabIndex={-1}>Tu carrera, bajo tu control.</h1>
            <p className="lede">
              JOBN hace el trabajo pesado. Tú revisas los datos y tomas las decisiones.
            </p>
          </div>
          <section>
            <h2 id="system-title">Estado local</h2>
            {!system && !error && <progress aria-label="Conectando con el backend local" />}
            {system && (
              <>
                <dl className="status-list">
                  <div><dt>Motor local</dt><dd data-state="ok">Disponible</dd></div>
                  <div>
                    <dt>Datos cifrados</dt>
                    <dd data-state={system.storage.unlocked ? "ok" : "warn"}>
                      {system.storage.unlocked ? "Desbloqueados" : "Bloqueados"}
                    </dd>
                  </div>
                  <div>
                    <dt>IA local</dt>
                    <dd data-state={system.ollama.available ? "ok" : "warn"}>
                      {system.ollama.available ? "Disponible" : "Opcional · no disponible"}
                    </dd>
                  </div>
                  {system.data_dir ? (
                    <div>
                      <dt>Directorio de datos</dt>
                      <dd>
                        <code>{system.data_dir}</code>
                      </dd>
                    </div>
                  ) : null}
                </dl>
                {system.storage.unlocked ? (
                  <button type="button" onClick={() => void toggleStorage()} disabled={busy}>
                    Bloquear datos locales
                  </button>
                ) : null}
                {token ? <LocalAiPanel sessionToken={token} /> : null}
              </>
            )}
          </section>
          <p className="privacy-note">
            <strong>Privacidad por diseño.</strong> El CV se analiza en tu equipo antes de que
            confirmes qué guardar.
          </p>
        </aside>

        <div className="workspace">
          <div className="announcer" role="status" aria-live="polite">{notice}</div>
          {error && (
            <div className="error-banner" role="alert">
              <strong>No se pudo continuar.</strong> {error}
            </div>
          )}
          {busy && <progress className="busy-progress" aria-label="Procesando solicitud local" />}

          {!system && !error && (
            <section className="panel">
              <p className="step-kicker">Arranque local</p>
              <h2>Iniciando JOBN…</h2>
              <p>Estamos conectando con el motor local y tu espacio cifrado.</p>
              <progress aria-label="Iniciando JOBN" />
            </section>
          )}

          {storageLocked && (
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
          )}

          {system && !storageLocked && setupActive && (
            <>
              <nav aria-label="Progreso de configuración">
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
                Configuración: paso {step + 1} de {onboardingSteps.length}
              </label>
              <progress id="setup-progress" max={onboardingSteps.length} value={step + 1} />

              <section className="panel" hidden={step !== 0}>
                <p className="step-kicker">Paso 1 · Empieza con lo que ya tienes</p>
                <h2 ref={step === 0 ? headingRef : undefined} tabIndex={-1}>
                  Sube tu CV. JOBN rellena el resto.
                </h2>
                <p>
                  PDF o DOCX, máximo 10 MB. Primero lo analizamos localmente; no creamos ningún
                  perfil hasta que revises el borrador.
                </p>
                <form
                  action="/api/v1/profile-drafts/from-resume"
                  method="post"
                  encType="multipart/form-data"
                  onSubmit={analyzeResume}
                >
                  <div className="file-field">
                    <label htmlFor="cv-first-document">Tu currículum</label>
                    <input
                      id="cv-first-document"
                      name="document"
                      type="file"
                      required
                      accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    />
                  </div>
                  <button className="primary" type="submit" disabled={busy}>
                    Analizar mi CV
                  </button>
                </form>
                <div className="button-row">
                  <button type="button" onClick={startManualProfile} disabled={busy}>
                    No tengo CV · Rellenar manualmente
                  </button>
                </div>
              </section>

              <section className="panel" hidden={step !== 1 || !draft}>
                {draft && (
                  <>
                    <p className="step-kicker">Paso 2 · Revisión humana</p>
                    <h2 ref={step === 1 ? headingRef : undefined} tabIndex={-1}>
                      Esto es lo que JOBN entendió de tu perfil
                    </h2>
                    <p>
                      Corrige cualquier dato antes de guardarlo. Los campos marcados como
                      “Detectado del CV” tienen evidencia directa en el archivo.
                    </p>
                    {draft.file_name && <p className="meta">Archivo analizado: {draft.file_name}</p>}
                    {draft.warnings.length > 0 && (
                      <ul className="item-list">
                        {draft.warnings.map((warning) => <li key={warning}>{warning}</li>)}
                      </ul>
                    )}

                    <form onSubmit={confirmDraft}>
                      <div className="field-grid">
                        <div className="field">
                          <label htmlFor="draft-name">Nombre completo *</label>
                          {evidenceFields.has("name") && <span className="hint">Detectado del CV</span>}
                          <input
                            id="draft-name"
                            required
                            value={draft.name}
                            onChange={(event) => updateDraftField("name", event.target.value)}
                            autoComplete="name"
                          />
                        </div>
                        <div className="field">
                          <label htmlFor="draft-email">Correo profesional *</label>
                          {evidenceFields.has("email") && <span className="hint">Detectado del CV</span>}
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
                          <label htmlFor="draft-phone">Teléfono</label>
                          {evidenceFields.has("phone") && <span className="hint">Detectado del CV</span>}
                          <input
                            id="draft-phone"
                            value={draft.phone}
                            onChange={(event) => updateDraftField("phone", event.target.value)}
                            autoComplete="tel"
                          />
                        </div>
                        <div className="field">
                          <label htmlFor="draft-location">Ubicación</label>
                          {evidenceFields.has("location") && <span className="hint">Detectado del CV</span>}
                          <input
                            id="draft-location"
                            value={draft.location}
                            onChange={(event) => updateDraftField("location", event.target.value)}
                          />
                        </div>
                      </div>

                      <div className="field">
                        <label htmlFor="draft-headline">Titular profesional</label>
                        {evidenceFields.has("headline") && <span className="hint">Detectado del CV</span>}
                        <input
                          id="draft-headline"
                          value={draft.headline}
                          onChange={(event) => updateDraftField("headline", event.target.value)}
                        />
                      </div>

                      <div className="field">
                        <label htmlFor="draft-summary">Resumen</label>
                        {evidenceFields.has("summary") && <span className="hint">Detectado del CV</span>}
                        <textarea
                          id="draft-summary"
                          rows={4}
                          value={draft.summary}
                          onChange={(event) => updateDraftField("summary", event.target.value)}
                        />
                      </div>

                      <div className="field">
                        <label htmlFor="draft-technical-skills">Habilidades técnicas</label>
                        {evidenceFields.has("technical_skills") && (
                          <span className="hint">Detectadas del CV · una por línea</span>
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
                        <label htmlFor="draft-nontechnical-skills">Otras habilidades</label>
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
                        <label htmlFor="draft-professional-links">Enlaces profesionales</label>
                        {evidenceFields.has("professional_links") && (
                          <span className="hint">Detectados del CV · uno por línea</span>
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
                        <h3 id="experience-review-title">Experiencia detectada</h3>
                        {draft.work_experience.length === 0 ? (
                          <p className="empty">No se detectó experiencia estructurada. Puedes continuar y completarla más adelante.</p>
                        ) : (
                          <div className="item-list">
                            {draft.work_experience.map((item, index) => (
                              <article className="item" key={`${item.employer}-${item.title}-${index}`}>
                                <div className="field-grid">
                                  <div className="field">
                                    <label htmlFor={`work-title-${index}`}>Cargo</label>
                                    <input
                                      id={`work-title-${index}`}
                                      value={item.title}
                                      onChange={(event) => updateWork(index, { title: event.target.value })}
                                    />
                                  </div>
                                  <div className="field">
                                    <label htmlFor={`work-employer-${index}`}>Empresa</label>
                                    <input
                                      id={`work-employer-${index}`}
                                      value={item.employer}
                                      onChange={(event) => updateWork(index, { employer: event.target.value })}
                                    />
                                  </div>
                                  <div className="field">
                                    <label htmlFor={`work-start-${index}`}>Desde</label>
                                    <input
                                      id={`work-start-${index}`}
                                      value={item.start_date ?? ""}
                                      onChange={(event) => updateWork(index, { start_date: event.target.value || null })}
                                    />
                                  </div>
                                  <div className="field">
                                    <label htmlFor={`work-end-${index}`}>Hasta</label>
                                    <input
                                      id={`work-end-${index}`}
                                      value={item.end_date ?? ""}
                                      onChange={(event) => updateWork(index, { end_date: event.target.value || null })}
                                    />
                                  </div>
                                  <div className="field">
                                    <label htmlFor={`work-location-${index}`}>Ubicación del puesto</label>
                                    <input
                                      id={`work-location-${index}`}
                                      value={item.location ?? ""}
                                      onChange={(event) => updateWork(index, { location: event.target.value || null })}
                                    />
                                  </div>
                                </div>
                                <div className="field">
                                  <label htmlFor={`work-description-${index}`}>Descripción detectada</label>
                                  <textarea
                                    id={`work-description-${index}`}
                                    rows={4}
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
                        <h3 id="education-review-title">Formación detectada</h3>
                        {draft.education.length === 0 ? (
                          <p className="empty">No se detectó formación estructurada.</p>
                        ) : (
                          <div className="item-list">
                            {draft.education.map((item, index) => (
                              <article className="item" key={`${item.institution}-${index}`}>
                                <div className="field-grid">
                                  <div className="field">
                                    <label htmlFor={`education-credential-${index}`}>Titulación</label>
                                    <input
                                      id={`education-credential-${index}`}
                                      value={item.credential ?? ""}
                                      onChange={(event) => updateEducation(index, { credential: event.target.value || null })}
                                    />
                                  </div>
                                  <div className="field">
                                    <label htmlFor={`education-institution-${index}`}>Institución</label>
                                    <input
                                      id={`education-institution-${index}`}
                                      value={item.institution}
                                      onChange={(event) => updateEducation(index, { institution: event.target.value })}
                                    />
                                  </div>
                                  <div className="field">
                                    <label htmlFor={`education-start-${index}`}>Desde</label>
                                    <input
                                      id={`education-start-${index}`}
                                      value={item.start_date ?? ""}
                                      onChange={(event) => updateEducation(index, { start_date: event.target.value || null })}
                                    />
                                  </div>
                                  <div className="field">
                                    <label htmlFor={`education-end-${index}`}>Hasta</label>
                                    <input
                                      id={`education-end-${index}`}
                                      value={item.end_date ?? ""}
                                      onChange={(event) => updateEducation(index, { end_date: event.target.value || null })}
                                    />
                                  </div>
                                </div>
                              </article>
                            ))}
                          </div>
                        )}
                      </section>

                      <section aria-labelledby="languages-review-title">
                        <h3 id="languages-review-title">Idiomas detectados</h3>
                        {draft.languages.length === 0 ? (
                          <p className="empty">No se detectaron idiomas estructurados.</p>
                        ) : (
                          <div className="item-list">
                            {draft.languages.map((item, index) => (
                              <article className="item" key={`${item.name}-${index}`}>
                                <div className="field-grid">
                                  <div className="field">
                                    <label htmlFor={`language-name-${index}`}>Idioma</label>
                                    <input
                                      id={`language-name-${index}`}
                                      value={item.name}
                                      onChange={(event) => updateLanguage(index, { name: event.target.value })}
                                    />
                                  </div>
                                  <div className="field">
                                    <label htmlFor={`language-level-${index}`}>Nivel</label>
                                    <select
                                      id={`language-level-${index}`}
                                      value={item.proficiency}
                                      onChange={(event) =>
                                        updateLanguage(index, {
                                          proficiency: event.target.value as Language["proficiency"],
                                        })
                                      }
                                    >
                                      <option value="basic">Básico</option>
                                      <option value="conversational">Conversacional</option>
                                      <option value="professional">Profesional</option>
                                      <option value="native">Nativo</option>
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
                          Confirmar y guardar perfil
                        </button>
                        <button type="button" onClick={() => goTo(0)} disabled={busy}>
                          Subir otro CV
                        </button>
                      </div>
                    </form>
                  </>
                )}
              </section>

              <section className="panel" hidden={step !== 2 || !profile}>
                {profile && (
                  <>
                    <p className="step-kicker">Paso 3 · Solo lo que el CV no sabe</p>
                    <h2 ref={step === 2 ? headingRef : undefined} tabIndex={-1}>¿Qué estás buscando?</h2>
                    <p>
                      Estas preferencias vienen de ti, no del CV. Puedes cambiarlas más adelante.
                    </p>
                    <form key={preferences ? JSON.stringify(preferences) : "step3-prefs"} onSubmit={savePreferences}>
                      <div className="field">
                        <label htmlFor="desired-roles">Roles objetivo</label>
                        <input
                          id="desired-roles"
                          name="desired_roles"
                          defaultValue={preferences?.desired_roles.join(", ") || profile.headline || ""}
                        />
                      </div>
                      <div className="field-grid">
                        <div className="field">
                          <label htmlFor="countries">Países</label>
                          <input id="countries" name="countries" defaultValue={preferences?.countries.join(", ") ?? ""} />
                        </div>
                        <div className="field">
                          <label htmlFor="cities">Ciudades</label>
                          <input
                            id="cities"
                            name="cities"
                            defaultValue={preferences?.cities.join(", ") || profile.location || ""}
                          />
                        </div>
                        <div className="field">
                          <label htmlFor="minimum-salary">Salario mínimo opcional</label>
                          <input
                            id="minimum-salary"
                            name="minimum_salary"
                            type="number"
                            min="0"
                            defaultValue={preferences?.minimum_salary ?? ""}
                          />
                        </div>
                        <div className="field">
                          <label htmlFor="currency">Moneda</label>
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
                        <legend>Modalidad</legend>
                        <div className="checks">
                          <label>
                            <input
                              type="checkbox"
                              name="workplace_modes"
                              value="remote"
                              defaultChecked={preferences?.workplace_modes.includes("remote") ?? false}
                            />{" "}
                            Remoto
                          </label>
                          <label>
                            <input
                              type="checkbox"
                              name="workplace_modes"
                              value="hybrid"
                              defaultChecked={preferences?.workplace_modes.includes("hybrid") ?? false}
                            />{" "}
                            Híbrido
                          </label>
                          <label>
                            <input
                              type="checkbox"
                              name="workplace_modes"
                              value="onsite"
                              defaultChecked={preferences?.workplace_modes.includes("onsite") ?? false}
                            />{" "}
                            Presencial
                          </label>
                        </div>
                      </fieldset>
                      <div className="field">
                        <label htmlFor="excluded-employers">Empresas que no quieres ver</label>
                        <input
                          id="excluded-employers"
                          name="excluded_employers"
                          defaultValue={preferences?.excluded_employers.join(", ") ?? ""}
                        />
                      </div>
                      <button className="primary" type="submit" disabled={busy}>Terminar configuración</button>
                    </form>
                  </>
                )}
              </section>
            </>
          )}

          {system && !storageLocked && !setupActive && profile && (
            <>
              <section className="panel" aria-labelledby="dashboard-title">
                <p className="step-kicker">Dashboard</p>
                <h2 id="dashboard-title">Hola, {profile.name.split(" ")[0]}. ¿Qué sigue?</h2>
                <p>
                  JOBN reúne aquí lo importante para que avances sin volver a recorrer el onboarding.
                </p>

                <div className="item-list">
                  <article className="item">
                    <h3>Empleos abiertos</h3>
                    <p><strong>{dashboardJobs.length}</strong> guardados y verificados localmente.</p>
                  </article>
                  <article className="item">
                    <h3>Coincidencias</h3>
                    <p><strong>{dashboardMatches.length}</strong> análisis disponibles.</p>
                  </article>
                  <article className="item">
                    <h3>Documentos aprobados</h3>
                    <p><strong>{approvedDocuments.length}</strong> listos para una candidatura.</p>
                  </article>
                  <article className="item">
                    <h3>Candidaturas activas</h3>
                    <p><strong>{activeApplications.length}</strong> en preparación o revisión.</p>
                  </article>
                </div>

                {(staleDocuments.length > 0 || staleApplications.length > 0) && (
                  <div className="error-banner" role="status">
                    <strong>Hay elementos que necesitan revisión.</strong>{" "}
                    {staleDocuments.length} documento(s) y {staleApplications.length} candidatura(s)
                    quedaron desactualizados por cambios en sus fuentes.
                  </div>
                )}

                <article className="item">
                  <p className="step-kicker">Siguiente mejor acción</p>
                  <h3>{nextAction.label}</h3>
                  <p>{nextAction.description}</p>
                  <Link className="primary" href={nextAction.href}>Continuar</Link>
                </article>

                <h3>Mejores coincidencias</h3>
                {topMatches.length === 0 ? (
                  <p className="empty">Aún no hay coincidencias calculadas.</p>
                ) : (
                  <div className="item-list">
                    {topMatches.map((match) => (
                      <article className="item" key={match.id}>
                        <h4>{match.title}</h4>
                        <p>{match.company}</p>
                        <p>
                          <strong>{match.score.toFixed(1)} / 100</strong> · evidencia{" "}
                          {match.evidence_coverage.toFixed(0)}% ·{" "}
                          {match.eligibility_state === "eligible"
                            ? "Elegible"
                            : match.eligibility_state === "blocked"
                              ? "No elegible por una restricción"
                              : "Requiere revisión"}
                        </p>
                        <div className="button-row">
                          <Link href="/matches">Ver análisis</Link>
                          <Link
                            href={`/documents?profile_id=${encodeURIComponent(profile.id)}&job_id=${encodeURIComponent(match.job_id)}&match_id=${encodeURIComponent(match.id)}`}
                          >
                            Preparar documentos
                          </Link>
                        </div>
                      </article>
                    ))}
                  </div>
                )}

                <div className="button-row">
                  <Link href="/jobs">Empleos</Link>
                  <Link href="/matches">Coincidencias</Link>
                  <Link href="/documents">Documentos</Link>
                  <Link href="/applications">Candidaturas</Link>
                </div>
              </section>

              <details className="panel" id="profile">
                <summary><strong>Perfil, datos personales y preferencias</strong></summary>
                <p className="step-kicker">Perfil local listo</p>
                <h2>Tu información profesional</h2>
                <p>
                  JOBN usa este perfil confirmado para matching y documentos. Puedes corregirlo cuando lo necesites.
                </p>

                <form key={profile.updated_at ?? profile.id} onSubmit={saveExistingProfile}>
                <div className="field-grid">
                  <div className="field">
                    <label htmlFor="profile-name">Nombre</label>
                    <input id="profile-name" name="name" required defaultValue={profile.name} />
                  </div>
                  <div className="field">
                    <label htmlFor="profile-email">Correo</label>
                    <input id="profile-email" name="email" type="email" required defaultValue={profile.email} />
                  </div>
                  <div className="field">
                    <label htmlFor="profile-phone">Teléfono</label>
                    <input id="profile-phone" name="phone" defaultValue={profile.phone ?? ""} />
                  </div>
                  <div className="field">
                    <label htmlFor="profile-location">Ubicación</label>
                    <input id="profile-location" name="location" defaultValue={profile.location ?? ""} />
                  </div>
                </div>
                <div className="field">
                  <label htmlFor="profile-headline">Titular profesional</label>
                  <input id="profile-headline" name="headline" defaultValue={profile.headline ?? ""} />
                </div>
                <div className="field">
                  <label htmlFor="profile-summary">Resumen</label>
                  <textarea id="profile-summary" name="summary" rows={4} defaultValue={profile.summary ?? ""} />
                </div>
                <div className="field">
                  <label htmlFor="profile-technical-skills">Habilidades técnicas · una por línea</label>
                  <textarea
                    id="profile-technical-skills"
                    name="technical_skills"
                    rows={6}
                    defaultValue={profile.technical_skills.join("\n")}
                  />
                </div>
                <div className="field">
                  <label htmlFor="profile-nontechnical-skills">Otras habilidades · una por línea</label>
                  <textarea
                    id="profile-nontechnical-skills"
                    name="nontechnical_skills"
                    rows={4}
                    defaultValue={profile.nontechnical_skills.join("\n")}
                  />
                </div>
                <div className="field">
                  <label htmlFor="profile-professional-links">Enlaces profesionales</label>
                  <textarea
                    id="profile-professional-links"
                    name="professional_links"
                    rows={3}
                    defaultValue={profile.professional_links.join("\n")}
                  />
                </div>
                <button className="primary" type="submit" disabled={busy}>Guardar cambios</button>
              </form>

              <section aria-labelledby="profile-preferences-heading">
                <h3 id="profile-preferences-heading">Preferencias laborales</h3>
                <p>
                  Ajusta los roles, ubicación, modalidad o salario mínimo que buscas. Al guardar, JOBN recalculará
                  tus coincidencias y revisará la vigencia de tus candidaturas.
                </p>
                <form
                  key={preferences ? JSON.stringify(preferences) : "profile-prefs-loading"}
                  onSubmit={saveExistingPreferences}
                >
                  <div className="field">
                    <label htmlFor="pref-desired-roles">Roles objetivo</label>
                    <input
                      id="pref-desired-roles"
                      name="desired_roles"
                      defaultValue={preferences?.desired_roles.join(", ") ?? ""}
                    />
                  </div>
                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="pref-countries">Países</label>
                      <input
                        id="pref-countries"
                        name="countries"
                        defaultValue={preferences?.countries.join(", ") ?? ""}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="pref-cities">Ciudades</label>
                      <input
                        id="pref-cities"
                        name="cities"
                        defaultValue={preferences?.cities.join(", ") ?? ""}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="pref-minimum-salary">Salario mínimo opcional</label>
                      <input
                        id="pref-minimum-salary"
                        name="minimum_salary"
                        type="number"
                        min="0"
                        defaultValue={preferences?.minimum_salary ?? ""}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="pref-currency">Moneda</label>
                      <input
                        id="pref-currency"
                        name="currency"
                        maxLength={3}
                        placeholder="EUR"
                        defaultValue={preferences?.currency ?? ""}
                      />
                    </div>
                  </div>
                  <fieldset>
                    <legend>Modalidad</legend>
                    <div className="checks">
                      <label>
                        <input
                          type="checkbox"
                          name="workplace_modes"
                          value="remote"
                          defaultChecked={preferences?.workplace_modes.includes("remote") ?? false}
                        />{" "}
                        Remoto
                      </label>
                      <label>
                        <input
                          type="checkbox"
                          name="workplace_modes"
                          value="hybrid"
                          defaultChecked={preferences?.workplace_modes.includes("hybrid") ?? false}
                        />{" "}
                        Híbrido
                      </label>
                      <label>
                        <input
                          type="checkbox"
                          name="workplace_modes"
                          value="onsite"
                          defaultChecked={preferences?.workplace_modes.includes("onsite") ?? false}
                        />{" "}
                        Presencial
                      </label>
                    </div>
                  </fieldset>
                  <div className="field">
                    <label htmlFor="pref-excluded-employers">Empresas que no quieres ver</label>
                    <input
                      id="pref-excluded-employers"
                      name="excluded_employers"
                      defaultValue={preferences?.excluded_employers.join(", ") ?? ""}
                    />
                  </div>
                  <button className="primary" type="submit" disabled={busy}>Guardar preferencias</button>
                </form>
              </section>

              <div className="item-list">
                <article className="item">
                  <h3>Experiencia guardada</h3>
                  <p>{profile.work_experience.length} puesto(s) estructurado(s) disponibles para matching y documentos.</p>
                </article>
                <article className="item">
                  <h3>Currículums</h3>
                  <p>{resumes.length} archivo(s) cifrado(s) guardados.</p>
                </article>
              </div>

              <form onSubmit={importAdditionalResume}>
                <div className="file-field">
                  <label htmlFor="additional-resume">Añadir otro CV</label>
                  <input
                    id="additional-resume"
                    name="document"
                    type="file"
                    required
                    accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                  />
                </div>
                <button type="submit" disabled={busy}>Guardar CV adicional</button>
              </form>

              <div className="button-row">
                <button type="button" onClick={() => void exportProfile()} disabled={busy}>Exportar mis datos</button>
                <button className="danger-subtle" type="button" onClick={() => void deleteProfile()} disabled={busy}>
                  Eliminar perfil
                </button>
              </div>
              </details>
            </>
          )}
        </div>
      </main>
    </>
  );
}
