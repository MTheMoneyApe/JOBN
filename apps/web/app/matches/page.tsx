"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useI18n, type TranslateFn } from "../_components/app-preferences-provider";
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

function messageFrom(value: unknown, fallback: string): string {
  if (typeof value === "object" && value) {
    const payload = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
  }
  return fallback;
}

function parseList(value: string): string[] {
  try {
    const parsed: unknown = JSON.parse(value);
    return Array.isArray(parsed)
      ? parsed.filter((item): item is string => typeof item === "string")
      : [];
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
      return (
        typeof constraint === "object" &&
        constraint !== null &&
        ["PASS", "FAIL", "UNKNOWN"].includes(constraint.state)
      );
    });
  } catch {
    return [];
  }
}

function formatDimensionScore(value: number | null | undefined, t: TranslateFn): string {
  return value == null ? t("matches.scoreNoEvidence") : `${Math.round(value)}%`;
}

function provenanceStateLabel(state: string, t: TranslateFn): string {
  switch (state) {
    case "direct_ats_verified":
      return t("matches.provenanceDirectAts");
    case "superteam_agent_verified":
      return t("matches.provenanceSuperteam");
    case "firecrawl_web_discovered":
      return t("matches.provenanceWeb");
    case "browser_user_captured":
      return t("matches.provenanceBrowser");
    case "rss_feed_sanitized":
      return t("matches.provenanceRss");
    case "atom_feed_sanitized":
      return t("matches.provenanceAtom");
    default:
      return state.replaceAll("_", " ");
  }
}

function eligibilityStateLabel(state: string, t: TranslateFn): string {
  switch (state) {
    case "eligible":
      return t("matches.eligibilityEligible");
    case "blocked":
      return t("matches.eligibilityBlocked");
    case "needs_review":
      return t("matches.eligibilityNeedsReview");
    default:
      return state.replaceAll("_", " ");
  }
}

function eligibilityBadgeClass(state: string): string {
  if (state === "eligible") return "badge confirmed";
  if (state === "blocked") return "badge rejected";
  return "badge";
}

function unknownComponentLabel(key: string, t: TranslateFn): string {
  switch (key) {
    case "semantic":
      return t("matches.dimSemantic");
    case "skills":
      return t("matches.dimSkills");
    case "experience":
      return t("matches.dimExperience");
    case "preferences":
      return t("matches.dimPreferences");
    default:
      return key.replaceAll("_", " ");
  }
}

