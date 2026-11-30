"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import Link from "next/link";

import { bootstrapLocalSession, localFetch } from "./_lib/local-api";
const steps = ["Perfil", "Currículum", "Hechos", "Preferencias y privacidad"];

type Profile = {
  id: string;
  name: string;
  email: string;
  phone?: string | null;
  location?: string | null;
  headline?: string | null;
  summary?: string | null;
  technical_skills: string[];
  nontechnical_skills: string[];
};
type Resume = { id: string; file_name: string; extracted_text: string; extractable: boolean; is_active: boolean };
type Fact = {
  id: string;
  fact_type: string;
  value: Record<string, unknown>;
  source_excerpt?: string | null;
  source_locator?: string | null;
  extraction_method: string;
  review_state: "pending" | "confirmed" | "rejected";
};
type Preferences = {
  desired_roles: string[]; industries: string[]; countries: string[]; cities: string[];
  workplace_modes: string[]; employment_types: string[]; working_hours?: string | null;
  experience_level?: string | null; minimum_salary?: number | null; currency?: string | null;
  languages: string[]; availability?: string | null; conventional_jobs: boolean;
  web3_jobs: boolean; freelance: boolean; excluded_employers: string[];
  excluded_industries: string[]; mandatory_requirements: string[];
};
type SystemStatus = {
  storage: { encrypted: boolean; unlocked: boolean };
  ollama: { available: boolean; models: string[] };
  hardware: { ram_available_gib: number; ram_total_gib: number };
  ready: boolean;
  blockers: string[];
};

function messageFrom(value: unknown): string {
  if (typeof value === "object" && value) {
    const data = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof data.error?.message === "string") return data.error.message;
    if (typeof data.detail === "string") return data.detail;
  }
  return "La operación no pudo completarse.";
}

