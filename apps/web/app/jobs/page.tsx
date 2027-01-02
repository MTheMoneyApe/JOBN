"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";

import { useI18n } from "../_components/app-preferences-provider";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { formatDisplayRole } from "../_lib/display-format";
import { formatJobDescription } from "../_lib/job-description";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type JobCategory = "traditional" | "freelance" | "web3";
type CategoryFilter = "all" | JobCategory;

type ProfileSummary = {
  id: string;
  name: string;
};

type Job = {
  id: string;
  title: string;
  company: string;
  description?: string | null;
  location?: string | null;
  country?: string | null;
  workplace_type: string;
  employment_type?: string | null;
  compensation_min?: number | null;
  compensation_max?: number | null;
  currency?: string | null;
  compensation_text?: string | null;
  public_job_url?: string | null;
  application_url?: string | null;
  last_verified: string;
  status: string;
  provenance_state: string;
  category?: JobCategory;
  match_score?: number | null;
  match_id?: string | null;
  match_eligibility_state?: string | null;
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

type CuratedSource = {
  pack_id: string;
  source_type: string;
  source_identifier: string;
  label: string;
  category: JobCategory;
  description_es: string;
  description_en: string;
  activated: boolean;
  source_id?: string | null;
  enabled: boolean;
};

type StarterPackSyncResponse = {
  pack_id: string;
  categories: JobCategory[];
  total_sources: number;
  created_sources: number;
  existing_sources: number;
  succeeded_sources: number;
  failed_sources: number;
  total_fetched: number;
  total_inserted: number;
  total_updated: number;
  total_deduplicated: number;
  results: Array<{
    source_id: string;
    label: string;
    category: JobCategory;
    status: "success" | "failed" | "skipped";
    fetched: number;
    error?: string | null;
  }>;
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

function errorMessage(value: unknown, fallback: string) {
  if (typeof value === "object" && value) {
    const payload = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
  }
  return fallback;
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

function categoryBadgeClass(category: JobCategory | undefined): string {
  switch (category) {
    case "web3":
      return "badge category-web3";
    case "freelance":
      return "badge category-freelance";
    default:
      return "badge category-traditional";
  }
}

export default function JobsPage() {
  const { locale, t } = useI18n();
  const [token, setToken] = useState("");
  const [activeProfileId, setActiveProfileId] = useState<string | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [sources, setSources] = useState<Source[]>([]);
  const [curatedSources, setCuratedSources] = useState<CuratedSource[]>([]);
  const [selected, setSelected] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [starterBusy, setStarterBusy] = useState(false);
  const [matchingBusy, setMatchingBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [storageStatus, setStorageStatus] = useState<StorageSecurityStatus | null>(null);
  const [unlockError, setUnlockError] = useState("");
  const [providers, setProviders] = useState<Providers | null>(null);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [searchInput, setSearchInput] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<CategoryFilter>("all");
  const [remoteOnly, setRemoteOnly] = useState(false);
  const [sourceType, setSourceType] = useState("lever");

  const request = useCallback(
    async <T,>(path: string, init: RequestInit = {}, sessionOverride?: string): Promise<T> => {
      const activeSession = sessionOverride ?? token;
      const headers = new Headers(init.headers);
      if (activeSession) headers.set("X-JOBN-Session", activeSession);
      if (init.body) headers.set("Content-Type", "application/json");
      const response = await localFetch(path, { ...init, headers });
      if (!response.ok) {
        let payload: unknown;
        try {
          payload = await response.json();
        } catch {
          payload = null;
        }
        throw new Error(`${errorMessage(payload, t("discover.unexpectedError"))} (HTTP ${response.status})`);
      }
      if (response.status === 204) return undefined as T;
      return response.json() as Promise<T>;
    },
    [token, t],
  );

  const load = useCallback(
    async (
      options: {
        session?: string;
        profileId?: string | null;
        text?: string;
        category?: CategoryFilter;
        remote?: boolean;
        pageOffset?: number;
      } = {},
    ) => {
      const session = options.session ?? token;
      const profileId = options.profileId !== undefined ? options.profileId : activeProfileId;
      const text = options.text !== undefined ? options.text : searchQuery;
      const category = options.category !== undefined ? options.category : categoryFilter;
      const remote = options.remote !== undefined ? options.remote : remoteOnly;
      const pageOffset = options.pageOffset !== undefined ? options.pageOffset : offset;

      const params = new URLSearchParams();
      params.set("status", "open");
      params.set("limit", String(PAGE_SIZE));
      params.set("offset", String(pageOffset));
      if (text.trim()) params.set("text", text.trim());
      if (category !== "all") params.set("category", category);
      if (remote) params.set("workplace_type", "remote");
      if (profileId) params.set("profile_id", profileId);

      const [loadedJobs, loadedSources, loadedProviders, loadedCurated] = await Promise.all([
        request<JobPage>(`/api/v1/jobs?${params}`, {}, session),
        request<Source[]>("/api/v1/job-sources", {}, session),
        request<Providers>("/api/v1/job-providers", {}, session),
        request<CuratedSource[]>("/api/v1/job-sources/curated", {}, session).catch(() => []),
      ]);
      setJobs(loadedJobs.items);
      setTotal(loadedJobs.total);
      setHasMore(loadedJobs.has_more);
      setOffset(loadedJobs.offset);
      setSources(loadedSources);
      setProviders(loadedProviders);
      setCuratedSources(loadedCurated);
      setSelected((current) => {
        if (!current) return null;
        return loadedJobs.items.find((job) => job.id === current.id) ?? null;
      });
    },
    [token, activeProfileId, searchQuery, categoryFilter, remoteOnly, offset, request],
  );

  useEffect(() => {
    void (async () => {
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const nextStatus = await fetchStorageStatus(sessionToken);
        setStorageStatus(nextStatus);
        if (!nextStatus.unlocked) return;
        const profiles = await request<ProfileSummary[]>("/api/v1/profiles", {}, sessionToken).catch(
          () => [],
        );
        const firstProfileId = profiles[0]?.id ?? null;
        setActiveProfileId(firstProfileId);
        await load({ session: sessionToken, profileId: firstProfileId, pageOffset: 0 });
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : t("discover.serviceUnavailable"));
      }
    })();
    // Initial local session bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("discover.unexpectedError"));
    } finally {
      setBusy(false);
    }
  }

  function categoryLabel(category: JobCategory | undefined): string {
    switch (category) {
      case "web3":
        return t("discover.categoryWeb3");
      case "freelance":
        return t("discover.categoryFreelance");
      default:
        return t("discover.categoryTraditional");
    }
  }

  function workplaceLabel(workplaceType: string): string {
    switch (workplaceType) {
      case "remote":
        return t("discover.workplaceRemote");
      case "hybrid":
        return t("discover.workplaceHybrid");
      case "onsite":
        return t("discover.workplaceOnsite");
      default:
        return t("discover.workplaceUnknown");
    }
  }

  async function activateStarterPack() {
    setStarterBusy(true);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await request<StarterPackSyncResponse>("/api/v1/job-sources/starter-pack", {
        method: "POST",
        body: JSON.stringify({ sync: true }),
      });
      setSearchInput("");
      setSearchQuery("");
      setCategoryFilter("all");
      setRemoteOnly(false);
      setOffset(0);
      await load({ text: "", category: "all", remote: false, pageOffset: 0 });
      if (result.succeeded_sources === 0) {
        setError(t("discover.starterAllFailed"));
      } else if (result.failed_sources > 0) {
        setNotice(
          t("discover.starterPartial", {
            fetched: result.total_fetched,
            succeeded: result.succeeded_sources,
            total: result.total_sources,
            failed: result.failed_sources,
          }),
        );
      } else {
        setNotice(
          t("discover.starterSuccess", {
            fetched: result.total_fetched,
            succeeded: result.succeeded_sources,
          }),
        );
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("discover.starterAllFailed"));
    } finally {
      setStarterBusy(false);
      setBusy(false);
    }
  }

  async function calculateMatches() {
    if (!activeProfileId) return;
    setMatchingBusy(true);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request(`/api/v1/profiles/${activeProfileId}/matches/recalculate`, {
        method: "POST",
      });
      await load();
      setNotice(t("discover.matchesUpdatedNotice"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("discover.unexpectedError"));
    } finally {
      setMatchingBusy(false);
      setBusy(false);
    }
  }

  function handleSearchSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextText = searchInput.trim();
    setSearchQuery(nextText);
    setOffset(0);
    void run(async () => {
      await load({ text: nextText, pageOffset: 0 });
    });
  }

  function handleCategorySelect(nextCategory: CategoryFilter) {
    setCategoryFilter(nextCategory);
    setOffset(0);
    void run(async () => {
      await load({ category: nextCategory, pageOffset: 0 });
    });
  }

  function handleRemoteToggle() {
    const nextRemote = !remoteOnly;
    setRemoteOnly(nextRemote);
    setOffset(0);
    void run(async () => {
      await load({ remote: nextRemote, pageOffset: 0 });
    });
  }

  function handleClearFilters() {
    setSearchInput("");
    setSearchQuery("");
    setCategoryFilter("all");
    setRemoteOnly(false);
    setOffset(0);
    void run(async () => {
      await load({ text: "", category: "all", remote: false, pageOffset: 0 });
    });
  }

  function changePage(nextOffset: number) {
    setOffset(nextOffset);
    void run(async () => {
      await load({ pageOffset: nextOffset });
    });
  }

  function refreshSources() {
    void run(async () => {
      const result = await request<{ sources: Array<{ status: string }> }>("/api/v1/jobs/discover", {
        method: "POST",
      });
      await load();
      const failures = result.sources.filter((item) => item.status === "failed").length;
      setNotice(
        failures
          ? t("discover.refreshPartial", { failed: failures })
          : t("discover.refreshDone"),
      );
    });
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
            locale === "en"
              ? `${created.label} added · ${synced.fetched ?? 0} verified listing(s).`
              : `${created.label} añadida · ${synced.fetched ?? 0} oferta(s) verificada(s).`,
          );
        } else {
          setError(
            synced.error
              ? `${created.label}: ${synced.error}`
              : locale === "en"
                ? `${created.label} added, but initial sync failed. Retry with Sync.`
                : `${created.label} añadida, pero falló la sincronización inicial. Reintenta con Sincronizar.`,
          );
        }
      } catch (reason) {
        try {
          await load();
        } catch {
          setSources((current) =>
            current.some((source) => source.id === created.id) ? current : [...current, created],
          );
        }
        const detail = reason instanceof Error ? ` (${reason.message})` : "";
        setError(
          locale === "en"
            ? `${created.label} added, but initial sync did not finish${detail}.`
            : `${created.label} añadida, pero no se pudo completar la primera sincronización${detail}.`,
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
        setNotice(
          locale === "en"
            ? `${source.label}: ${result.fetched ?? 0} verified listing(s).`
            : `${source.label}: ${result.fetched ?? 0} oferta(s) verificada(s).`,
        );
      } else {
        setError(
          result.error
            ? `${source.label}: ${result.error}`
            : locale === "en"
              ? `${source.label}: sync failed.`
              : `${source.label}: falló la sincronización.`,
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
      setNotice(
        locale === "en"
          ? `${source.label} ${source.enabled ? "disabled" : "enabled"}.`
          : `${source.label} ${source.enabled ? "deshabilitada" : "habilitada"}.`,
      );
    });
  }

  function deleteSource(source: Source) {
    const confirmMsg =
      locale === "en"
        ? `Delete source "${source.label}"? Listings only belonging to this source will also be removed.`
        : `¿Eliminar la fuente "${source.label}"? Las ofertas que solo pertenezcan a esta fuente también se eliminarán.`;
    if (!window.confirm(confirmMsg)) return;
    void run(async () => {
      await request<void>(`/api/v1/job-sources/${source.id}`, { method: "DELETE" });
      await load();
      setNotice(locale === "en" ? `${source.label} deleted.` : `${source.label} eliminada.`);
    });
  }

  function updateSchedule(source: Source, minutes: number) {
    const confirmMsg =
      locale === "en"
        ? `Enable scheduled sync for "${source.label}" every ${minutes} minutes? JOBN checks this source only while your local workspace is unlocked.`
        : `¿Activar la sincronización periódica de "${source.label}" cada ${minutes} minutos? JOBN consultará esta fuente solo mientras tu espacio local esté desbloqueado.`;
    if (minutes > 0 && !window.confirm(confirmMsg)) return;
    void run(async () => {
      await request<Source>(`/api/v1/job-sources/${source.id}`, {
        method: "PATCH",
        headers: minutes > 0 ? { "X-JOBN-Confirm": "enable-scheduled-sync" } : undefined,
        body: JSON.stringify({ sync_interval_minutes: minutes }),
      });
      await load();
      setNotice(
        minutes > 0
          ? locale === "en"
            ? `${source.label}: scheduled every ${minutes} min.`
            : `${source.label}: sincronización periódica cada ${minutes} min.`
          : locale === "en"
            ? `${source.label}: scheduled sync off.`
            : `${source.label}: sincronización periódica desactivada.`,
      );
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
          query: String(data.get("query")),
          location: String(data.get("location") ?? "") || null,
          remote: data.get("remote") === "any" ? null : data.get("remote") === "true",
          limit: 10,
        }),
      });
      await load();
      setNotice(
        locale === "en"
          ? "External web search completed and results saved locally."
          : "Búsqueda web externa terminada y resultados guardados localmente.",
      );
    });
  }

  const directSources = sources.filter((source) => source.source_type !== "firecrawl");
  const enabledDirectSources = directSources.filter((source) => source.enabled);
  const externalSearchConfigured = sources.some((source) => source.source_type === "firecrawl");
  const hasActiveFilters = Boolean(searchQuery || categoryFilter !== "all" || remoteOnly);
  const showSyncingState = (starterBusy || busy) && total === 0;
  const showEmptyStarter = !showSyncingState && total === 0 && !hasActiveFilters;
  const hasUnmatchedJobs = Boolean(
    activeProfileId && jobs.length > 0 && jobs.some((job) => typeof job.match_score !== "number"),
  );

  const curatedTraditionalCount = curatedSources.filter((s) => s.category === "traditional").length;
  const curatedWeb3Count = curatedSources.filter((s) => s.category === "web3").length;

  return (
    <div className="jobs-shell">
      <header className="discover-hero">
        <div className="discover-hero-copy">
          <p className="eyebrow">{t("discover.kicker")}</p>
          <h1 id="jobs-heading" tabIndex={-1}>
            {t("discover.title")}
          </h1>
          <p className="lede">{t("discover.subtitle")}</p>
        </div>

        {storageStatus?.unlocked && (
          <div className="actions">
            {activeProfileId && total > 0 && (
              <button
                type="button"
                onClick={() => void calculateMatches()}
                disabled={busy}
              >
                {matchingBusy ? t("discover.calculatingMatches") : t("discover.calculateMatchesBtn")}
              </button>
            )}
            {enabledDirectSources.length > 0 && (
              <button type="button" onClick={refreshSources} disabled={busy}>
                {busy && !starterBusy && !matchingBusy
                  ? t("discover.refreshing")
                  : t("discover.refreshBtn")}
              </button>
            )}
          </div>
        )}
      </header>

      <div className="announcer" role="status" aria-live="polite">
        {notice}
      </div>
      {error && (
        <div className="error-banner" role="alert">
          <strong>{t("discover.errorBannerPrefix")}</strong> {error}
        </div>
      )}
      {busy && <progress aria-label={t("discover.refreshing")} />}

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
                reason instanceof Error ? reason.message : t("discover.unexpectedError"),
              );
              setBusy(false);
            }
          }}
        />
      ) : (
        <>
          <section className="discover-toolbar" aria-label={t("discover.searchLabel")}>
            <form className="discover-search-form" role="search" onSubmit={handleSearchSubmit}>
              <label className="visually-hidden" htmlFor="discover-search-input">
                {t("discover.searchLabel")}
              </label>
              <input
                id="discover-search-input"
                type="search"
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
                placeholder={t("discover.searchPlaceholder")}
                autoCorrect="off"
                spellCheck={false}
              />
              <button type="submit" disabled={busy}>
                {t("discover.searchSubmit")}
              </button>
              {hasActiveFilters && (
                <button type="button" onClick={handleClearFilters} disabled={busy}>
                  {t("discover.clearFilters")}
                </button>
              )}
            </form>

            <div className="discover-chips" role="group" aria-label={t("discover.searchLabel")}>
              {(
                [
                  { id: "all", label: t("discover.filterAll") },
                  { id: "traditional", label: t("discover.filterTraditional") },
                  { id: "freelance", label: t("discover.filterFreelance") },
                  { id: "web3", label: t("discover.filterWeb3") },
                ] as const
              ).map((chip) => (
                <button
                  key={chip.id}
                  type="button"
                  className="discover-chip"
                  aria-pressed={categoryFilter === chip.id}
                  disabled={busy}
                  onClick={() => handleCategorySelect(chip.id)}
                >
                  {chip.label}
                </button>
              ))}
              <button
                type="button"
                className="discover-chip"
                aria-pressed={remoteOnly}
                disabled={busy}
                onClick={handleRemoteToggle}
              >
                {t("discover.filterRemoteOnly")}
              </button>
            </div>
          </section>

          {showSyncingState ? (
            <section
              className="discover-empty-card"
              role="status"
              aria-live="polite"
              aria-busy="true"
              aria-labelledby="discover-syncing-title"
            >
              <h2 id="discover-syncing-title">{t("discover.syncingTitle")}</h2>
              <p>{t("discover.syncingBody")}</p>
              <progress aria-label={t("discover.syncingTitle")} />
            </section>
          ) : showEmptyStarter ? (
            <section className="discover-empty-card" aria-labelledby="discover-empty-title">
              <h2 id="discover-empty-title">{t("discover.emptyTitle")}</h2>
              <p>{t("discover.emptyBody")}</p>
              {curatedSources.length > 0 && (
                <p className="hint">
                  {t("discover.emptyPackMeta", {
                    total: curatedSources.length,
                    traditional: curatedTraditionalCount,
                    web3: curatedWeb3Count,
                  })}
                </p>
              )}
              <div className="actions">
                <button
                  type="button"
                  className="primary"
                  onClick={() => void activateStarterPack()}
                  disabled={busy}
                >
                  {starterBusy ? t("discover.emptyLoadingCta") : t("discover.emptyCta")}
                </button>
              </div>
              <p className="privacy-note">{t("discover.emptyPrivacyNote")}</p>
            </section>
          ) : (
            <section aria-labelledby="results-title">
              <h2 id="results-title">{t("discover.resultsHeading", { count: total })}</h2>

              {hasUnmatchedJobs && (
                <div className="panel" role="region" aria-labelledby="discover-match-prompt-title">
                  <h3 id="discover-match-prompt-title">{t("discover.matchPromptTitle")}</h3>
                  <p className="hint">{t("discover.matchPromptBody")}</p>
                  <div className="actions">
                    <button
                      type="button"
                      className="primary"
                      onClick={() => void calculateMatches()}
                      disabled={busy}
                    >
                      {matchingBusy
                        ? t("discover.calculatingMatches")
                        : t("discover.matchPromptCta")}
                    </button>
                  </div>
                </div>
              )}

              {jobs.length === 0 ? (
                <div className="empty">
                  <strong>{t("discover.filteredEmptyTitle")}</strong>
                  <p>{t("discover.filteredEmptyBody")}</p>
                  {hasActiveFilters && (
                    <div className="actions">
                      <button type="button" onClick={handleClearFilters} disabled={busy}>
                        {t("discover.clearFilters")}
                      </button>
                    </div>
                  )}
                </div>
              ) : (
                <ul className="job-grid" role="list">
                  {jobs.map((job) => {
                    const displayTitle = formatDisplayRole(job.title);
                    const hasMatchScore = typeof job.match_score === "number";
                    return (
                      <li key={job.id}>
                        <article className="job-card">
                          <header>
                            <div className="discover-card-badges">
                              <span className={categoryBadgeClass(job.category)}>
                                {categoryLabel(job.category)}
                              </span>
                              {hasMatchScore && (
                                <span className="badge match-badge">
                                  {t("discover.matchBadge", {
                                    score: Math.round(job.match_score as number),
                                  })}
                                </span>
                              )}
                              {job.provenance_state === "browser_user_captured" && (
                                <span className="badge provenance-badge">
                                  {t("matches.provenanceBrowser")}
                                </span>
                              )}
                            </div>
                            <h3>{displayTitle}</h3>
                            <p>{job.company}</p>
                          </header>
                          <dl>
                            <div>
                              <dt>{locale === "en" ? "Location" : "Ubicación"}</dt>
                              <dd>
                                {[job.location, job.country].filter(Boolean).join(", ") ||
                                  t("discover.locationUnknown")}
                              </dd>
                            </div>
                            <div>
                              <dt>{locale === "en" ? "Mode" : "Modalidad"}</dt>
                              <dd>{workplaceLabel(job.workplace_type)}</dd>
                            </div>
                            {job.compensation_text && (
                              <div>
                                <dt>{t("discover.compensationLabel")}</dt>
                                <dd>{job.compensation_text}</dd>
                              </div>
                            )}
                          </dl>
                          <button type="button" onClick={() => setSelected(job)}>
                            {t("discover.viewDetails")}{" "}
                            <span className="visually-hidden">
                              {displayTitle} — {job.company}
                            </span>
                          </button>
                        </article>
                      </li>
                    );
                  })}
                </ul>
              )}

              {total > PAGE_SIZE && (
                <div
                  className="button-row"
                  role="navigation"
                  aria-label={t("discover.paginationAria")}
                >
                  <button
                    type="button"
                    onClick={() => changePage(Math.max(0, offset - PAGE_SIZE))}
                    disabled={busy || offset === 0}
                  >
                    {t("discover.prevPage")}
                  </button>
                  <p className="hint">
                    {t("discover.showingRange", {
                      start: jobs.length ? offset + 1 : 0,
                      end: offset + jobs.length,
                      total,
                    })}
                  </p>
                  <button
                    type="button"
                    onClick={() => changePage(offset + PAGE_SIZE)}
                    disabled={busy || !hasMore}
                  >
                    {t("discover.nextPage")}
                  </button>
                </div>
              )}
            </section>
          )}

          {selected &&
            (() => {
              const descriptionParagraphs = formatJobDescription(selected.description);
              const selectedTitle = formatDisplayRole(selected.title);
              const hasMatchScore = typeof selected.match_score === "number";
              const tailorHref = activeProfileId
                ? `/documents?profile_id=${encodeURIComponent(activeProfileId)}&job_id=${encodeURIComponent(selected.id)}${selected.match_id ? `&match_id=${encodeURIComponent(selected.match_id)}` : ""}`
                : "/documents";
              return (
                <aside className="job-detail" aria-labelledby="job-detail-title">
                  <button type="button" onClick={() => setSelected(null)}>
                    {t("discover.closeDetails")}
                  </button>
                  <div className="discover-card-badges">
                    <span className={categoryBadgeClass(selected.category)}>
                      {categoryLabel(selected.category)}
                    </span>
                    {hasMatchScore && (
                      <span className="badge match-badge">
                        {t("discover.matchBadge", {
                          score: Math.round(selected.match_score as number),
                        })}
                      </span>
                    )}
                    {selected.provenance_state === "browser_user_captured" && (
                      <span className="badge provenance-badge">
                        {t("matches.provenanceBrowser")}
                      </span>
                    )}
                  </div>
                  <h2 id="job-detail-title">{selectedTitle}</h2>
                  <p className="lede">
                    {selected.company} ·{" "}
                    {[selected.location, selected.country].filter(Boolean).join(", ") ||
                      t("discover.locationUnknown")}
                  </p>
                  {descriptionParagraphs.length > 0 ? (
                    descriptionParagraphs.map((paragraph, index) => <p key={index}>{paragraph}</p>)
                  ) : (
                    <p>{t("discover.noDescription")}</p>
                  )}
                  {(selected.compensation_text ||
                    selected.compensation_min ||
                    selected.compensation_max) && (
                    <p>
                      <strong>{t("discover.compensationLabel")}:</strong>{" "}
                      {selected.compensation_text ||
                        `${selected.compensation_min ?? "?"}–${selected.compensation_max ?? "?"} ${selected.currency ?? ""}`}
                    </p>
                  )}
                  <div className="button-row">
                    {activeProfileId && (
                      <Link className="button-link primary" href={tailorHref}>
                        {t("discover.tailorCv")}
                      </Link>
                    )}
                    {activeProfileId &&
                      (hasMatchScore ? (
                        <Link className="button-link" href="/matches">
                          {t("discover.viewMatches")}
                        </Link>
                      ) : (
                        <button
                          type="button"
                          onClick={() => void calculateMatches()}
                          disabled={busy}
                        >
                          {t("discover.calculateMatchesBtn")}
                        </button>
                      ))}
                    {selected.public_job_url && (
                      <a
                        className="button-link"
                        href={selected.public_job_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        {t("discover.openOfficialListing")}
                      </a>
                    )}
                    {selected.application_url &&
                      selected.application_url !== selected.public_job_url && (
                        <a
                          className="button-link"
                          href={selected.application_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {t("discover.openApplication")}
                        </a>
                      )}
                  </div>
                </aside>
              );
            })()}

          <details className="discover-advanced-accordion">
            <summary>
              <span>{t("discover.advancedTitle")}</span>
              <span className="diagnostics-summary-hint">{t("discover.advancedSummary")}</span>
            </summary>

            <div className="discover-advanced-body">
              <section className="source-grid" aria-labelledby="sources-title">
                <h2 id="sources-title">
                  {t("discover.manualSourcesHeading", { count: directSources.length })}
                </h2>

                {curatedSources.some((item) => !item.activated) && (
                  <div className="actions">
                    <button
                      type="button"
                      className="primary"
                      onClick={() => void activateStarterPack()}
                      disabled={busy}
                    >
                      {starterBusy ? t("discover.emptyLoadingCta") : t("discover.emptyCta")}
                    </button>
                  </div>
                )}

                <form aria-labelledby="add-source-title" onSubmit={addSource}>
                  <h3 id="add-source-title">{t("discover.manualAddHeading")}</h3>
                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="source-type">{t("discover.manualProviderLabel")}</label>
                      <select
                        id="source-type"
                        name="source_type"
                        value={sourceType}
                        required
                        onChange={(event) => setSourceType(event.target.value)}
                      >
                        <option value="lever">Lever</option>
                        <option value="greenhouse">Greenhouse</option>
                        <option value="ashby">Ashby</option>
                        <option value="rss">RSS</option>
                        <option value="atom">Atom</option>
                        <option value="superteam">Superteam (Web3)</option>
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="source-label">
                        {sourceType === "rss" ||
                        sourceType === "atom" ||
                        sourceType === "superteam"
                          ? t("discover.manualSourceNameLabel")
                          : t("discover.manualCompanyLabel")}
                      </label>
                      <input
                        id="source-label"
                        name="label"
                        required
                        minLength={1}
                        maxLength={200}
                        placeholder="Stripe"
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="source-identifier">
                        {sourceType === "rss" || sourceType === "atom"
                          ? t("discover.manualFeedUrlLabel")
                          : sourceType === "superteam"
                            ? t("discover.manualSuperteamLabel")
                            : t("discover.manualIdentifierLabel")}
                      </label>
                      <input
                        id="source-identifier"
                        name="source_identifier"
                        required={sourceType !== "superteam"}
                        minLength={sourceType === "superteam" ? 0 : 1}
                        maxLength={2000}
                        autoCorrect="off"
                        spellCheck={false}
                        placeholder={
                          sourceType === "rss" || sourceType === "atom"
                            ? "https://example.com/jobs.xml"
                            : sourceType === "superteam"
                              ? "live"
                              : "https://jobs.lever.co/example"
                        }
                      />
                    </div>
                  </div>
                  <button className="primary" type="submit" disabled={busy}>
                    {t("discover.manualAddSubmit")}
                  </button>
                </form>

                {directSources.length > 0 && (
                  <ul role="list">
                    {directSources.map((source) => (
                      <li key={source.id}>
                        <div>
                          <strong>{source.label}</strong>{" "}
                          <span className="badge">{source.source_type}</span>
                        </div>
                        <p>
                          {source.enabled
                            ? locale === "en"
                              ? "Enabled"
                              : "Habilitada"
                            : locale === "en"
                              ? "Disabled"
                              : "Deshabilitada"}{" "}
                          ·{" "}
                          {source.last_success_at
                            ? new Date(source.last_success_at).toLocaleString()
                            : locale === "en"
                              ? "not synced yet"
                              : "sin sincronizar"}
                        </p>
                        <p className="hint path-code">{source.source_identifier}</p>
                        {source.last_error && (
                          <p className="source-error">
                            {locale === "en" ? "Error: " : "Fallo: "}
                            {source.last_error}
                          </p>
                        )}
                        {source.source_type === "superteam" &&
                          providers &&
                          !providers.superteam_configured && (
                            <p className="source-error">
                              {locale === "en"
                                ? "Superteam is not configured locally; JOBN never simulates listings."
                                : "Superteam no está configurado localmente; JOBN nunca simula ofertas."}
                            </p>
                          )}
                        <div className="field">
                          <label htmlFor={`schedule-${source.id}`}>
                            {t("discover.manualScheduleLabel")}
                          </label>
                          <select
                            id={`schedule-${source.id}`}
                            value={String(source.sync_interval_minutes ?? 0)}
                            disabled={busy}
                            onChange={(event) =>
                              updateSchedule(source, Number(event.target.value))
                            }
                          >
                            <option value="0">{t("discover.scheduleOff")}</option>
                            <option value="60">{t("discover.schedule1h")}</option>
                            <option value="360">{t("discover.schedule6h")}</option>
                            <option value="720">{t("discover.schedule12h")}</option>
                            <option value="1440">{t("discover.schedule24h")}</option>
                          </select>
                        </div>
                        <div className="button-row">
                          <button
                            type="button"
                            onClick={() => syncSource(source)}
                            disabled={
                              busy || !source.enabled || source.source_type === "firecrawl"
                            }
                          >
                            {t("discover.manualSyncBtn")}
                          </button>
                          <button
                            type="button"
                            onClick={() => toggleSource(source)}
                            disabled={busy}
                          >
                            {source.enabled
                              ? t("discover.manualDisableBtn")
                              : t("discover.manualEnableBtn")}
                          </button>
                          <button
                            type="button"
                            onClick={() => deleteSource(source)}
                            disabled={busy}
                          >
                            {t("discover.manualDeleteBtn")}
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="jobs-tools" aria-labelledby="firecrawl-title">
                <form
                  action="/api/v1/jobs/discover/firecrawl"
                  method="post"
                  aria-labelledby="firecrawl-title"
                  onSubmit={firecrawl}
                >
                  <h2 id="firecrawl-title">{t("discover.externalSearchHeading")}</h2>
                  {externalSearchConfigured && (
                    <p className="hint">
                      {locale === "en"
                        ? "External search has already been used in this local workspace; results stay encrypted."
                        : "La búsqueda externa ya se ha usado en este espacio local; sus resultados permanecen cifrados."}
                    </p>
                  )}
                  <p id="firecrawl-warning" className="external-warning">
                    {t("discover.externalSearchWarning")}
                  </p>
                  <div className="field">
                    <label htmlFor="external-query">
                      {t("discover.externalQueryLabel")} <span aria-hidden="true">*</span>
                    </label>
                    <input
                      id="external-query"
                      name="query"
                      required
                      minLength={2}
                      maxLength={300}
                      aria-describedby="firecrawl-warning"
                    />
                  </div>
                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="external-location">
                        {t("discover.externalLocationLabel")}
                      </label>
                      <input id="external-location" name="location" maxLength={150} />
                    </div>
                    <div className="field">
                      <label htmlFor="external-remote">
                        {t("discover.externalRemoteLabel")}
                      </label>
                      <select id="external-remote" name="remote">
                        <option value="any">{t("discover.externalRemoteAny")}</option>
                        <option value="true">{t("discover.workplaceRemote")}</option>
                        <option value="false">{t("discover.workplaceOnsite")}</option>
                      </select>
                    </div>
                  </div>
                  <button className="primary" type="submit" disabled={busy}>
                    {t("discover.externalSubmit")}
                  </button>
                </form>
              </section>
            </div>
          </details>
        </>
      )}
    </div>
  );
}
