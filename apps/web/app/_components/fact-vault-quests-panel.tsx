"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";

import { useI18n } from "./app-preferences-provider";
import { StorageUnlockPanel, type StorageSecurityStatus } from "./storage-unlock-panel";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type ProfileSummary = { id: string; name: string };
type FactStatus = "confirmed" | "needs_review";
type FactSource = "cv" | "quest" | "user_edit";
type CheckboxPolicy = "auto_fill" | "ask_first" | "never_auto";
type QuestStatus = "pending" | "completed" | "skipped";
type QuestInputKind = "text" | "boolean" | "select";

type ProfileFact = {
  id: string;
  profile_id: string;
  fact_key: string;
  fact_value: string;
  status: FactStatus;
  source: FactSource;
  category: string;
  updated_at: string;
};

type CheckboxRule = {
  id: string;
  profile_id: string;
  field_pattern: string;
  policy: CheckboxPolicy;
  default_value?: string | null;
  fact_key?: string | null;
  label?: string | null;
};

type DailyQuest = {
  id: string;
  profile_id: string;
  quest_date: string;
  quest_type: string;
  fact_key: string;
  title_es: string;
  title_en: string;
  prompt_es: string;
  prompt_en: string;
  input_kind: QuestInputKind;
  xp_reward: number;
  status: QuestStatus;
  answer_value?: string | null;
};

type QuestStats = {
  profile_id: string;
  total_xp: number;
  streak_days: number;
  completed_count: number;
  last_completed_date?: string | null;
};

type TodayQuestsPayload = {
  quest_date: string;
  stats: QuestStats;
  quests: DailyQuest[];
};