export default function Home() {
  const [token, setToken] = useState("");
  const [system, setSystem] = useState<SystemStatus | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [facts, setFacts] = useState<Fact[]>([]);
  const [preferences, setPreferences] = useState<Preferences | null>(null);
  const [step, setStep] = useState(0);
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
      try { payload = await response.json(); } catch { /* status code is sufficient */ }
      throw new Error(`${messageFrom(payload)} (HTTP ${response.status})`);
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }

  async function refreshProfileData(profileId: string, session = token) {
    const [loadedResumes, loadedFacts, loadedPreferences] = await Promise.all([
      request<Resume[]>(`/api/v1/profiles/${profileId}/resumes`, {}, session),
      request<Fact[]>(`/api/v1/profiles/${profileId}/facts`, {}, session),
      request<Preferences>(`/api/v1/profiles/${profileId}/preferences`, {}, session),
    ]);
    setResumes(loadedResumes);
    setFacts(loadedFacts);
    setPreferences(loadedPreferences);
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
          await refreshProfileData(profiles[0].id, sessionToken);
        }
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Backend local no disponible.");
      }
    })();
    // Bootstrap only; subsequent calls use the in-memory session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function goTo(nextStep: number) {
    setStep(nextStep);
    setNotice("");
    setError("");
    requestAnimationFrame(() => headingRef.current?.focus());
  }

  async function run(action: () => Promise<void>) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Error inesperado."); }
    finally { setBusy(false); }
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const list = (name: string) => String(form.get(name) ?? "").split(",").map((item) => item.trim()).filter(Boolean);
    const payload = {
      name: String(form.get("name") ?? ""), email: String(form.get("email") ?? ""),
      phone: String(form.get("phone") ?? "") || null, location: String(form.get("location") ?? "") || null,
      headline: String(form.get("headline") ?? "") || null, summary: String(form.get("summary") ?? "") || null,
      technical_skills: list("technical_skills"), nontechnical_skills: list("nontechnical_skills"),
    };
    await run(async () => {
      const wasNew = !profile;
      const saved = await request<Profile>(profile ? `/api/v1/profiles/${profile.id}` : "/api/v1/profiles", {
        method: profile ? "PATCH" : "POST", body: JSON.stringify(payload),
      });
      setProfile(saved);
      if (wasNew) goTo(1);
      setNotice("Perfil cifrado guardado localmente.");
    });
  }

  async function importResume(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const form = new FormData(event.currentTarget);
    const file = form.get("document");
    if (!(file instanceof File) || file.size === 0) { setError("Selecciona un PDF o DOCX válido."); return; }
    await run(async () => {
      const body = new FormData(); body.set("document", file);
      await request<Resume>(`/api/v1/profiles/${profile.id}/resumes/import`, { method: "POST", body });
      await refreshProfileData(profile.id);
      setNotice("Currículum validado y almacenado dentro de SQLCipher.");
      event.currentTarget.reset();
    });
  }

  async function extract(resume: Resume, useAi: boolean) {
    if (!profile) return;
    await run(async () => {
      await request<Fact[]>(`/api/v1/resumes/${resume.id}/extract`, { method: "POST", body: JSON.stringify({ use_ai: useAi }) });
      await refreshProfileData(profile.id);
      goTo(2);
      setNotice("Extracción terminada. Revisa cada hecho antes de confirmarlo.");
    });
  }

  async function activateResume(resumeId: string) {
    if (!profile) return;
    await run(async () => {
      await request(`/api/v1/resumes/${resumeId}/activate`, { method: "POST" });
      await refreshProfileData(profile.id); setNotice("Currículum maestro activado.");
    });
  }

  async function deleteResume(resumeId: string) {
    if (!profile || !window.confirm("¿Eliminar este currículum almacenado por JOBN?")) return;
    await run(async () => {
      await request(`/api/v1/resumes/${resumeId}`, { method: "DELETE", headers: { "X-JOBN-Confirm": "delete-resume" } });
      await refreshProfileData(profile.id); setNotice("Currículum eliminado de JOBN.");
    });
  }

  async function createManualFact(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const form = new FormData(event.currentTarget);
    await run(async () => {
      await request(`/api/v1/profiles/${profile.id}/facts`, { method: "POST", body: JSON.stringify({
        fact_type: String(form.get("fact_type")), value: { text: String(form.get("value")) }, source_locator: "manual",
      }) });
      await refreshProfileData(profile.id); setNotice("Hecho añadido como pendiente de revisión.");
      event.currentTarget.reset();
    });
  }

  async function setFactState(factId: string, action: "confirm" | "reject") {
    if (!profile) return;
    await run(async () => {
      await request(`/api/v1/facts/${factId}/${action}`, { method: "POST" });
      await refreshProfileData(profile.id); setNotice(action === "confirm" ? "Hecho confirmado." : "Hecho rechazado.");
    });
  }

  async function editFact(event: FormEvent<HTMLFormElement>, factId: string) {
    event.preventDefault();
    if (!profile) return;
    const form = new FormData(event.currentTarget);
    try {
      const value = JSON.parse(String(form.get("value"))) as Record<string, unknown>;
      await run(async () => {
        await request(`/api/v1/facts/${factId}`, { method: "PATCH", body: JSON.stringify({ value }) });
        await refreshProfileData(profile.id); setNotice("Hecho corregido y devuelto a revisión pendiente.");
      });
    } catch { setError("La corrección debe ser un objeto JSON válido."); }
  }

  async function deleteFact(factId: string) {
    if (!profile || !window.confirm("¿Eliminar este hecho profesional?")) return;
    await run(async () => {
      await request(`/api/v1/facts/${factId}`, { method: "DELETE", headers: { "X-JOBN-Confirm": "delete-fact" } });
      await refreshProfileData(profile.id); setNotice("Hecho eliminado.");
    });
  }

  async function savePreferences(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const form = new FormData(event.currentTarget);
    const list = (name: string) => String(form.get(name) ?? "").split(",").map((item) => item.trim()).filter(Boolean);
    await run(async () => {
      const saved = await request<Preferences>(`/api/v1/profiles/${profile.id}/preferences`, { method: "PUT", body: JSON.stringify({
        desired_roles: list("desired_roles"), industries: list("industries"), countries: list("countries"),
        cities: list("cities"), workplace_modes: form.getAll("workplace_modes"), employment_types: form.getAll("employment_types"),
        working_hours: String(form.get("working_hours") ?? "") || null, experience_level: String(form.get("experience_level") ?? "") || null,
        minimum_salary: form.get("minimum_salary") ? Number(form.get("minimum_salary")) : null,
        currency: String(form.get("currency") ?? "").toUpperCase() || null, languages: list("languages"),
        availability: String(form.get("availability") ?? "") || null, conventional_jobs: form.has("conventional_jobs"),
        web3_jobs: form.has("web3_jobs"), freelance: form.has("freelance"), excluded_employers: list("excluded_employers"),
        excluded_industries: list("excluded_industries"), mandatory_requirements: list("mandatory_requirements"),
      }) });
      setPreferences(saved); setNotice("Preferencias guardadas en el almacenamiento cifrado.");
    });
  }

  async function exportProfile() {
    if (!profile) return;
    await run(async () => {
      const data = await request<Record<string, unknown>>(`/api/v1/profiles/${profile.id}/export`);
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const link = document.createElement("a"); link.href = url; link.download = "jobn-profile-export.json"; link.click();
      URL.revokeObjectURL(url); setNotice("Exportación en texto plano descargada. Guárdala con cuidado.");
    });
  }

  async function deleteProfile() {
    if (!profile || !window.confirm("¿Eliminar definitivamente el perfil y todos sus datos?")) return;
    await run(async () => {
      await request(`/api/v1/profiles/${profile.id}`, { method: "DELETE", headers: { "X-JOBN-Confirm": "delete-profile" } });
      setProfile(null); setResumes([]); setFacts([]); setPreferences(null); goTo(0); setNotice("Perfil y datos asociados eliminados.");
    });
  }

  async function toggleStorage() {
    const isUnlocked = system?.storage.unlocked ?? false;
    await run(async () => {
      const state = await request<{ unlocked: boolean }>(`/api/v1/storage/${isUnlocked ? "lock" : "unlock"}`, { method: "POST" });
      if (!state.unlocked) {
        setSystem((current) => current ? { ...current, storage: { ...current.storage, unlocked: false } } : current);
        setProfile(null); setResumes([]); setFacts([]); setPreferences(null); goTo(0);
      } else {
        const refreshedStatus = await request<SystemStatus>("/api/status");
        setSystem(refreshedStatus);
        const profiles = await request<Profile[]>("/api/v1/profiles");
        if (profiles[0]) { setProfile(profiles[0]); await refreshProfileData(profiles[0].id); }
      }
      setNotice(state.unlocked ? "Almacenamiento desbloqueado." : "Almacenamiento bloqueado.");
    });
  }

  return <>
    <a className="skip-link" href="#main-heading">Saltar al contenido</a>
    <header className="site-header"><Link className="brand" href="/"><span className="brand-mark" aria-hidden="true">J</span> JOBN</Link><nav aria-label="Principal"><Link href="/jobs">Empleos</Link><Link href="/matches">Coincidencias</Link></nav><div className="privacy-pill"><span aria-hidden="true">●</span> Local y cifrado</div></header>
    <main className="shell">
      <aside className="system-card" aria-labelledby="system-title">
        <div><p className="eyebrow">AI Career Agent</p><h1 id="main-heading" tabIndex={-1}>Tu carrera, bajo tu control.</h1><p className="lede">Crea una fuente profesional verificable. Tus datos permanecen en este equipo.</p></div>
        <section><h2 id="system-title">Estado local</h2>{!system && !error && <progress aria-label="Conectando con el backend local" />}{system && <><dl className="status-list">
          <div><dt>Backend</dt><dd data-state="ok">Disponible</dd></div>
          <div><dt>SQLCipher</dt><dd data-state={system.storage.unlocked ? "ok" : "warn"}>{system.storage.unlocked ? "Desbloqueado" : "Bloqueado"}</dd></div>
          <div><dt>Ollama</dt><dd data-state={system.ollama.available ? "ok" : "warn"}>{system.ollama.available ? "Disponible" : "No disponible"}</dd></div>
          <div><dt>RAM libre</dt><dd>{system.hardware.ram_available_gib} / {system.hardware.ram_total_gib} GiB</dd></div>
        </dl><button type="button" onClick={() => void toggleStorage()} disabled={busy}>{system.storage.unlocked ? "Bloquear SQLCipher" : "Desbloquear SQLCipher"}</button></>}</section>
        <p className="privacy-note"><strong>Privacidad por diseño.</strong> No se envía información profesional a servicios de IA comerciales.</p>
      </aside>
      <div className="workspace">
        <nav aria-label="Progreso de configuración"><ol className="steps" role="list">{steps.map((label, index) => <li key={label} className={index === step ? "active" : index < step ? "done" : ""} aria-current={index === step ? "step" : undefined}><button type="button" onClick={() => goTo(index)} disabled={index > 0 && !profile}><span>{index < step ? "✓" : index + 1}</span>{label}</button></li>)}</ol></nav>
        <label className="progress-label" htmlFor="setup-progress">Configuración: paso {step + 1} de {steps.length}</label><progress id="setup-progress" max={steps.length} value={step + 1} />
        <div className="announcer" role="status" aria-live="polite">{notice}</div>
        {error && <div className="error-banner" role="alert"><strong>No se pudo continuar.</strong> {error}</div>}
        {busy && <progress className="busy-progress" aria-label="Procesando solicitud local" />}

        <section className="panel" hidden={step !== 0}><p className="step-kicker">Paso 1</p><h2 ref={step === 0 ? headingRef : undefined} tabIndex={-1}>Perfil profesional</h2><p>Introduce solo los datos que quieras conservar en tu base cifrada.</p>
          <form key={profile?.id ?? "new-profile"} action="/api/v1/profiles" method="post" aria-labelledby="profile-form-title" onSubmit={saveProfile}><h3 id="profile-form-title">Datos esenciales</h3>
            <div className="field-grid"><div className="field"><label htmlFor="name">Nombre completo <span aria-hidden="true">*</span></label><input id="name" name="name" required maxLength={200} autoComplete="name" defaultValue={profile?.name} /></div><div className="field"><label htmlFor="email">Correo profesional <span aria-hidden="true">*</span></label><input id="email" name="email" type="email" required autoComplete="email" spellCheck={false} defaultValue={profile?.email} /></div><div className="field"><label htmlFor="phone">Teléfono</label><input id="phone" name="phone" type="tel" autoComplete="tel" maxLength={50} defaultValue={profile?.phone ?? ""} /></div><div className="field"><label htmlFor="location">Ubicación</label><input id="location" name="location" autoComplete="address-level2" maxLength={200} defaultValue={profile?.location ?? ""} /></div></div>
            <div className="field"><label htmlFor="headline">Titular profesional</label><input id="headline" name="headline" maxLength={300} defaultValue={profile?.headline ?? ""} /></div><div className="field"><label htmlFor="summary">Resumen</label><textarea id="summary" name="summary" maxLength={10000} rows={5} defaultValue={profile?.summary ?? ""} /></div>
            <div className="field"><label htmlFor="technical_skills">Habilidades técnicas</label><span id="technical-help" className="hint">Separadas por comas.</span><input id="technical_skills" name="technical_skills" aria-describedby="technical-help" defaultValue={profile?.technical_skills.join(", ")} /></div><div className="field"><label htmlFor="nontechnical_skills">Otras habilidades</label><span id="nontechnical-help" className="hint">Separadas por comas.</span><input id="nontechnical_skills" name="nontechnical_skills" aria-describedby="nontechnical-help" defaultValue={profile?.nontechnical_skills.join(", ")} /></div>
            <button className="primary" type="submit" disabled={busy}>{profile ? "Guardar cambios" : "Crear perfil cifrado"}</button></form>
        </section>

        <section className="panel" hidden={step !== 1}><p className="step-kicker">Paso 2</p><h2 ref={step === 1 ? headingRef : undefined} tabIndex={-1}>Currículum maestro</h2><p>Se valida el contenido real del archivo. Límite: 10 MB; formatos PDF y DOCX.</p>
          <form action="/api/v1/resumes/import" method="post" encType="multipart/form-data" aria-labelledby="resume-form-title" onSubmit={importResume}><h3 id="resume-form-title">Importar documento</h3><div className="file-field"><label htmlFor="document">Selecciona tu currículum <span aria-hidden="true">*</span></label><input id="document" name="document" type="file" required accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" /></div><button className="primary" type="submit" disabled={busy}>Importar y cifrar</button></form>
          <div className="item-list">{resumes.map((resume) => <article className="item resume-item" key={resume.id}><div><h3>{resume.file_name}</h3><p>{resume.extractable ? "Texto extraíble" : "Sin texto extraíble"} · {resume.is_active ? "Activo" : "Inactivo"}</p>{resume.extractable && <details><summary>Revisar texto extraído</summary><pre>{resume.extracted_text}</pre></details>}</div><div className="button-row"><button type="button" onClick={() => void extract(resume, false)} disabled={busy || !resume.extractable}>Extraer básico</button><button type="button" onClick={() => void extract(resume, true)} disabled={busy || !resume.extractable}>Extraer con Ollama</button><button type="button" onClick={() => void activateResume(resume.id)} disabled={busy || resume.is_active}>Activar</button><button className="danger-subtle" type="button" onClick={() => void deleteResume(resume.id)} disabled={busy}>Eliminar</button></div></article>)}{resumes.length === 0 && <p className="empty">Aún no hay currículums importados.</p>}</div>
        </section>

        <section className="panel" hidden={step !== 2}><p className="step-kicker">Paso 3</p><h2 ref={step === 2 ? headingRef : undefined} tabIndex={-1}>Hechos profesionales</h2><p>Nada se confirma automáticamente. Comprueba la evidencia antes de aceptar cada dato.</p>
          <form action="/api/v1/facts" method="post" aria-labelledby="manual-fact-title" onSubmit={createManualFact}><h3 id="manual-fact-title">Añadir un hecho manual</h3><div className="field-grid"><div className="field"><label htmlFor="fact_type">Tipo <span aria-hidden="true">*</span></label><input id="fact_type" name="fact_type" required maxLength={100} /></div><div className="field"><label htmlFor="fact_value">Contenido <span aria-hidden="true">*</span></label><input id="fact_value" name="value" required /></div></div><button type="submit" disabled={busy}>Añadir para revisión</button></form>
          <div className="item-list">{facts.map((fact) => <article className="fact" key={fact.id}><header><h3>{fact.fact_type}</h3><span className={`badge ${fact.review_state}`}>{fact.review_state}</span></header>{fact.source_excerpt && <blockquote>“{fact.source_excerpt}”</blockquote>}<p className="meta">Origen: {fact.extraction_method}{fact.source_locator ? ` · ${fact.source_locator}` : ""}</p><form className="fact-edit" action={`/api/v1/facts/${fact.id}`} method="post" onSubmit={(event) => void editFact(event, fact.id)}><label htmlFor={`fact-${fact.id}`}>Valor estructurado (JSON)</label><textarea id={`fact-${fact.id}`} name="value" rows={3} defaultValue={JSON.stringify(fact.value, null, 2)} /><button type="submit" disabled={busy}>Guardar corrección</button></form><div className="button-row"><button type="button" onClick={() => void setFactState(fact.id, "confirm")} disabled={busy}>Confirmar</button><button className="danger-subtle" type="button" onClick={() => void setFactState(fact.id, "reject")} disabled={busy}>Rechazar</button><button className="danger-subtle" type="button" onClick={() => void deleteFact(fact.id)} disabled={busy}>Eliminar</button></div></article>)}{facts.length === 0 && <p className="empty">No hay hechos. Extrae uno desde un currículum o añádelo manualmente.</p>}</div>
        </section>

        <section className="panel" hidden={step !== 3}><p className="step-kicker">Paso 4</p><h2 ref={step === 3 ? headingRef : undefined} tabIndex={-1}>Preferencias y privacidad</h2>
          <form key={profile ? `${profile.id}-${preferences?.desired_roles.join("|")}` : "preferences"} action="/api/v1/preferences" method="post" aria-labelledby="preferences-title" onSubmit={savePreferences}><h3 id="preferences-title">Objetivos de búsqueda</h3><div className="field"><label htmlFor="desired_roles">Roles deseados</label><span id="roles-help" className="hint">Usa comas para separar varios valores.</span><input id="desired_roles" name="desired_roles" aria-describedby="roles-help" defaultValue={preferences?.desired_roles.join(", ")} /></div><div className="field-grid"><div className="field"><label htmlFor="industries">Industrias</label><input id="industries" name="industries" defaultValue={preferences?.industries.join(", ")} /></div><div className="field"><label htmlFor="countries">Países</label><input id="countries" name="countries" autoComplete="country-name" defaultValue={preferences?.countries.join(", ")} /></div><div className="field"><label htmlFor="cities">Ciudades</label><input id="cities" name="cities" defaultValue={preferences?.cities.join(", ")} /></div><div className="field"><label htmlFor="languages">Idiomas de trabajo</label><input id="languages" name="languages" defaultValue={preferences?.languages.join(", ")} /></div><div className="field"><label htmlFor="working_hours">Horario preferido</label><input id="working_hours" name="working_hours" defaultValue={preferences?.working_hours ?? ""} /></div><div className="field"><label htmlFor="experience_level">Nivel de experiencia</label><input id="experience_level" name="experience_level" defaultValue={preferences?.experience_level ?? ""} /></div><div className="field"><label htmlFor="minimum_salary">Salario mínimo opcional</label><input id="minimum_salary" name="minimum_salary" type="number" min="0" inputMode="numeric" defaultValue={preferences?.minimum_salary ?? ""} /></div><div className="field"><label htmlFor="currency">Moneda (3 letras)</label><input id="currency" name="currency" maxLength={3} pattern="[A-Za-z]{3}" autoCapitalize="characters" defaultValue={preferences?.currency ?? ""} /></div><div className="field"><label htmlFor="availability">Disponibilidad</label><input id="availability" name="availability" defaultValue={preferences?.availability ?? ""} /></div></div>
            <fieldset><legend>Modalidad</legend><div className="checks">{[["remote", "Remoto"], ["hybrid", "Híbrido"], ["onsite", "Presencial"]].map(([value, label]) => <label key={value}><input type="checkbox" name="workplace_modes" value={value} defaultChecked={preferences?.workplace_modes.includes(value)} /> {label}</label>)}</div></fieldset><fieldset><legend>Tipo de empleo</legend><div className="checks">{[["full_time", "Jornada completa"], ["part_time", "Media jornada"], ["contract", "Contrato"], ["freelance", "Freelance"], ["internship", "Prácticas"]].map(([value, label]) => <label key={value}><input type="checkbox" name="employment_types" value={value} defaultChecked={preferences?.employment_types.includes(value)} /> {label}</label>)}</div></fieldset><fieldset><legend>Ámbitos</legend><div className="checks"><label><input type="checkbox" name="conventional_jobs" defaultChecked={preferences?.conventional_jobs ?? true} /> Empleo convencional</label><label><input type="checkbox" name="web3_jobs" defaultChecked={preferences?.web3_jobs} /> Web3</label><label><input type="checkbox" name="freelance" defaultChecked={preferences?.freelance} /> Freelance</label></div></fieldset>
            <div className="field"><label htmlFor="excluded_employers">Empleadores excluidos</label><input id="excluded_employers" name="excluded_employers" defaultValue={preferences?.excluded_employers.join(", ")} /></div><div className="field"><label htmlFor="excluded_industries">Industrias excluidas</label><input id="excluded_industries" name="excluded_industries" defaultValue={preferences?.excluded_industries.join(", ")} /></div><div className="field"><label htmlFor="mandatory_requirements">Requisitos obligatorios</label><input id="mandatory_requirements" name="mandatory_requirements" defaultValue={preferences?.mandatory_requirements.join(", ")} /></div><button className="primary" type="submit" disabled={busy}>Guardar preferencias</button></form>
          <section className="privacy-actions" aria-labelledby="privacy-actions-title"><h3 id="privacy-actions-title">Control de tus datos</h3><p>La exportación contiene datos personales en texto plano. Elimínala o cífrala después de usarla.</p><div className="button-row"><button type="button" onClick={() => void exportProfile()} disabled={busy || !profile}>Exportar JSON</button><button type="button" onClick={() => void toggleStorage()} disabled={busy || !system}>{system?.storage.unlocked ? "Bloquear almacenamiento" : "Desbloquear almacenamiento"}</button><button className="danger" type="button" onClick={() => void deleteProfile()} disabled={busy || !profile}>Eliminar perfil</button></div></section>
        </section>
        <div className="wizard-actions"><button type="button" onClick={() => goTo(Math.max(0, step - 1))} disabled={step === 0}>Anterior</button><button className="primary" type="button" onClick={() => goTo(Math.min(steps.length - 1, step + 1))} disabled={!profile || step === steps.length - 1}>Siguiente</button></div>
      </div>
    </main>
  </>;
}
