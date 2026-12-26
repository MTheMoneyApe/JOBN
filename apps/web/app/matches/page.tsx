"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useI18n } from "../_components/app-preferences-provider";
import { VoiceBriefingPanel } from "../_components/voice-briefing-panel";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { formatDisplayName, formatDisplayRole } from "../_lib/display-format";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type Profile = { id: string; name: string };
type MatchingStatus = {
  mode: "deterministic" | "local_embedding";
  semantic_available: boolean;
  model?: string;
};
type Constraint = { state: "PASS" | "FAIL" | "UNKNOWN"; evidence?: string | null };
type Recommendations = {
  strengths: string[];
  gaps: string[];
  blockers: string[];
  next_steps: string[];
  honesty: string;
  disclaimer: string;
};
type Match = {
  id: string;
  job_id: string;
  title: string;
  company: string;
  score: number;
  semantic_score?: number | null;
  skills_score?: number | null;
  experience_score?: number | null;
  preferences_score?: number | null;
  evidence_coverage: number;
  eligibility_state: string;
  provenance_state: string;
  public_job_url?: string | null;
  hard_constraints_json: string;
  matched_skills_json: string;
  skill_gaps_json: string;
  unknowns_json: string;
  stale?: boolean;
  stale_reasons?: string[];
  location?: string | null;
  workplace_type?: string | null;
  recommendations?: Recommendations;
};
type MatchPage = {
  items: Match[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
};
type Overview = {
  stale_count: number;
  new_count: number;
  current_count: number;
  open_job_count: number;
  disclaimer: string;
  honesty: string;
  top_opportunities: {
    items: Array<{
      job_id: string;
      title: string;
      company: string;
      score: number;
      next_steps: string[];
    }>;
    disclaimer: string;
    honesty: string;
  };
};

const PAGE_SIZE = 20;
const DISCLAIMER = "Compatibility score, not a hiring probability or guarantee.";

function messageFrom(value: unknown): string {
  if (typeof value === "object" && value) {
    const payload = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
  }
  return "La operación no pudo completarse.";
}

function parseList(value: string): string[] {
  try {
    const parsed: unknown = JSON.parse(value);
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === "string") : [];
  } catch {
    return [];
  }
}

function parseConstraints(value: string): Array<[string, Constraint]> {
  try {
    const parsed: unknown = JSON.parse(value);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return [];
    return Object.entries(parsed).filter((entry): entry is [string, Constraint] => {
      const constraint = entry[1] as Constraint;
      return typeof constraint === "object" && constraint !== null &&
        ["PASS", "FAIL", "UNKNOWN"].includes(constraint.state);
    });
  } catch {
    return [];
  }
}

