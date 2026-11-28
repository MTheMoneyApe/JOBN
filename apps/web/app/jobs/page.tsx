"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";

const API = "http://127.0.0.1:8000";

type Job = {
  id: string; title: string; company: string; description?: string | null;
  location?: string | null; country?: string | null; workplace_type: string;
  employment_type?: string | null; compensation_min?: number | null;
  compensation_max?: number | null; currency?: string | null; compensation_text?: string | null;
  public_job_url?: string | null; application_url?: string | null; last_verified: string;
  status: string; provenance_state: string;
};
type Source = { id: string; label: string; source_type: string; enabled: boolean; last_sync_at?: string | null; last_success_at?: string | null; last_error?: string | null };

function errorMessage(value: unknown) {
  if (typeof value === "object" && value) {
    const payload = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
  }
  return "La operación no pudo completarse.";
}

export default function JobsPage() {
  const [token, setToken] = useState("");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [sources, setSources] = useState<Source[]>([]);
  const [selected, setSelected] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function request<T>(path: string, init: RequestInit = {}, session = token): Promise<T> {
    const headers = new Headers(init.headers);
    if (session) headers.set("X-JOBN-Session", session);
    if (init.body) headers.set("Content-Type", "application/json");
    const response = await fetch(`${API}${path}`, { ...init, headers });
    if (!response.ok) {
      let payload: unknown;
      try { payload = await response.json(); } catch { payload = null; }
      throw new Error(`${errorMessage(payload)} (HTTP ${response.status})`);
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }

  async function load(session = token, query = "") {
    const [loadedJobs, loadedSources] = await Promise.all([
      request<Job[]>(`/api/v1/jobs${query}`, {}, session),
      request<Source[]>("/api/v1/job-sources", {}, session),
    ]);
    setJobs(loadedJobs); setSources(loadedSources);
  }

  useEffect(() => {
    void (async () => {
      try {
        const response = await fetch(`${API}/api/session`);
        if (!response.ok) throw new Error(`Backend local no disponible (HTTP ${response.status}).`);
        const session = await response.json() as { token: string };
        setToken(session.token); await load(session.token);
      } catch (reason) { setError(reason instanceof Error ? reason.message : "Backend local no disponible."); }
    })();
    // Initial local session bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Error inesperado."); }
    finally { setBusy(false); }
  }

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const params = new URLSearchParams();
    for (const name of ["text", "company", "location", "country", "workplace_type", "source", "status"]) {
      const value = String(data.get(name) ?? "").trim();
      if (value) params.set(name, value);
    }
    void run(async () => { await load(token, params.size ? `?${params}` : ""); setNotice("Filtros locales aplicados."); });
  }

  function refreshSources() {
    void run(async () => {
      const result = await request<{ sources: Array<{ status: string }> }>("/api/v1/jobs/discover", { method: "POST" });
      await load();
      const failures = result.sources.filter((item) => item.status === "failed").length;
      setNotice(failures ? `Sincronización terminada con ${failures} fuente(s) fallida(s).` : "Fuentes sincronizadas.");
    });
  }

  function firecrawl(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void run(async () => {
      await request("/api/v1/jobs/discover/firecrawl", {
        method: "POST",
        headers: { "X-JOBN-Confirm": "external-search" },
        body: JSON.stringify({
          query: String(data.get("query")), location: String(data.get("location") ?? "") || null,
          remote: data.get("remote") === "any" ? null : data.get("remote") === "true",
          limit: 10,
        }),
      });
      await load(); setNotice("Búsqueda web externa terminada y resultados guardados cifrados.");
    });
  }

  return <>
    <a className="skip-link" href="#jobs-heading">Saltar a empleos</a>
    <header className="site-header"><Link className="brand" href="/"><span className="brand-mark" aria-hidden="true">J</span> JOBN</Link><nav aria-label="Principal"><Link aria-current="page" href="/jobs">Empleos</Link><Link href="/matches">Coincidencias</Link><Link href="/">Perfil</Link></nav><div className="privacy-pill"><span aria-hidden="true">●</span> SQLCipher local</div></header>
    <main className="jobs-shell">
      <header className="jobs-intro"><p className="eyebrow">Descubrimiento verificable</p><h1 id="jobs-heading" tabIndex={-1}>Empleos reales, evidencia clara.</h1><p className="lede">Consulta fuentes públicas configuradas y conserva cada resultado en el almacenamiento cifrado local.</p><button className="primary" type="button" onClick={refreshSources} disabled={busy}>Actualizar fuentes directas</button></header>
      <div className="announcer" role="status" aria-live="polite">{notice}</div>
      {error && <div className="error-banner" role="alert"><strong>Error de fuente.</strong> {error}</div>}
      {busy && <progress aria-label="Consultando fuentes" />}

      <section className="source-grid" aria-labelledby="sources-title"><h2 id="sources-title">Estado de fuentes</h2>{sources.length === 0 ? <p className="empty">No hay fuentes configuradas.</p> : <ul role="list">{sources.map((source) => <li key={source.id}><strong>{source.label}</strong><span className="badge">{source.source_type}</span><p>{source.enabled ? "Habilitada" : "Deshabilitada"} · Último éxito: {source.last_success_at ? new Date(source.last_success_at).toLocaleString() : "sin verificar"}</p>{source.last_error && <p className="source-error">Fallo: {source.last_error}</p>}</li>)}</ul>}</section>

      <div className="jobs-tools">
        <search><form action="/api/v1/jobs" method="get" aria-labelledby="filters-title" onSubmit={filter}><h2 id="filters-title">Filtros locales</h2><div className="field-grid"><div className="field"><label htmlFor="job-text">Texto</label><input id="job-text" name="text" type="search" autoCorrect="off" spellCheck={false} /></div><div className="field"><label htmlFor="job-company">Empresa</label><input id="job-company" name="company" /></div><div className="field"><label htmlFor="job-location">Ubicación</label><input id="job-location" name="location" /></div><div className="field"><label htmlFor="job-country">País</label><input id="job-country" name="country" autoComplete="country-name" /></div><div className="field"><label htmlFor="job-workplace">Modalidad</label><select id="job-workplace" name="workplace_type"><option value="">Todas</option><option value="remote">Remoto</option><option value="hybrid">Híbrido</option><option value="onsite">Presencial</option></select></div><div className="field"><label htmlFor="job-source">Fuente</label><select id="job-source" name="source"><option value="">Todas</option><option value="greenhouse">Greenhouse</option><option value="lever">Lever</option><option value="ashby">Ashby</option><option value="superteam">Superteam</option><option value="firecrawl">Firecrawl</option></select></div><div className="field"><label htmlFor="job-status">Estado</label><select id="job-status" name="status"><option value="open">Abierto</option><option value="closed">Cerrado</option><option value="">Todos</option></select></div></div><button type="submit" disabled={busy}>Aplicar filtros</button></form></search>
        <form action="/api/v1/jobs/discover/firecrawl" method="post" aria-labelledby="firecrawl-title" onSubmit={firecrawl}><h2 id="firecrawl-title">Buscar con Firecrawl</h2><p id="firecrawl-warning" className="external-warning"><strong>Búsqueda externa:</strong> los términos, ubicación y preferencia remota saldrán de este dispositivo. JOBN no envía tu perfil ni tu CV.</p><div className="field"><label htmlFor="external-query">Términos públicos <span aria-hidden="true">*</span></label><input id="external-query" name="query" required minLength={2} maxLength={300} aria-describedby="firecrawl-warning" /></div><div className="field-grid"><div className="field"><label htmlFor="external-location">Ubicación pública</label><input id="external-location" name="location" maxLength={150} /></div><div className="field"><label htmlFor="external-remote">Modalidad</label><select id="external-remote" name="remote"><option value="any">Cualquiera</option><option value="true">Remoto</option><option value="false">Presencial</option></select></div></div><button className="primary" type="submit" disabled={busy}>Confirmar búsqueda externa</button></form>
      </div>

      <section aria-labelledby="results-title"><h2 id="results-title">Resultados ({jobs.length})</h2>{jobs.length === 0 ? <p className="empty">No hay empleos para estos filtros. Los fallos se muestran arriba.</p> : <ul className="job-grid" role="list">{jobs.map((job) => <li key={job.id}><article className="job-card"><header><span className="badge">{job.provenance_state.replaceAll("_", " ")}</span><h3>{job.title}</h3><p>{job.company}</p></header><dl><div><dt>Ubicación</dt><dd>{[job.location, job.country].filter(Boolean).join(", ") || "No indicada"}</dd></div><div><dt>Modalidad</dt><dd>{job.workplace_type}</dd></div><div><dt>Verificado</dt><dd>{new Date(job.last_verified).toLocaleString()}</dd></div></dl><button type="button" onClick={() => setSelected(job)}>Inspeccionar <span className="visually-hidden">{job.title} en {job.company}</span></button></article></li>)}</ul>}</section>

      {selected && <aside className="job-detail" aria-labelledby="job-detail-title"><button type="button" onClick={() => setSelected(null)}>Cerrar detalle</button><h2 id="job-detail-title">{selected.title}</h2><p className="lede">{selected.company} · {[selected.location, selected.country].filter(Boolean).join(", ") || "Ubicación no indicada"}</p><p>{selected.description || "La fuente no proporcionó descripción."}</p>{(selected.compensation_text || selected.compensation_min || selected.compensation_max) && <p><strong>Compensación:</strong> {selected.compensation_text || `${selected.compensation_min ?? "?"}–${selected.compensation_max ?? "?"} ${selected.currency ?? ""}`}</p>}<div className="button-row">{selected.public_job_url && <a className="button-link" href={selected.public_job_url} target="_blank" rel="noreferrer">Abrir publicación original</a>}{selected.application_url && <a className="button-link primary" href={selected.application_url} target="_blank" rel="noreferrer">Abrir solicitud</a>}</div></aside>}
    </main>
  </>;
}