export default function MatchesPage() {
  const { t } = useI18n();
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
      try {
        payload = await response.json();
      } catch {
        /* HTTP status remains explicit. */
      }
      throw new Error(
        `${messageFrom(payload, t("matches.operationFailed"))} (HTTP ${response.status})`,
      );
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
        setError(reason instanceof Error ? reason.message : t("matches.serviceUnavailable"));
      } finally {
        setBusy(false);
      }
    })();
    // Initial local session bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function refresh(scope: "all" | "stale_or_new") {
    if (!profile) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const path =
        scope === "stale_or_new"
          ? `/api/v1/profiles/${profile.id}/matches/recalculate`
          : `/api/v1/profiles/${profile.id}/matches/refresh`;
      await request(path, { method: "POST" });
      const matchCount = await loadMatches(profile.id, token, filters, 0);
      const currentStatus = await request<MatchingStatus>("/api/v1/matching/status");
      setStatus(currentStatus);
      setNotice(
        scope === "stale_or_new"
          ? t("matches.noticeRecalculated", { count: matchCount })
          : t("matches.noticeRefreshed", { count: matchCount }),
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("matches.refreshError"));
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
    setBusy(true);
    setError("");
    void loadMatches(profile.id, token, query, 0)
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : t("matches.filterError"));
      })
      .finally(() => setBusy(false));
  }

  function changePage(nextOffset: number) {
    if (!profile) return;
    setBusy(true);
    setError("");
    void loadMatches(profile.id, token, filters, nextOffset)
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : t("matches.pageError"));
      })
      .finally(() => setBusy(false));
  }

  const pendingCount = (overview?.stale_count ?? 0) + (overview?.new_count ?? 0);

  return (
    <div className="jobs-shell">
      <header className="jobs-intro">
        <p className="eyebrow">{t("matches.kicker")}</p>
        <h1 id="matches-heading" tabIndex={-1}>
          {t("matches.title")}
        </h1>
        <p className="lede">{t("matches.subtitle")}</p>
        <div className="button-row">
          <button
            className="primary"
            type="button"
            onClick={() => void refresh("all")}
            disabled={busy || !profile || Boolean(storageStatus && !storageStatus.unlocked)}
          >
            {t("matches.refreshAll")}
          </button>
          <button
            type="button"
            onClick={() => void refresh("stale_or_new")}
            disabled={
              busy || !profile || pendingCount === 0 || Boolean(storageStatus && !storageStatus.unlocked)
            }
          >
            {t("matches.recalculatePending", { count: pendingCount })}
          </button>
        </div>
      </header>

      <div className="announcer" role="status" aria-live="polite">
        {notice}
      </div>
      {error && (
        <div className="error-banner" role="alert">
          <strong>{t("matches.errorTitle")}</strong> {error}
        </div>
      )}
      {busy && <progress aria-label={t("matches.busyLabel")} />}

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
                reason instanceof Error ? reason.message : t("matches.unlockError"),
              );
              setBusy(false);
            }
          }}
        />
      ) : (
        <>
          <section className="source-grid" aria-labelledby="matching-state-title">
            <h2 id="matching-state-title">{t("matches.statusHeading")}</h2>
            {!profile && !busy ? (
              <p className="empty">{t("matches.noProfile")}</p>
            ) : (
              <dl className="status-list">
                <div>
                  <dt>{t("matches.profileLabel")}</dt>
                  <dd>{profile ? formatDisplayName(profile.name) : t("matches.loading")}</dd>
                </div>
                <div>
                  <dt>{t("matches.modeLabel")}</dt>
                  <dd>
                    {status?.semantic_available
                      ? t("matches.modeSemantic")
                      : t("matches.modeSafe")}
                  </dd>
                </div>
                <div>
                  <dt>{t("matches.privacyLabel")}</dt>
                  <dd>{t("shell.encryptedLocalNote")}</dd>
                </div>
                <div>
                  <dt>{t("matches.staleLabel")}</dt>
                  <dd>{overview?.stale_count ?? 0}</dd>
                </div>
                <div>
                  <dt>{t("matches.newLabel")}</dt>
                  <dd>{overview?.new_count ?? 0}</dd>
                </div>
                <div>
                  <dt>{t("matches.currentLabel")}</dt>
                  <dd>{overview?.current_count ?? 0}</dd>
                </div>
              </dl>
            )}
            {status && !status.semantic_available && (
              <p className="privacy-note">
                <strong>{t("matches.safeModeTitle")}</strong> {t("matches.safeModeBody")}
              </p>
            )}
            {overview && (
              <p className="privacy-note">
                <strong>{t("matches.disclaimer")}</strong> {t("matches.honestyNote")}
              </p>
            )}
          </section>

          {overview && overview.top_opportunities.items.length > 0 && (
            <section aria-labelledby="top-opportunities-title">
              <h2 id="top-opportunities-title">{t("matches.topHeading")}</h2>
              <ul className="job-grid" role="list">
                {overview.top_opportunities.items.map((item) => (
                  <li key={item.job_id}>
                    <article className="match-card">
                      <header className="match-card-head">
                        <div className="match-card-title">
                          <h3>{formatDisplayRole(item.title)}</h3>
                          <p>{item.company}</p>
                        </div>
                        <span className="discover-match-badge">
                          {t("matches.matchBadge", { score: Math.round(item.score) })}
                        </span>
                      </header>
                      <p className="hint">{t("matches.topDefaultNextStep")}</p>
                    </article>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <div className="jobs-tools">
            <search>
              <form aria-labelledby="match-filters-title" onSubmit={applyFilters}>
                <h2 id="match-filters-title">{t("matches.filtersHeading")}</h2>
                <div className="field-grid">
                  <div className="field">
                    <label htmlFor="match-q">{t("matches.filterQuery")}</label>
                    <input
                      id="match-q"
                      name="q"
                      type="search"
                      placeholder={t("matches.filterQueryPlaceholder")}
                      autoCorrect="off"
                      spellCheck={false}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="match-min-score">{t("matches.filterMinScore")}</label>
                    <input id="match-min-score" name="min_score" type="number" min={0} max={100} />
                  </div>
                  <div className="field">
                    <label htmlFor="match-eligibility">{t("matches.filterEligibility")}</label>
                    <select id="match-eligibility" name="eligibility">
                      <option value="">{t("matches.filterAll")}</option>
                      <option value="eligible">{t("matches.filterEligible")}</option>
                      <option value="needs_review">{t("matches.filterNeedsReview")}</option>
                      <option value="blocked">{t("matches.filterBlocked")}</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="match-source">{t("matches.filterSource")}</label>
                    <select id="match-source" name="source">
                      <option value="">{t("matches.filterAll")}</option>
                      <option value="greenhouse">Greenhouse</option>
                      <option value="lever">Lever</option>
                      <option value="ashby">Ashby</option>
                      <option value="rss">RSS</option>
                      <option value="atom">Atom</option>
                      <option value="superteam">Superteam</option>
                      <option value="firecrawl">Firecrawl</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="match-location">{t("matches.filterLocation")}</label>
                    <input id="match-location" name="location" />
                  </div>
                  <div className="field">
                    <label htmlFor="match-remote">{t("matches.filterRemote")}</label>
                    <select id="match-remote" name="remote">
                      <option value="">{t("matches.filterAll")}</option>
                      <option value="true">{t("matches.filterRemoteOnly")}</option>
                      <option value="false">{t("matches.filterOnsite")}</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="match-sort">{t("matches.filterSort")}</label>
                    <select id="match-sort" name="sort" defaultValue="score_desc">
                      <option value="score_desc">{t("matches.sortScore")}</option>
                      <option value="coverage_desc">{t("matches.sortCoverage")}</option>
                      <option value="newest">{t("matches.sortNewest")}</option>
                    </select>
                  </div>
                  <div className="field checks">
                    <label htmlFor="match-stale">
                      <input id="match-stale" name="stale_only" type="checkbox" />{" "}
                      {t("matches.filterStaleOnly")}
                    </label>
                  </div>
                </div>
                <button type="submit" disabled={busy || !profile}>
                  {t("matches.filterApply")}
                </button>
              </form>
            </search>
          </div>

          <section aria-labelledby="matches-results-title">
            <h2 id="matches-results-title">{t("matches.resultsHeading", { count: total })}</h2>
            {!busy && matches.length === 0 ? (
              <p className="empty">
                {filters ? t("matches.emptyFiltered") : t("matches.emptyNone")}
              </p>
            ) : (
              <ul className="job-grid" role="list">
                {matches.map((match) => {
                  const matchedSkills = parseList(match.matched_skills_json);
                  const skillGaps = parseList(match.skill_gaps_json);
                  const unknowns = parseList(match.unknowns_json);
                  const conflicts = parseConstraints(match.hard_constraints_json).filter(
                    ([, item]) => item.state === "FAIL",
                  );
                  return (
                    <li key={match.id}>
                      <article className="match-card">
                        <header className="match-card-head">
                          <div className="match-card-title">
                            <div className="match-badges-row">
                              <span className={eligibilityBadgeClass(match.eligibility_state)}>
                                {eligibilityStateLabel(match.eligibility_state, t)}
                              </span>
                              <span className="badge">
                                {provenanceStateLabel(match.provenance_state, t)}
                              </span>
                              {match.stale ? (
                                <span className="badge rejected">{t("matches.staleBadge")}</span>
                              ) : null}
                            </div>
                            <h3>{formatDisplayRole(match.title)}</h3>
                            <p>
                              {match.company}
                              {match.location ? ` · ${match.location}` : ""}
                            </p>
                          </div>
                          <span className="discover-match-badge">
                            {t("matches.matchBadge", { score: Math.round(match.score) })}
                          </span>
                        </header>

                        {match.stale ? (
                          <p className="external-warning">{t("matches.staleWarning")}</p>
                        ) : null}

                        <ul className="match-score-pills" role="list">
                          <li>
                            {t("matches.coverageBadge", {
                              coverage: Math.round(match.evidence_coverage),
                            })}
                          </li>
                          <li>
                            {t("matches.dimSkills")}:{" "}
                            <strong>{formatDimensionScore(match.skills_score, t)}</strong>
                          </li>
                          <li>
                            {t("matches.dimExperience")}:{" "}
                            <strong>{formatDimensionScore(match.experience_score, t)}</strong>
                          </li>
                          <li>
                            {t("matches.dimPreferences")}:{" "}
                            <strong>{formatDimensionScore(match.preferences_score, t)}</strong>
                          </li>
                          <li>
                            {t("matches.dimSemantic")}:{" "}
                            <strong>{formatDimensionScore(match.semantic_score, t)}</strong>
                          </li>
                        </ul>

                        <div className="match-breakdown">
                          <div className="match-fit-box">
                            <h4>{t("matches.whyFitsHeading")}</h4>
                            {matchedSkills.length > 0 ? (
                              <ul className="match-chip-list" role="list">
                                {matchedSkills.map((skill) => (
                                  <li key={skill} className="match-chip fit">
                                    {skill}
                                  </li>
                                ))}
                              </ul>
                            ) : (
                              <p>{t("matches.whyFitsEmpty")}</p>
                            )}
                          </div>

                          <div className="match-gap-box">
                            <h4>{t("matches.missingHeading")}</h4>
                            {skillGaps.length > 0 ? (
                              <ul className="match-chip-list" role="list">
                                {skillGaps.map((gap) => (
                                  <li key={gap} className="match-chip gap">
                                    {gap}
                                  </li>
                                ))}
                              </ul>
                            ) : (
                              <p>{t("matches.missingEmpty")}</p>
                            )}
                            {conflicts.length > 0 && (
                              <p>
                                <strong>{t("matches.conflictsLabel")}</strong>{" "}
                                {conflicts
                                  .map(
                                    ([name, item]) =>
                                      `${name}: ${item.evidence ?? t("matches.conflictFallback")}`,
                                  )
                                  .join("; ")}
                              </p>
                            )}
                            {unknowns.length > 0 && (
                              <p>
                                <strong>{t("matches.unknownsLabel")}</strong>{" "}
                                {unknowns.map((item) => unknownComponentLabel(item, t)).join(", ")}
                              </p>
                            )}
                          </div>
                        </div>

                        {profile && (
                          <VoiceBriefingPanel
                            target={{ kind: "match", profileId: profile.id, jobId: match.job_id }}
                            sessionToken={token}
                            contextLabel={`${formatDisplayRole(match.title)} · ${match.company}`}
                          />
                        )}

                        <footer>
                          <div className="button-row">
                            {profile && (
                              <Link
                                className="button-link primary"
                                href={`/documents?profile_id=${encodeURIComponent(profile.id)}&job_id=${encodeURIComponent(match.job_id)}&match_id=${encodeURIComponent(match.id)}`}
                              >
                                {t("matches.ctaPrepareDocs")}
                              </Link>
                            )}
                            {profile && (
                              <Link
                                className="button-link"
                                href={`/applications?profile_id=${encodeURIComponent(profile.id)}&job_id=${encodeURIComponent(match.job_id)}&match_id=${encodeURIComponent(match.id)}`}
                              >
                                {t("matches.ctaPrepareApp")}
                              </Link>
                            )}
                            {match.public_job_url ? (
                              <a
                                className="button-link"
                                href={match.public_job_url}
                                target="_blank"
                                rel="noreferrer"
                              >
                                {t("matches.ctaOpenOriginal", { company: match.company })}
                              </a>
                            ) : (
                              <span className="hint">{t("matches.noPublicUrl")}</span>
                            )}
                          </div>
                        </footer>
                      </article>
                    </li>
                  );
                })}
              </ul>
            )}

            <div className="button-row" role="navigation" aria-label={t("matches.paginationAria")}>
              <button
                type="button"
                onClick={() => changePage(Math.max(0, offset - PAGE_SIZE))}
                disabled={busy || offset === 0}
              >
                {t("matches.prev")}
              </button>
              <p className="hint">
                {t("matches.showingRange", {
                  start: matches.length ? offset + 1 : 0,
                  end: offset + matches.length,
                  total,
                })}
              </p>
              <button
                type="button"
                onClick={() => changePage(offset + PAGE_SIZE)}
                disabled={busy || !hasMore}
              >
                {t("matches.next")}
              </button>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
