"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { VoiceBriefingPanel } from "../_components/voice-briefing-panel";
import { MainNav } from "../_components/main-nav";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type Profile = { id: string; name: string };
type MatchingStatus = {
  mode: "deterministic" | "local_embedding";
  semantic_available: boolean;
  model?: string;
};
type Constraint = { state: "PASS" | "FAIL" | "UNKNOWN"; evidence?: string | null };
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
};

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
  const [token, setToken] = useState("");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [status, setStatus] = useState<MatchingStatus | null>(null);
  const [matches, setMatches] = useState<Match[]>([]);
  const [busy, setBusy] = useState(true);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [storageStatus, setStorageStatus] = useState<StorageSecurityStatus | null>(null);
  const [unlockError, setUnlockError] = useState("");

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

  async function loadMatches(profileId: string, session = token): Promise<number> {
    const loaded = await request<Match[]>(
      `/api/v1/profiles/${profileId}/matches?minimum_score=0&minimum_evidence_coverage=0`,
      {},
      session,
    );
    setMatches(loaded);
    return loaded.length;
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
          await loadMatches(profiles[0].id, sessionToken);
        }
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Backend local no disponible.");
      } finally {
        setBusy(false);
      }
    })();
    // Initial local session bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function refresh() {
    if (!profile) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await request(`/api/v1/profiles/${profile.id}/matches/refresh`, { method: "POST" });
      const matchCount = await loadMatches(profile.id);
      const currentStatus = await request<MatchingStatus>("/api/v1/matching/status");
      setStatus(currentStatus);
      setNotice(`Análisis local completado: ${matchCount} coincidencia(s).`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo actualizar el análisis.");
    } finally {
      setBusy(false);
    }
  }

  return <>
    <a className="skip-link" href="#matches-heading">Saltar a coincidencias</a>
    <header className="site-header"><Link className="brand" href="/"><span className="brand-mark" aria-hidden="true">J</span> JOBN</Link><MainNav current="matches" /><div className="privacy-pill"><span aria-hidden="true">●</span> Análisis local</div></header>
    <main className="jobs-shell">
      <header className="jobs-intro"><p className="eyebrow">Matching explicable</p><h1 id="matches-heading" tabIndex={-1}>Compatibilidad con evidencia.</h1><p className="lede">El score mide compatibilidad con tu perfil confirmado. No es una probabilidad de contratación, una garantía ni una decisión de solicitud.</p><button className="primary" type="button" onClick={() => void refresh()} disabled={busy || !profile || Boolean(storageStatus && !storageStatus.unlocked)}>Actualizar análisis local</button></header>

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
        {!profile && !busy ? <p className="empty">Crea primero un perfil profesional para calcular coincidencias.</p> : <dl className="status-list"><div><dt>Perfil</dt><dd>{profile?.name ?? "Cargando"}</dd></div><div><dt>Modo</dt><dd>{status?.semantic_available ? `Embeddings locales${status.model ? ` · ${status.model}` : ""}` : "Determinista"}</dd></div><div><dt>Privacidad</dt><dd>SQLCipher local</dd></div></dl>}
        {status && !status.semantic_available && <p className="privacy-note"><strong>Modo reducido activo.</strong> Ollama no está disponible; skills, experiencia, preferencias y restricciones siguen calculándose de forma determinista. La relevancia semántica permanece como evidencia desconocida.</p>}
      </section>

      <section aria-labelledby="matches-results-title">
        <h2 id="matches-results-title">Coincidencias ({matches.length})</h2>
        {!busy && matches.length === 0 ? <p className="empty">Todavía no hay resultados. Añade empleos abiertos y ejecuta el análisis local.</p> : <ul className="job-grid" role="list">{matches.map((match) => {
          const matchedSkills = parseList(match.matched_skills_json);
          const skillGaps = parseList(match.skill_gaps_json);
          const unknowns = parseList(match.unknowns_json);
          const conflicts = parseConstraints(match.hard_constraints_json).filter(([, item]) => item.state === "FAIL");
          return <li key={match.id}><article className="job-card"><header><span className="badge">{provenanceStateLabel(match.provenance_state)}</span><h3>{match.title}</h3><p>{match.company}</p></header><div><p><strong>{match.score.toFixed(1)} / 100</strong> de compatibilidad · cobertura de evidencia {match.evidence_coverage.toFixed(0)}%</p><p><strong>Elegibilidad:</strong> {eligibilityStateLabel(match.eligibility_state)}</p><dl><div><dt>Semántica</dt><dd>{score(match.semantic_score)}</dd></div><div><dt>Skills</dt><dd>{score(match.skills_score)}</dd></div><div><dt>Experiencia</dt><dd>{score(match.experience_score)}</dd></div><div><dt>Preferencias</dt><dd>{score(match.preferences_score)}</dd></div></dl><h4>Skills coincidentes</h4><p>{matchedSkills.length ? matchedSkills.join(", ") : "Ninguna confirmada"}</p><h4>Brechas de skills</h4><p>{skillGaps.length ? skillGaps.join(", ") : "Ninguna explícita"}</p><h4>Conflictos obligatorios</h4><p>{conflicts.length ? conflicts.map(([name, item]) => `${name}: ${item.evidence ?? "conflicto explícito"}`).join("; ") : "Ninguno explícito"}</p><h4>Evidencia desconocida</h4><p>{unknowns.length ? unknowns.map(unknownComponentLabel).join(", ") : "Ninguna"}</p></div>{profile && <VoiceBriefingPanel target={{ kind: "match", profileId: profile.id, jobId: match.job_id }} sessionToken={token} contextLabel={`${match.title} · ${match.company}`} />}<footer><div className="button-row">{profile && <Link className="button-link" href={`/documents?profile_id=${encodeURIComponent(profile.id)}&job_id=${encodeURIComponent(match.job_id)}&match_id=${encodeURIComponent(match.id)}`}>Preparar documentos</Link>}{profile && <Link className="button-link" href={`/applications?profile_id=${encodeURIComponent(profile.id)}&job_id=${encodeURIComponent(match.job_id)}&match_id=${encodeURIComponent(match.id)}`}>Preparar candidatura</Link>}{match.public_job_url ? <a className="button-link" href={match.public_job_url} target="_blank" rel="noreferrer">Abrir publicación original de {match.company}</a> : <p>La fuente no proporcionó un enlace público.</p>}</div></footer></article></li>;
        })}</ul>}
      </section>
      </>
      )}
    </main>
  </>;
}
