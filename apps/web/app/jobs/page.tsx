"use client";

import { FormEvent, useEffect, useState } from "react";

import { useI18n } from "../_components/app-preferences-provider";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { formatDisplayRole } from "../_lib/display-format";
import { formatJobDescription } from "../_lib/job-description";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type Job = {
  id: string; title: string; company: string; description?: string | null;
  location?: string | null; country?: string | null; workplace_type: string;
  employment_type?: string | null; compensation_min?: number | null;
  compensation_max?: number | null; currency?: string | null; compensation_text?: string | null;
  public_job_url?: string | null; application_url?: string | null; last_verified: string;
  status: string; provenance_state: string;
};
type Source = {
  id: string;
  label: string;
  source_type: string;
  source_identifier: string;
  enabled: boolean;
  last_sync_at?: string | null;
  last_success_at?: string | null;
  last_error?: string | null;
  sync_interval_minutes?: number;
  last_scheduled_sync_at?: string | null;
  last_scheduled_status?: string | null;
  last_scheduled_error?: string | null;
};
type JobPage = {
  items: Job[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
};
type Providers = {
  superteam_configured: boolean;
  superteam_opt_in: boolean;
  rss_available: boolean;
  atom_available: boolean;
  scheduled_sync_opt_in: boolean;
  scheduled_sync_default_minutes: number;
};
const PAGE_SIZE = 20;

function errorMessage(value: unknown) {
  if (typeof value === "object" && value) {
    const payload = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
  }
  return "La operación no pudo completarse.";
}

function provenanceStateLabel(state: string): string {
  switch (state) {
    case "direct_ats_verified":
      return "ATS directo verificado";
    case "superteam_agent_verified":
      return "Superteam verificado";
    case "firecrawl_web_discovered":
      return "Descubierta en la web";
    case "browser_user_captured":
      return "Capturada en el navegador";
    case "rss_feed_sanitized":
      return "Feed RSS sanitizado";
    case "atom_feed_sanitized":
      return "Feed Atom sanitizado";
    default:
      return state.replaceAll("_", " ");
  }
}

function workplaceTypeLabel(workplaceType: string): string {
  switch (workplaceType) {
    case "remote":
      return "Remoto";
    case "hybrid":
      return "Híbrido";
    case "onsite":
      return "Presencial";
    case "unknown":
      return "No especificada";
    default:
      return workplaceType;
  }
}

function sourceIdentifier(sourceType: string, value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return sourceType === "superteam" ? "live" : "";
  if (sourceType === "rss" || sourceType === "atom" || sourceType === "superteam") {
    return trimmed;
  }

  let parsed: URL | null = null;
  try {
    parsed = new URL(trimmed.includes("://") ? trimmed : `https://${trimmed}`);
  } catch {
    return trimmed.replace(/^\/+|\/+$/g, "");
  }

  const parts = parsed.pathname.split("/").filter(Boolean);
  if (parts.length === 0) return trimmed.replace(/^\/+|\/+$/g, "");

  const identifier = parts[0];
  if (sourceType === "lever" && parsed.hostname.toLowerCase().startsWith("jobs.eu.lever.co")) {
    return `eu:${identifier}`;
  }
  return identifier;
}

export default function JobsPage() {
  const { locale } = useI18n();
  const [token, setToken] = useState("");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [sources, setSources] = useState<Source[]>([]);
  const [selected, setSelected] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [storageStatus, setStorageStatus] = useState<StorageSecurityStatus | null>(null);
  const [unlockError, setUnlockError] = useState("");
  const [providers, setProviders] = useState<Providers | null>(null);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [filters, setFilters] = useState("");
  const [sourceType, setSourceType] = useState("lever");

  async function request<T>(path: string, init: RequestInit = {}, session = token): Promise<T> {
    const headers = new Headers(init.headers);
    if (session) headers.set("X-JOBN-Session", session);
    if (init.body) headers.set("Content-Type", "application/json");
    const response = await localFetch(path, { ...init, headers });
    if (!response.ok) {
      let payload: unknown;
      try { payload = await response.json(); } catch { payload = null; }
      throw new Error(`${errorMessage(payload)} (HTTP ${response.status})`);
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }

  async function load(session = token, query = filters, pageOffset = offset) {
    const params = new URLSearchParams(query.startsWith("?") ? query.slice(1) : query);
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(pageOffset));
    const [loadedJobs, loadedSources, loadedProviders] = await Promise.all([
      request<JobPage>(`/api/v1/jobs?${params}`, {}, session),
      request<Source[]>("/api/v1/job-sources", {}, session),
      request<Providers>("/api/v1/job-providers", {}, session),
    ]);
    setJobs(loadedJobs.items);
    setTotal(loadedJobs.total);
    setHasMore(loadedJobs.has_more);
    setOffset(loadedJobs.offset);
    setSources(loadedSources);
    setProviders(loadedProviders);
    setSelected((current) =>
      current && loadedJobs.items.some((job) => job.id === current.id) ? current : null,
    );
  }

  useEffect(() => {
    void (async () => {
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const nextStatus = await fetchStorageStatus(sessionToken);
        setStorageStatus(nextStatus);
        if (!nextStatus.unlocked) return;
        await load(sessionToken);
      } catch (reason) { setError(reason instanceof Error ? reason.message : "Servicio local no disponible."); }
    })();
    // Initial local session bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Error inesperado."); }
    finally { setBusy(false); }
  }

  async function syncCreatedSource(source: Source) {
    try {
      return await request<{ status: string; fetched?: number; error?: string }>(
        `/api/v1/job-sources/${source.id}/sync`,
        { method: "POST" },
      );
    } catch {
      await new Promise((resolve) => window.setTimeout(resolve, 750));
      return request<{ status: string; fetched?: number; error?: string }>(
        `/api/v1/job-sources/${source.id}/sync`,
        { method: "POST" },
      );
    }
  }

  function addSource(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const selectedType = String(data.get("source_type") ?? "");
    const label = String(data.get("label") ?? "").trim();
    const rawIdentifier = String(data.get("source_identifier") ?? "").trim();
    const identifier = sourceIdentifier(selectedType, rawIdentifier);

    void run(async () => {
      const created = await request<Source>("/api/v1/job-sources", {
        method: "POST",
        body: JSON.stringify({
          source_type: selectedType,
          label,
          source_identifier: identifier,
          enabled: true,
        }),
      });

      form.reset();

      try {
        const synced = await syncCreatedSource(created);
        await load();
        if (synced.status === "success") {
          setNotice(
            `${created.label} añadida · ${synced.fetched ?? 0} empleo(s) verificado(s).`,
          );
        } else {
          setError(
            synced.error
              ? `${created.label} añadida, pero falló la sincronización: ${synced.error}`
              : `${created.label} añadida, pero la fuente respondió con un fallo. Puedes reintentarlo con Sincronizar.`,
          );
        }
      } catch (reason) {
        try {
          await load();
        } catch {
          setSources((current) =>
            current.some((source) => source.id === created.id)
              ? current
              : [...current, created],
          );
        }
        const detail = reason instanceof Error ? ` (${reason.message})` : "";
        setError(
          `${created.label} añadida, pero no se pudo completar la primera sincronización${detail}. Pulsa Sincronizar para reintentarlo.`,
        );
      }
    });
  }

  function syncSource(source: Source) {
    void run(async () => {
      const result = await request<{ status: string; fetched?: number; error?: string }>(
        `/api/v1/job-sources/${source.id}/sync`,
        { method: "POST" },
      );
      await load();
      if (result.status === "success") {
        setNotice(`${source.label}: ${result.fetched ?? 0} empleo(s) verificado(s).`);
      } else {
        setError(
          result.error
            ? `${source.label}: falló la sincronización (${result.error}).`
            : `${source.label}: la sincronización falló; revisa el estado de la fuente.`,
        );
      }
    });
  }

  function toggleSource(source: Source) {
    void run(async () => {
      await request<Source>(`/api/v1/job-sources/${source.id}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled: !source.enabled }),
      });
      await load();
      setNotice(`${source.label} ${source.enabled ? "deshabilitada" : "habilitada"}.`);
    });
  }

  function deleteSource(source: Source) {
    if (!window.confirm(`¿Eliminar la fuente "${source.label}"? Los empleos que no pertenezcan a ninguna otra fuente también se eliminarán.`)) return;
    void run(async () => {
      await request<void>(`/api/v1/job-sources/${source.id}`, { method: "DELETE" });
      await load();
      setNotice(`${source.label} eliminada.`);
    });
  }

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const params = new URLSearchParams();
    for (const name of ["text", "company", "location", "country", "workplace_type", "source", "status"]) {
      const value = String(data.get(name) ?? "").trim();
      if (value) params.set(name, value);
    }
    const query = params.toString();
    setFilters(query);
    setOffset(0);
    void run(async () => { await load(token, query, 0); setNotice("Filtros locales aplicados."); });
  }

  function changePage(nextOffset: number) {
    void run(async () => { await load(token, filters, nextOffset); });
  }

  function updateSchedule(source: Source, minutes: number) {
    if (minutes > 0 && !window.confirm(`¿Activar la sincronización periódica de "${source.label}" cada ${minutes} minutos? JOBN consultará esta fuente solo mientras el almacenamiento esté desbloqueado.`)) return;
    void run(async () => {
      await request<Source>(`/api/v1/job-sources/${source.id}`, {
        method: "PATCH",
        headers: minutes > 0 ? { "X-JOBN-Confirm": "enable-scheduled-sync" } : undefined,
        body: JSON.stringify({ sync_interval_minutes: minutes }),
      });
      await load();
      setNotice(minutes > 0 ? `${source.label}: sincronización periódica cada ${minutes} min.` : `${source.label}: sincronización periódica desactivada.`);
    });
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

  const directSources = sources.filter((source) => source.source_type !== "firecrawl");
  const externalSearchConfigured = sources.some((source) => source.source_type === "firecrawl");

  return (
    <div className="jobs-shell">
      <header className="jobs-intro"><p className="eyebrow">Descubrimiento verificable</p><h1 id="jobs-heading" tabIndex={-1}>Encuentra empleos sin salir de JOBN.</h1><p className="lede">Añade fuentes públicas directas, sincronízalas y conserva cada resultado en tu almacenamiento cifrado local.</p><button className="primary" type="button" onClick={refreshSources} disabled={busy || Boolean(storageStatus && !storageStatus.unlocked) || directSources.filter((source) => source.enabled).length === 0}>Actualizar fuentes habilitadas</button></header>
      <div className="announcer" role="status" aria-live="polite">{notice}</div>
      {error && <div className="error-banner" role="alert"><strong>Error de fuente.</strong> {error}</div>}
      {busy && <progress aria-label="Consultando fuentes" />}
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
              setUnlockError(reason instanceof Error ? reason.message : "No se pudo desbloquear.");
              setBusy(false);
            }
          }}
        />
      ) : (
      <>
      <section className="source-grid" aria-labelledby="sources-title">
        <h2 id="sources-title">Fuentes directas</h2>
        <p>
          Conecta portales públicos de empresas. JOBN consulta directamente el ATS elegido;
          no envía tu CV, perfil ni preferencias.
        </p>

        <form aria-labelledby="add-source-title" onSubmit={addSource}>
          <h3 id="add-source-title">Añadir una fuente</h3>
          <div className="field-grid">
            <div className="field">
              <label htmlFor="source-type">Proveedor</label>
              <select id="source-type" name="source_type" value={sourceType} required onChange={(event) => setSourceType(event.target.value)}>
                <option value="lever">Lever</option>
                <option value="greenhouse">Greenhouse</option>
                <option value="ashby">Ashby</option>
                <option value="rss">RSS</option>
                <option value="atom">Atom</option>
                <option value="superteam">Superteam (Web3, opt-in)</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="source-label">{sourceType === "rss" || sourceType === "atom" || sourceType === "superteam" ? "Nombre de la fuente" : "Empresa"}</label>
              <input
                id="source-label"
                name="label"
                required
                minLength={1}
                maxLength={200}
                placeholder="Ej. BTSE"
              />
            </div>
            <div className="field">
              <label htmlFor="source-identifier">{sourceType === "rss" || sourceType === "atom" ? "URL pública del feed" : sourceType === "superteam" ? "Identificador Superteam" : "URL pública del portal o identificador"}</label>
              <input
                id="source-identifier"
                name="source_identifier"
                required={sourceType !== "superteam"}
                minLength={sourceType === "superteam" ? 0 : 1}
                maxLength={2000}
                autoCorrect="off"
                spellCheck={false}
                aria-describedby="source-identifier-help"
                placeholder={sourceType === "rss" || sourceType === "atom" ? "Ej. https://example.com/jobs.xml" : sourceType === "superteam" ? "live" : "Ej. https://jobs.lever.co/BTSE"}
              />
              <span className="hint" id="source-identifier-help">
                {sourceType === "rss" || sourceType === "atom"
                  ? "Solo se aceptan feeds HTTP/HTTPS públicos. JOBN bloquea destinos locales, privados o de metadatos."
                  : sourceType === "superteam"
                    ? "Superteam es opt-in. Si falta la credencial local, la fuente se mostrará como no configurada."
                    : "Puedes pegar la URL completa. JOBN extrae automáticamente la parte pública necesaria."}
              </span>
            </div>
          </div>
          <button className="primary" type="submit" disabled={busy}>
            Añadir y sincronizar
          </button>
        </form>

        {directSources.length === 0 ? (
          <div className="empty">
            <strong>Aún no hay fuentes.</strong>
            <p>Añade una empresa arriba para obtener empleos reales sin usar terminal.</p>
          </div>
        ) : (
          <ul role="list">
            {directSources.map((source) => (
              <li key={source.id}>
                <div>
                  <strong>{source.label}</strong>{" "}
                  <span className="badge">{source.source_type}</span>
                </div>
                <p>
                  {source.enabled ? "Habilitada" : "Deshabilitada"} ·{" "}
                  Último éxito:{" "}
                  {source.last_success_at
                    ? new Date(source.last_success_at).toLocaleString()
                    : "sin verificar"}
                </p>
                <p className="hint">Portal: {source.source_identifier}</p>
                <p className="hint">
                  Sync periódica: {(source.sync_interval_minutes ?? 0) > 0 ? `cada ${source.sync_interval_minutes} min` : "desactivada"}
                  {source.last_scheduled_sync_at ? ` · Última programada: ${new Date(source.last_scheduled_sync_at).toLocaleString()}` : ""}
                  {source.last_scheduled_status ? ` · ${source.last_scheduled_status}` : ""}
                </p>
                {source.last_error && <p className="source-error">Fallo: {source.last_error}</p>}
                {source.last_scheduled_error && <p className="source-error">Fallo programado: {source.last_scheduled_error}</p>}
                {source.source_type === "superteam" && providers && !providers.superteam_configured && (
                  <p className="source-error">Superteam no está configurado. Añade la credencial local en el entorno; JOBN no simula resultados.</p>
                )}
                <div className="field">
                  <label htmlFor={`schedule-${source.id}`}>Intervalo de sync (opt-in)</label>
                  <select
                    id={`schedule-${source.id}`}
                    value={String(source.sync_interval_minutes ?? 0)}
                    disabled={busy}
                    onChange={(event) => updateSchedule(source, Number(event.target.value))}
                  >
                    <option value="0">Desactivada</option>
                    <option value="60">Cada hora</option>
                    <option value="360">Cada 6 horas</option>
                    <option value="720">Cada 12 horas</option>
                    <option value="1440">Cada 24 horas</option>
                  </select>
                </div>
                <div className="button-row">
                  <button
                    type="button"
                    onClick={() => syncSource(source)}
                    disabled={busy || !source.enabled || source.source_type === "firecrawl"}
                  >
                    Sincronizar
                  </button>
                  <button type="button" onClick={() => toggleSource(source)} disabled={busy}>
                    {source.enabled ? "Deshabilitar" : "Habilitar"}
                  </button>
                  <button type="button" onClick={() => deleteSource(source)} disabled={busy}>
                    Eliminar
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
        <p className="privacy-note">
          <strong>Superteam:</strong> fuente Web3 opt-in.{" "}
          {providers?.superteam_configured
            ? "La credencial local está configurada. JOBN nunca muestra ni registra la clave."
            : "No hay credencial local configurada. Puedes añadir la fuente, pero la sincronización informará que no está disponible."}
        </p>
        <p className="privacy-note">
          <strong>RSS/Atom:</strong>{" "}
          {locale === "en"
            ? "JOBN safely reads public feeds, cleans formatting, and blocks unsafe links."
            : "JOBN lee el feed público de forma segura, limpia el formato y bloquea enlaces inseguros."}
        </p>
        <p className="privacy-note">
          <strong>Sync periódica:</strong>{" "}
          {locale === "en"
            ? "Off by default. Runs only if you enable it per source and your local encrypted workspace is unlocked."
            : "Desactivada por defecto. Solo corre si la activas por fuente y tu espacio cifrado local está desbloqueado."}
        </p>
      </section>

      <div className="jobs-tools">
        <search><form action="/api/v1/jobs" method="get" aria-labelledby="filters-title" onSubmit={filter}><h2 id="filters-title">Filtros locales</h2><div className="field-grid"><div className="field"><label htmlFor="job-text">Texto</label><input id="job-text" name="text" type="search" autoCorrect="off" spellCheck={false} /></div><div className="field"><label htmlFor="job-company">Empresa</label><input id="job-company" name="company" /></div><div className="field"><label htmlFor="job-location">Ubicación</label><input id="job-location" name="location" /></div><div className="field"><label htmlFor="job-country">País</label><input id="job-country" name="country" autoComplete="country-name" /></div><div className="field"><label htmlFor="job-workplace">Modalidad</label><select id="job-workplace" name="workplace_type"><option value="">Todas</option><option value="remote">Remoto</option><option value="hybrid">Híbrido</option><option value="onsite">Presencial</option></select></div><div className="field"><label htmlFor="job-source">Fuente</label><select id="job-source" name="source"><option value="">Todas</option><option value="greenhouse">Greenhouse</option><option value="lever">Lever</option><option value="ashby">Ashby</option><option value="rss">RSS</option><option value="atom">Atom</option><option value="superteam">Superteam</option><option value="firecrawl">Firecrawl</option></select></div><div className="field"><label htmlFor="job-status">Estado</label><select id="job-status" name="status"><option value="open">Abierto</option><option value="closed">Cerrado</option><option value="">Todos</option></select></div></div><button type="submit" disabled={busy}>Aplicar filtros</button></form></search>
        <form action="/api/v1/jobs/discover/firecrawl" method="post" aria-labelledby="firecrawl-title" onSubmit={firecrawl}><h2 id="firecrawl-title">Búsqueda web opcional</h2>{externalSearchConfigured && <p className="hint">La búsqueda externa ya se ha usado en este espacio local; sus resultados permanecen cifrados.</p>}<p id="firecrawl-warning" className="external-warning"><strong>Firecrawl es externo y opcional.</strong> Solo si confirmas esta búsqueda, los términos, ubicación y preferencia remota saldrán de este dispositivo. JOBN no envía tu perfil, CV, skills ni historial.</p><div className="field"><label htmlFor="external-query">Términos públicos <span aria-hidden="true">*</span></label><input id="external-query" name="query" required minLength={2} maxLength={300} aria-describedby="firecrawl-warning" /></div><div className="field-grid"><div className="field"><label htmlFor="external-location">Ubicación pública</label><input id="external-location" name="location" maxLength={150} /></div><div className="field"><label htmlFor="external-remote">Modalidad</label><select id="external-remote" name="remote"><option value="any">Cualquiera</option><option value="true">Remoto</option><option value="false">Presencial</option></select></div></div><button className="primary" type="submit" disabled={busy}>Confirmar búsqueda externa</button></form>
      </div>

      <section aria-labelledby="results-title"><h2 id="results-title">Resultados ({total})</h2>{jobs.length === 0 ? <p className="empty">No hay empleos para estos filtros. Los fallos se muestran arriba.</p> : <ul className="job-grid" role="list">{jobs.map((job) => <li key={job.id}><article className="job-card"><header><span className="badge">{provenanceStateLabel(job.provenance_state)}</span><h3>{formatDisplayRole(job.title)}</h3><p>{job.company}</p></header><dl><div><dt>Ubicación</dt><dd>{[job.location, job.country].filter(Boolean).join(", ") || "No indicada"}</dd></div><div><dt>Modalidad</dt><dd>{workplaceTypeLabel(job.workplace_type)}</dd></div><div><dt>Verificado</dt><dd>{new Date(job.last_verified).toLocaleString()}</dd></div></dl><button type="button" onClick={() => setSelected(job)}>Inspeccionar <span className="visually-hidden">{formatDisplayRole(job.title)} en {job.company}</span></button></article></li>)}</ul>}
        <div className="button-row" role="navigation" aria-label="Paginación de empleos">
          <button type="button" onClick={() => changePage(Math.max(0, offset - PAGE_SIZE))} disabled={busy || offset === 0}>Anterior</button>
          <p className="hint">
            {locale === "en"
              ? `Showing ${jobs.length ? offset + 1 : 0}–${offset + jobs.length} of ${total}`
              : `Mostrando ${jobs.length ? offset + 1 : 0}–${offset + jobs.length} de ${total}`}
          </p>
          <button type="button" onClick={() => changePage(offset + PAGE_SIZE)} disabled={busy || !hasMore}>Siguiente</button>
        </div>
      </section>

      {selected && (() => {
        const descriptionParagraphs = formatJobDescription(selected.description);
        return (
          <aside className="job-detail" aria-labelledby="job-detail-title">
            <button type="button" onClick={() => setSelected(null)}>Cerrar detalle</button>
            <h2 id="job-detail-title">{formatDisplayRole(selected.title)}</h2>
            <p className="lede">{selected.company} · {[selected.location, selected.country].filter(Boolean).join(", ") || "Ubicación no indicada"}</p>
            {descriptionParagraphs.length > 0 ? (
              descriptionParagraphs.map((paragraph, index) => <p key={index}>{paragraph}</p>)
            ) : (
              <p>La fuente no proporcionó descripción.</p>
            )}
            {(selected.compensation_text || selected.compensation_min || selected.compensation_max) && <p><strong>Compensación:</strong> {selected.compensation_text || `${selected.compensation_min ?? "?"}–${selected.compensation_max ?? "?"} ${selected.currency ?? ""}`}</p>}
            <div className="button-row">{selected.public_job_url && <a className="button-link" href={selected.public_job_url} target="_blank" rel="noreferrer">Abrir publicación original</a>}{selected.application_url && <a className="button-link primary" href={selected.application_url} target="_blank" rel="noreferrer">Abrir solicitud</a>}</div>
          </aside>
        );
      })()}
      </>
      )}
    </div>
  );
}
