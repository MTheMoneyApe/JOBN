"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

import {
  addCompany,
  formatMatchScore,
  parseBoundedInt,
  removeCompany,
  type BurstQueue,
  type BurstQueueItem,
  type BurstSettings,
  type BurstSettingsInput,
} from "../_lib/burst-queue";
import { formatDisplayRole } from "../_lib/display-format";
import { localFetch } from "../_lib/local-api";
import { useI18n } from "./app-preferences-provider";

const VISIBLE_ITEMS = 10;

type Props = {
  token: string;
  profileId: string;
  refreshKey: string;
  busy: boolean;
  stateLabel: (state: string) => string;
  onOpenItem: (item: BurstQueueItem) => void;
};

export function BurstQueuePanel({
  token,
  profileId,
  refreshKey,
  busy,
  stateLabel,
  onOpenItem,
}: Props) {
  const { t } = useI18n();
  const [settings, setSettings] = useState<BurstSettings | null>(null);
  const [queue, setQueue] = useState<BurstQueue | null>(null);
  const [minScore, setMinScore] = useState("75");
  const [dailyLimit, setDailyLimit] = useState("20");
  const [company, setCompany] = useState("");
  const [saving, setSaving] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [error, setError] = useState<"burst.loadError" | "burst.saveError" | "burst.invalid" | null>(null);
  const [saved, setSaved] = useState(false);
  const latestRequest = useRef(0);

  const request = useCallback(
    async <T,>(path: string, body?: BurstSettingsInput): Promise<T> => {
      const response = await localFetch(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/${path}`,
        body
          ? {
              method: "PUT",
              headers: { "X-JOBN-Session": token, "Content-Type": "application/json" },
              body: JSON.stringify(body),
            }
          : { headers: { "X-JOBN-Session": token } },
      );
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json() as Promise<T>;
    },
    [profileId, token],
  );

  const loadQueue = useCallback(async () => {
    const id = ++latestRequest.current;
    const next = await request<BurstQueue>("burst-queue");
    if (id === latestRequest.current) setQueue(next);
  }, [request]);

  const load = useCallback(async () => {
    setError(null);
    try {
      const loaded = await request<BurstSettings>("burst-settings");
      setSettings(loaded);
      setMinScore(String(loaded.min_match_score));
      setDailyLimit(String(loaded.daily_limit));
      await loadQueue();
    } catch {
      setError("burst.loadError");
    }
  }, [request, loadQueue]);

  useEffect(() => {
    void load();
  }, [load]);

  const previousKey = useRef(refreshKey);
  useEffect(() => {
    if (previousKey.current === refreshKey) return;
    previousKey.current = refreshKey;
    loadQueue().catch(() => setError("burst.loadError"));
  }, [refreshKey, loadQueue]);

  async function save(update: BurstSettingsInput): Promise<boolean> {
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      const next = await request<BurstSettings>("burst-settings", update);
      setSettings(next);
      setSaved(true);
      loadQueue().catch(() => setError("burst.loadError"));
      return true;
    } catch {
      setError("burst.saveError");
      return false;
    } finally {
      setSaving(false);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!settings) return;
    const score = parseBoundedInt(minScore, 0, 100);
    const limit = parseBoundedInt(dailyLimit, 1, 100);
    if (score === null || limit === null) {
      setSaved(false);
      setError("burst.invalid");
      return;
    }
    void save({
      min_match_score: score,
      daily_limit: limit,
      excluded_companies: settings.excluded_companies,
    });
  }

  function saveCompanies(companies: string[]): Promise<boolean> {
    if (!settings) return Promise.resolve(false);
    return save({
      min_match_score: settings.min_match_score,
      daily_limit: settings.daily_limit,
      excluded_companies: companies,
    });
  }

  async function handleAddCompany() {
    if (!settings || !company.trim() || saving) return;
    const next = addCompany(settings.excluded_companies, company);
    if (next === settings.excluded_companies || (await saveCompanies(next))) setCompany("");
  }

  const blocked = busy || saving || Boolean(queue?.limit_reached);
  const items = queue ? (showAll ? queue.items : queue.items.slice(0, VISIBLE_ITEMS)) : [];

  return (
    <section className="panel" aria-labelledby="burst-queue-heading">
      <h2 id="burst-queue-heading">{t("burst.heading")}</h2>
      <p>{t("burst.intro")}</p>
      {error ? (
        <div className="error-banner" role="alert">
          {t(error)}{" "}
          {error === "burst.loadError" ? (
            <button type="button" onClick={() => void load()}>
              {t("burst.retry")}
            </button>
          ) : null}
        </div>
      ) : null}
      {!queue && !error ? <p role="status">{t("burst.loading")}</p> : null}

      {queue ? (
        <>
          <div className="actions">
            <span className="status-badge" data-state={queue.limit_reached ? "warn" : undefined}>
              {t("burst.submittedToday", {
                count: queue.submitted_today,
                limit: queue.daily_limit,
              })}
            </span>
            <span className="meta">{t("burst.remaining", { count: queue.remaining_today })}</span>
            <button
              type="button"
              className="primary"
              disabled={blocked || queue.items.length === 0}
              onClick={() => onOpenItem(queue.items[0])}
            >
              {t("burst.next")}
            </button>
          </div>
          {queue.limit_reached ? (
            <div className="dashboard-stale-banner burst-limit" role="alert">
              <p>{t("burst.limitReached")}</p>
            </div>
          ) : null}
        </>
      ) : null}

      {settings ? (
        <form className="compact-form" onSubmit={handleSubmit} noValidate>
          <h3>{t("burst.guardrails")}</h3>
          <div className="actions compact-controls">
            <label>
              {t("burst.minScore")}
              <input
                type="number"
                min={0}
                max={100}
                step={1}
                value={minScore}
                onChange={(event) => setMinScore(event.target.value)}
              />
            </label>
            <label>
              {t("burst.dailyLimit")}
              <input
                type="number"
                min={1}
                max={100}
                step={1}
                value={dailyLimit}
                onChange={(event) => setDailyLimit(event.target.value)}
              />
            </label>
            <button type="submit" disabled={saving}>
              {t("burst.save")}
            </button>
          </div>
          <div className="actions compact-controls">
            <label>
              {t("burst.companyLabel")}
              <input
                value={company}
                maxLength={200}
                onChange={(event) => setCompany(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    void handleAddCompany();
                  }
                }}
              />
            </label>
            <button
              type="button"
              disabled={saving || !company.trim()}
              onClick={() => void handleAddCompany()}
            >
              {t("burst.addCompany")}
            </button>
          </div>
          <div className="actions">
            <strong>{t("burst.excluded")}</strong>
            {settings.excluded_companies.length === 0 ? (
              <span className="meta">{t("burst.noCompanies")}</span>
            ) : (
              settings.excluded_companies.map((name) => (
                <button
                  key={name}
                  type="button"
                  disabled={saving}
                  aria-label={t("burst.removeCompany", { company: name })}
                  onClick={() =>
                    void saveCompanies(removeCompany(settings.excluded_companies, name))
                  }
                >
                  {name} ×
                </button>
              ))
            )}
          </div>
          {saved ? (
            <p className="hint" role="status">
              {t("burst.saved")}
            </p>
          ) : null}
        </form>
      ) : null}

      {queue ? (
        <>
          <h3>{t("burst.listHeading", { count: queue.items.length })}</h3>
          {queue.items.length === 0 ? (
            <p>{t("burst.empty", { score: queue.min_match_score })}</p>
          ) : (
            <ol className="item-list plain-list">
              {items.map((item) => (
                <li className="item" key={item.job_id}>
                  <div>
                    <strong>{formatDisplayRole(item.title)}</strong>
                    <p>
                      {[
                        item.company,
                        item.location,
                        item.application_state ? stateLabel(item.application_state) : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  </div>
                  <div className="actions">
                    <span className="badge match-badge">
                      {t("burst.score", { score: formatMatchScore(item.score) })}
                    </span>
                    {item.eligibility_state === "needs_review" ? (
                      <span className="badge">{t("burst.needsReview")}</span>
                    ) : null}
                    <button
                      type="button"
                      disabled={blocked}
                      aria-label={t(item.application_id ? "burst.openAria" : "burst.prepareAria", {
                        title: item.title,
                        company: item.company,
                      })}
                      onClick={() => onOpenItem(item)}
                    >
                      {t(item.application_id ? "burst.open" : "burst.prepare")}
                    </button>
                  </div>
                </li>
              ))}
            </ol>
          )}
          {!showAll && queue.items.length > VISIBLE_ITEMS ? (
            <button type="button" onClick={() => setShowAll(true)}>
              {t("burst.showAll", { count: queue.items.length })}
            </button>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