export function FactVaultQuestsPanel() {
  const { locale, t } = useI18n();
  const [token, setToken] = useState("");
  const [storageStatus, setStorageStatus] = useState<StorageSecurityStatus | null>(null);
  const [profileId, setProfileId] = useState<string | null>(null);
  const [stats, setStats] = useState<QuestStats | null>(null);
  const [quests, setQuests] = useState<DailyQuest[]>([]);
  const [facts, setFacts] = useState<ProfileFact[]>([]);
  const [rules, setRules] = useState<CheckboxRule[]>([]);
  const [questAnswers, setQuestAnswers] = useState<Record<string, string>>({});
  const [factDrafts, setFactDrafts] = useState<Record<string, string>>({});
  const [newFactKey, setNewFactKey] = useState("");
  const [newFactValue, setNewFactValue] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [unlockError, setUnlockError] = useState("");

  const request = useCallback(
    async <T,>(path: string, init: RequestInit = {}, session = token): Promise<T> => {
      const headers = new Headers(init.headers);
      if (session) headers.set("X-JOBN-Session", session);
      if (init.body && !headers.has("Content-Type")) {
        headers.set("Content-Type", "application/json");
      }
      const response = await localFetch(path, { ...init, headers });
      if (!response.ok) {
        let message = t("vault.errorGeneric");
        try {
          const payload = (await response.json()) as {
            detail?: { error?: { message?: string } } | string;
          };
          if (typeof payload.detail === "string") {
            message = payload.detail;
          } else if (payload.detail?.error?.message) {
            message = payload.detail.error.message;
          }
        } catch {
          /* Keep generic message. */
        }
        throw new Error(message);
      }
      return response.json() as Promise<T>;
    },
    [token, t],
  );

  const loadVaultData = useCallback(
    async (activeProfileId: string, session = token) => {
      const [todayData, loadedFacts, loadedRules] = await Promise.all([
        request<TodayQuestsPayload>(`/api/v1/profiles/${activeProfileId}/quests/today`, {}, session),
        request<ProfileFact[]>(`/api/v1/profiles/${activeProfileId}/vault/facts`, {}, session),
        request<CheckboxRule[]>(`/api/v1/profiles/${activeProfileId}/checkbox-rules`, {}, session),
      ]);
      setStats(todayData.stats);
      setQuests(todayData.quests);
      setFacts(loadedFacts);
      setRules(loadedRules);
      setFactDrafts(
        Object.fromEntries(loadedFacts.map((fact) => [fact.fact_key, fact.fact_value])),
      );
    },
    [request, token],
  );

  useEffect(() => {
    void (async () => {
      setLoading(true);
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const nextStatus = await fetchStorageStatus(sessionToken);
        setStorageStatus(nextStatus);
        if (!nextStatus.unlocked) return;
        const profiles = await request<ProfileSummary[]>("/api/v1/profiles", {}, sessionToken);
        const firstId = profiles[0]?.id ?? null;
        setProfileId(firstId);
        if (firstId) {
          await loadVaultData(firstId, sessionToken);
        }
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : t("vault.errorGeneric"));
      } finally {
        setLoading(false);
      }
    })();
    // Initial mount only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleCompleteQuest(quest: DailyQuest) {
    if (!profileId) return;
    const answer = (questAnswers[quest.id] ?? "").trim();
    if (!answer) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request(`/api/v1/profiles/${profileId}/quests/${quest.id}/complete`, {
        method: "POST",
        body: JSON.stringify({ answer_value: answer }),
      });
      await loadVaultData(profileId);
      setNotice(t("vault.questSavedNotice", { xp: quest.xp_reward }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("vault.errorGeneric"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSkipQuest(quest: DailyQuest) {
    if (!profileId) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request(`/api/v1/profiles/${profileId}/quests/${quest.id}/skip`, {
        method: "POST",
      });
      await loadVaultData(profileId);
      setNotice(t("vault.questSkippedNotice"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("vault.errorGeneric"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveFact(fact: ProfileFact) {
    if (!profileId) return;
    const nextValue = (factDrafts[fact.fact_key] ?? "").trim();
    if (!nextValue) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request(`/api/v1/profiles/${profileId}/facts/${encodeURIComponent(fact.fact_key)}`, {
        method: "PUT",
        body: JSON.stringify({
          fact_value: nextValue,
          status: "confirmed",
          source: "user_edit",
          category: fact.category,
        }),
      });
      await loadVaultData(profileId);
      setNotice(t("vault.factSavedNotice"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("vault.errorGeneric"));
    } finally {
      setBusy(false);
    }
  }

  async function handleAddFact(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profileId) return;
    const key = newFactKey.trim().toLowerCase().replace(/\s+/g, "_");
    const value = newFactValue.trim();
    if (!key || !value) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request(`/api/v1/profiles/${profileId}/facts/${encodeURIComponent(key)}`, {
        method: "PUT",
        body: JSON.stringify({
          fact_value: value,
          status: "confirmed",
          source: "user_edit",
          category: "general",
        }),
      });
      setNewFactKey("");
      setNewFactValue("");
      await loadVaultData(profileId);
      setNotice(t("vault.factSavedNotice"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("vault.errorGeneric"));
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateRule(rule: CheckboxRule, nextPolicy: CheckboxPolicy) {
    if (!profileId) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request(
        `/api/v1/profiles/${profileId}/checkbox-rules/${encodeURIComponent(rule.field_pattern)}`,
        {
          method: "PUT",
          body: JSON.stringify({
            policy: nextPolicy,
            default_value: rule.default_value ?? null,
            fact_key: rule.fact_key ?? null,
            label: rule.label ?? null,
          }),
        },
      );
      await loadVaultData(profileId);
      setNotice(t("vault.ruleSavedNotice"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("vault.errorGeneric"));
    } finally {
      setBusy(false);
    }
  }

  function policyBadgeClass(policy: CheckboxPolicy): string {
    if (policy === "auto_fill") return "badge confirmed";
    if (policy === "never_auto") return "badge rejected";
    return "badge";
  }

  function policyLabel(policy: CheckboxPolicy): string {
    if (policy === "auto_fill") return t("vault.policyAuto");
    if (policy === "never_auto") return t("vault.policyManual");
    return t("vault.policyAsk");
  }

  function sourceLabel(source: FactSource): string {
    if (source === "cv") return t("vault.factSourceCv");
    if (source === "quest") return t("vault.factSourceQuest");
    return t("vault.factSourceEdit");
  }

  if (storageStatus && !storageStatus.unlocked) {
    return (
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
            setUnlockError(reason instanceof Error ? reason.message : t("vault.errorGeneric"));
            setBusy(false);
          }
        }}
      />
    );
  }

  if (loading) {
    return (
      <section className="panel" role="status" aria-live="polite">
        <p>{t("vault.loading")}</p>
        <progress aria-label={t("vault.loading")} />
      </section>
    );
  }

  if (!profileId) {
    return (
      <section className="panel">
        <p className="empty">{t("vault.noProfile")}</p>
      </section>
    );
  }

  return (
    <div className="vault-stack">
      <div className="announcer" role="status" aria-live="polite">
        {notice}
      </div>
      {error && (
        <div className="error-banner" role="alert">
          {error}
        </div>
      )}

      {stats && (
        <section className="quest-stats-bar" aria-label={t("vault.questsHeading")}>
          <div className="quest-stat-pill">
            <span className="hint">{t("vault.streakLabel")}</span>
            <strong>{t("vault.streakDays", { days: stats.streak_days })}</strong>
          </div>
          <div className="quest-stat-pill">
            <span className="hint">{t("vault.xpLabel")}</span>
            <strong>{stats.total_xp} XP</strong>
          </div>
          <div className="quest-stat-pill">
            <span className="hint">{t("vault.completedLabel")}</span>
            <strong>{stats.completed_count}</strong>
          </div>
        </section>
      )}

      <section className="panel" aria-labelledby="vault-quests-heading">
        <h2 id="vault-quests-heading">{t("vault.questsHeading")}</h2>
        <p className="hint">{t("vault.questsIntro")}</p>
        {quests.length === 0 ? (
          <p className="empty">{t("vault.questsEmpty")}</p>
        ) : (
          <div className="item-list">
            {quests.map((quest) => {
              const title = locale === "en" ? quest.title_en : quest.title_es;
              const prompt = locale === "en" ? quest.prompt_en : quest.prompt_es;
              const value = questAnswers[quest.id] ?? "";
              return (
                <article key={quest.id} className="fact">
                  <header>
                    <strong>{title}</strong>
                    <div className="button-row">
                      <span className="badge confirmed">
                        {t("vault.questXpBadge", { xp: quest.xp_reward })}
                      </span>
                      <span
                        className={
                          quest.status === "completed"
                            ? "badge confirmed"
                            : quest.status === "skipped"
                              ? "badge rejected"
                              : "badge"
                        }
                      >
                        {quest.status === "completed"
                          ? t("vault.questStatusCompleted")
                          : quest.status === "skipped"
                            ? t("vault.questStatusSkipped")
                            : t("vault.questStatusPending")}
                      </span>
                    </div>
                  </header>
                  <p className="meta">{prompt}</p>
                  {quest.status === "pending" ? (
                    <div className="vault-quest-form">
                      {quest.input_kind === "boolean" ? (
                        <div className="button-row" role="group" aria-label={title}>
                          <button
                            type="button"
                            className="discover-chip"
                            aria-pressed={value === "true"}
                            disabled={busy}
                            onClick={() =>
                              setQuestAnswers((prev) => ({ ...prev, [quest.id]: "true" }))
                            }
                          >
                            {t("vault.questYes")}
                          </button>
                          <button
                            type="button"
                            className="discover-chip"
                            aria-pressed={value === "false"}
                            disabled={busy}
                            onClick={() =>
                              setQuestAnswers((prev) => ({ ...prev, [quest.id]: "false" }))
                            }
                          >
                            {t("vault.questNo")}
                          </button>
                        </div>
                      ) : (
                        <input
                          type="text"
                          value={value}
                          onChange={(event) =>
                            setQuestAnswers((prev) => ({
                              ...prev,
                              [quest.id]: event.target.value,
                            }))
                          }
                          placeholder={t("vault.questAnswerPlaceholder")}
                          aria-label={title}
                          disabled={busy}
                        />
                      )}
                      <div className="button-row">
                        <button
                          type="button"
                          className="primary"
                          disabled={busy || !value.trim()}
                          onClick={() => void handleCompleteQuest(quest)}
                        >
                          {t("vault.questSaveBtn", { xp: quest.xp_reward })}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleSkipQuest(quest)}
                        >
                          {t("vault.questSkipBtn")}
                        </button>
                      </div>
                    </div>
                  ) : (
                    quest.answer_value && <p className="fact-value">{quest.answer_value}</p>
                  )}
                </article>
              );
            })}
          </div>
        )}
      </section>

      <section className="panel" aria-labelledby="vault-facts-heading">
        <h2 id="vault-facts-heading">{t("vault.factsHeading")}</h2>
        <p className="hint">{t("vault.factsIntro")}</p>
        {facts.length === 0 ? (
          <p className="empty">{t("vault.factsEmpty")}</p>
        ) : (
          <div className="item-list">
            {facts.map((fact) => (
              <article key={fact.id} className="fact">
                <header>
                  <strong>{fact.fact_key}</strong>
                  <div className="button-row">
                    <span className={fact.status === "confirmed" ? "badge confirmed" : "badge"}>
                      {fact.status === "confirmed"
                        ? t("vault.factStatusConfirmed")
                        : t("vault.factStatusReview")}
                    </span>
                    <span className="badge">{sourceLabel(fact.source)}</span>
                  </div>
                </header>
                <div className="vault-inline-row">
                  <input
                    type="text"
                    value={factDrafts[fact.fact_key] ?? ""}
                    onChange={(event) =>
                      setFactDrafts((prev) => ({
                        ...prev,
                        [fact.fact_key]: event.target.value,
                      }))
                    }
                    aria-label={fact.fact_key}
                    disabled={busy}
                  />
                  <button
                    type="button"
                    disabled={busy || !(factDrafts[fact.fact_key] ?? "").trim()}
                    onClick={() => void handleSaveFact(fact)}
                  >
                    {t("vault.factSaveBtn")}
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}

        <form className="vault-add-form" onSubmit={handleAddFact}>
          <h3>{t("vault.factAddHeading")}</h3>
          <div className="vault-inline-row">
            <input
              type="text"
              value={newFactKey}
              onChange={(event) => setNewFactKey(event.target.value)}
              placeholder={t("vault.factKeyPlaceholder")}
              aria-label={t("vault.factKeyLabel")}
              disabled={busy}
            />
            <input
              type="text"
              value={newFactValue}
              onChange={(event) => setNewFactValue(event.target.value)}
              placeholder={t("vault.factValuePlaceholder")}
              aria-label={t("vault.factValueLabel")}
              disabled={busy}
            />
            <button
              type="submit"
              className="primary"
              disabled={busy || !newFactKey.trim() || !newFactValue.trim()}
            >
              {t("vault.factAddBtn")}
            </button>
          </div>
        </form>
      </section>

      <section className="panel" aria-labelledby="vault-rules-heading">
        <h2 id="vault-rules-heading">{t("vault.rulesHeading")}</h2>
        <p className="hint">{t("vault.rulesIntro")}</p>
        <div className="item-list">
          {rules.map((rule) => (
            <article key={rule.id} className="item">
              <div>
                <strong>{rule.label || rule.field_pattern}</strong>
                <p className="meta">{rule.field_pattern}</p>
              </div>
              <div className="button-row">
                <span className={policyBadgeClass(rule.policy)}>{policyLabel(rule.policy)}</span>
                <select
                  aria-label={`${t("vault.rulePolicyLabel")} ${rule.field_pattern}`}
                  value={rule.policy}
                  disabled={busy}
                  onChange={(event) =>
                    void handleUpdateRule(rule, event.target.value as CheckboxPolicy)
                  }
                >
                  <option value="auto_fill">{t("vault.policyAuto")}</option>
                  <option value="ask_first">{t("vault.policyAsk")}</option>
                  <option value="never_auto">{t("vault.policyManual")}</option>
                </select>
              </div>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