function score(value?: number | null): string {
  return value == null ? "Sin evidencia" : `${value.toFixed(1)} / 100`;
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

function unknownComponentLabel(key: string): string {
  switch (key) {
    case "semantic":
      return "Relevancia semántica";
    case "skills":
      return "Skills";
    case "experience":
      return "Experiencia";
    case "preferences":
      return "Preferencias";
    default:
      return key.replaceAll("_", " ");
  }
}

export default function MatchesPage() {
  const { locale, t } = useI18n();
  const [token, setToken] = useState("");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [status, setStatus] = useState<MatchingStatus | null>(null);
  const [matches, setMatches] = useState<Match[]>([]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [busy, setBusy] = useState(true);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [storageStatus, setStorageStatus] = useState<StorageSecurityStatus | null>(null);
  const [unlockError, setUnlockError] = useState("");
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [filters, setFilters] = useState("");

  async function request<T>(path: string, init: RequestInit = {}, session = token): Promise<T> {
    const headers = new Headers(init.headers);
    if (session) headers.set("X-JOBN-Session", session);
    const response = await localFetch(path, { ...init, headers });
    if (!response.ok) {
      let payload: unknown = null;
      try { payload = await response.json(); } catch { /* HTTP status remains explicit. */ }
      throw new Error(`${messageFrom(payload)} (HTTP ${response.status})`);
    }
    return response.json() as Promise<T>;
  }

  async function loadMatches(
    profileId: string,
    session = token,
    query = filters,
    pageOffset = offset,
  ): Promise<number> {
    const params = new URLSearchParams(query.startsWith("?") ? query.slice(1) : query);
    if (!params.has("minimum_score") && !params.has("min_score")) params.set("minimum_score", "0");
    if (!params.has("minimum_evidence_coverage")) params.set("minimum_evidence_coverage", "0");
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(pageOffset));
    const [loaded, nextOverview] = await Promise.all([
      request<MatchPage>(`/api/v1/profiles/${profileId}/matches?${params}`, {}, session),
      request<Overview>(`/api/v1/profiles/${profileId}/matches/overview`, {}, session),
    ]);
    setMatches(loaded.items);
    setTotal(loaded.total);
    setHasMore(loaded.has_more);
    setOffset(loaded.offset);
    setOverview(nextOverview);
    return loaded.total;
  }

  useEffect(() => {
    void (async () => {
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const nextStatus = await fetchStorageStatus(sessionToken);
        setStorageStatus(nextStatus);
        if (!nextStatus.unlocked) return;
        const [matchingStatus, profiles] = await Promise.all([
          request<MatchingStatus>("/api/v1/matching/status", {}, sessionToken),
          request<Profile[]>("/api/v1/profiles", {}, sessionToken),
        ]);
        setStatus(matchingStatus);
        if (profiles[0]) {
          setProfile(profiles[0]);
          await loadMatches(profiles[0].id, sessionToken, "", 0);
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

  async function refresh(scope: "all" | "stale_or_new") {
    if (!profile) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const path = scope === "stale_or_new"
        ? `/api/v1/profiles/${profile.id}/matches/recalculate`
        : `/api/v1/profiles/${profile.id}/matches/refresh`;
      await request(path, { method: "POST" });
      const matchCount = await loadMatches(profile.id, token, filters, 0);
      const currentStatus = await request<MatchingStatus>("/api/v1/matching/status");
      setStatus(currentStatus);
      setNotice(
        scope === "stale_or_new"
          ? `Recálculo local completado: ${matchCount} coincidencia(s) visibles.`
          : `Análisis local completado: ${matchCount} coincidencia(s).`,
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo actualizar el análisis.");
    } finally {
      setBusy(false);
    }
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const data = new FormData(event.currentTarget);
    const params = new URLSearchParams();
    const minScore = String(data.get("min_score") ?? "").trim();
    const eligibility = String(data.get("eligibility") ?? "").trim();
    const source = String(data.get("source") ?? "").trim();
    const location = String(data.get("location") ?? "").trim();
    const remote = String(data.get("remote") ?? "").trim();
    const q = String(data.get("q") ?? "").trim();
    const sort = String(data.get("sort") ?? "score_desc").trim();
    const staleOnly = data.get("stale_only") === "on";
    if (minScore) params.set("min_score", minScore);
    if (eligibility) params.set("eligibility", eligibility);
    if (source) params.set("source", source);
    if (location) params.set("location", location);
    if (remote) params.set("remote", remote);
    if (q) params.set("q", q);
    if (sort) params.set("sort", sort);
    if (staleOnly) params.set("stale_only", "true");
    const query = params.toString();
    setFilters(query);
    setBusy(true); setError("");
    void loadMatches(profile.id, token, query, 0)
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "No se pudieron filtrar las coincidencias.");
      })
      .finally(() => setBusy(false));
  }

  function changePage(nextOffset: number) {
    if (!profile) return;
    setBusy(true); setError("");
    void loadMatches(profile.id, token, filters, nextOffset)
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "No se pudo cambiar de página.");
      })
      .finally(() => setBusy(false));
  }

  const pendingCount = (overview?.stale_count ?? 0) + (overview?.new_count ?? 0);

  return (
    <div className="jobs-shell">
      <header className="jobs-intro"><p className="eyebrow">Matching explicable</p><h1 id="matches-heading" tabIndex={-1}>Compatibilidad con evidencia.</h1><p className="lede">El score mide compatibilidad con tu perfil confirmado. {DISCLAIMER} No es una garantía ni una decisión de solicitud.</p><div className="button-row"><button className="primary" type="button" onClick={() => void refresh("all")} disabled={busy || !profile || Boolean(storageStatus && !storageStatus.unlocked)}>Actualizar análisis local</button><button type="button" onClick={() => void refresh("stale_or_new")} disabled={busy || !profile || pendingCount === 0 || Boolean(storageStatus && !storageStatus.unlocked)}>Recalcular coincidencias obsoletas/nuevas</button></div></header>

      <div className="announcer" role="status" aria-live="polite">{notice}</div>
      {error && <div className="error-banner" role="alert"><strong>No se pudo cargar el matching.</strong> {error}</div>}
      {busy && <progress aria-label="Calculando compatibilidad local" />}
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
      <section className="source-grid" aria-labelledby="matching-state-title">
        <h2 id="matching-state-title">Estado del análisis</h2>
        {!profile && !busy ? (
          <p className="empty">Crea primero un perfil profesional para calcular coincidencias.</p>
        ) : (
          <dl className="status-list">
            <div><dt>Perfil</dt><dd>{profile ? formatDisplayName(profile.name) : "Cargando"}</dd></div>
            <div>
              <dt>Modo</dt>
              <dd>
                {status?.semantic_available
                  ? locale === "en"
                    ? "Local AI (semantic search)"
                    : "IA local (búsqueda semántica)"
                  : locale === "en"
                    ? "Safe mode without AI"
                    : "Modo seguro sin IA"}
              </dd>
            </div>
            <div><dt>Privacidad</dt><dd>{t("shell.encryptedLocalNote")}</dd></div>
            <div><dt>Obsoletas</dt><dd>{overview?.stale_count ?? 0}</dd></div>
            <div><dt>Nuevas sin calcular</dt><dd>{overview?.new_count ?? 0}</dd></div>
            <div><dt>Actuales</dt><dd>{overview?.current_count ?? 0}</dd></div>
          </dl>
        )}
        {status && !status.semantic_available && (
          <p className="privacy-note">
            <strong>
              {locale === "en" ? "Safe mode without AI active." : "Modo seguro sin IA activo."}
            </strong>{" "}
            {locale === "en"
              ? "Your skills, experience, preferences, and requirements are evaluated locally without needing AI. Semantic similarity stays marked as unknown evidence."
              : "Tus habilidades, experiencia, preferencias y requisitos se evalúan localmente sin necesidad de IA. La relevancia semántica permanece como evidencia desconocida."}
          </p>
        )}
        {overview && <p className="privacy-note"><strong>{overview.disclaimer}</strong> {overview.honesty}</p>}
      </section>

      {overview && overview.top_opportunities.items.length > 0 && (
        <section aria-labelledby="top-opportunities-title">
          <h2 id="top-opportunities-title">Oportunidades priorizadas</h2>
          <p className="privacy-note">{overview.top_opportunities.disclaimer}</p>
          <ul className="job-grid" role="list">
            {overview.top_opportunities.items.map((item) => (
              <li key={item.job_id}>
                <article className="job-card">
                  <h3>{formatDisplayRole(item.title)}</h3>
                  <p>{item.company}</p>
                  <p><strong>{item.score.toFixed(1)} / 100</strong> de compatibilidad</p>
                  <p>{item.next_steps[0] ?? "Revisa la evidencia confirmada antes de preparar documentos."}</p>
                </article>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="jobs-tools">
        <search>
          <form aria-labelledby="match-filters-title" onSubmit={applyFilters}>
            <h2 id="match-filters-title">Filtros de coincidencias</h2>
            <div className="field-grid">
              <div className="field"><label htmlFor="match-q">Texto</label><input id="match-q" name="q" type="search" autoCorrect="off" spellCheck={false} /></div>
              <div className="field"><label htmlFor="match-min-score">Score mínimo</label><input id="match-min-score" name="min_score" type="number" min={0} max={100} /></div>
              <div className="field"><label htmlFor="match-eligibility">Elegibilidad</label><select id="match-eligibility" name="eligibility"><option value="">Todas</option><option value="eligible">Elegible</option><option value="needs_review">Requiere revisión</option><option value="blocked">Bloqueada</option></select></div>
              <div className="field"><label htmlFor="match-source">Fuente</label><select id="match-source" name="source"><option value="">Todas</option><option value="greenhouse">Greenhouse</option><option value="lever">Lever</option><option value="ashby">Ashby</option><option value="rss">RSS</option><option value="atom">Atom</option><option value="superteam">Superteam</option><option value="firecrawl">Firecrawl</option></select></div>
              <div className="field"><label htmlFor="match-location">Ubicación</label><input id="match-location" name="location" /></div>
              <div className="field"><label htmlFor="match-remote">Modalidad</label><select id="match-remote" name="remote"><option value="">Todas</option><option value="true">Remoto</option><option value="false">No remoto</option></select></div>
              <div className="field"><label htmlFor="match-sort">Orden</label><select id="match-sort" name="sort" defaultValue="score_desc"><option value="score_desc">Score</option><option value="coverage_desc">Cobertura</option><option value="newest">Más recientes</option></select></div>
              <div className="field checks"><label htmlFor="match-stale"><input id="match-stale" name="stale_only" type="checkbox" /> Solo obsoletas</label></div>
            </div>
            <button type="submit" disabled={busy || !profile}>Aplicar filtros</button>
          </form>
        </search>
      </div>

      <section aria-labelledby="matches-results-title">
        <h2 id="matches-results-title">Coincidencias ({total})</h2>
        {!busy && matches.length === 0 ? <p className="empty">{filters ? "Ninguna coincidencia cumple estos filtros." : "Todavía no hay resultados. Añade empleos abiertos y ejecuta el análisis local."}</p> : <ul className="job-grid" role="list">{matches.map((match) => {
          const matchedSkills = parseList(match.matched_skills_json);
          const skillGaps = parseList(match.skill_gaps_json);
          const unknowns = parseList(match.unknowns_json);
          const conflicts = parseConstraints(match.hard_constraints_json).filter(([, item]) => item.state === "FAIL");
          const recommendations = match.recommendations;
          return <li key={match.id}><article className="job-card"><header><span className="badge">{provenanceStateLabel(match.provenance_state)}</span>{match.stale ? <span className="badge">Obsoleta</span> : null}<h3>{formatDisplayRole(match.title)}</h3><p>{match.company}</p></header><div><p><strong>{match.score.toFixed(1)} / 100</strong> de compatibilidad · cobertura de evidencia {match.evidence_coverage.toFixed(0)}%</p><p><strong>Elegibilidad:</strong> {eligibilityStateLabel(match.eligibility_state)}</p>{match.stale ? <p className="privacy-note">Esta coincidencia está obsoleta porque el perfil, las evidencias, las preferencias o la oferta cambiaron. Recalcula antes de usarla.</p> : null}<dl><div><dt>Semántica</dt><dd>{score(match.semantic_score)}</dd></div><div><dt>Skills</dt><dd>{score(match.skills_score)}</dd></div><div><dt>Experiencia</dt><dd>{score(match.experience_score)}</dd></div><div><dt>Preferencias</dt><dd>{score(match.preferences_score)}</dd></div></dl><h4>Skills coincidentes</h4><p>{matchedSkills.length ? matchedSkills.join(", ") : "Ninguna confirmada"}</p><h4>Brechas de skills</h4><p>{skillGaps.length ? skillGaps.join(", ") : "Ninguna explícita"}</p><h4>Conflictos obligatorios</h4><p>{conflicts.length ? conflicts.map(([name, item]) => `${name}: ${item.evidence ?? "conflicto explícito"}`).join("; ") : "Ninguno explícito"}</p><h4>Evidencia desconocida</h4><p>{unknowns.length ? unknowns.map(unknownComponentLabel).join(", ") : "Ninguna"}</p>{recommendations ? <><h4>Recomendaciones honestas</h4><p>{recommendations.disclaimer}</p><p><strong>Fortalezas verificadas:</strong> {recommendations.strengths.join(" ")}</p><p><strong>Brechas no verificadas:</strong> {recommendations.gaps.length ? recommendations.gaps.join(" ") : "Ninguna explícita."}</p><p><strong>Bloqueos:</strong> {recommendations.blockers.length ? recommendations.blockers.join(" ") : "Ninguno explícito."}</p><p><strong>Siguientes pasos:</strong> {recommendations.next_steps.join(" ")}</p><p className="privacy-note">{recommendations.honesty}</p></> : null}</div>{profile && <VoiceBriefingPanel target={{ kind: "match", profileId: profile.id, jobId: match.job_id }} sessionToken={token} contextLabel={`${formatDisplayRole(match.title)} · ${match.company}`} />}<footer><div className="button-row">{profile && <Link className="button-link" href={`/documents?profile_id=${encodeURIComponent(profile.id)}&job_id=${encodeURIComponent(match.job_id)}&match_id=${encodeURIComponent(match.id)}`}>Preparar documentos</Link>}{profile && <Link className="button-link" href={`/applications?profile_id=${encodeURIComponent(profile.id)}&job_id=${encodeURIComponent(match.job_id)}&match_id=${encodeURIComponent(match.id)}`}>Preparar candidatura</Link>}{match.public_job_url ? <a className="button-link" href={match.public_job_url} target="_blank" rel="noreferrer">Abrir publicación original de {match.company}</a> : <p>La fuente no proporcionó un enlace público.</p>}</div></footer></article></li>;
        })}</ul>}
        <div className="button-row" role="navigation" aria-label="Paginación de coincidencias">
          <button type="button" onClick={() => changePage(Math.max(0, offset - PAGE_SIZE))} disabled={busy || offset === 0}>Anterior</button>
          <p className="hint">
            {locale === "en"
              ? `Showing ${matches.length ? offset + 1 : 0}–${offset + matches.length} of ${total}`
              : `Mostrando ${matches.length ? offset + 1 : 0}–${offset + matches.length} de ${total}`}
          </p>
          <button type="button" onClick={() => changePage(offset + PAGE_SIZE)} disabled={busy || !hasMore}>Siguiente</button>
        </div>
      </section>
      </>
      )}
    </div>
  );
}
