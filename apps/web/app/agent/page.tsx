"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";

import { useI18n, type TranslateFn } from "../_components/app-preferences-provider";
import { LocalAiPanel } from "../_components/local-ai-panel";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { formatDisplayName } from "../_lib/display-format";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type Profile = { id: string; name: string };
type GroundedSource = {
  source_id: string;
  kind: string;
  label: string;
  href?: string | null;
  excerpt?: string | null;
};
type Thread = {
  id: string;
  profile_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
};
type Message = {
  id: string;
  thread_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  generation_mode?: "deterministic" | "assisted" | "deterministic_fallback" | null;
  grounded_sources: GroundedSource[];
  created_at: string;
};
type Memory = {
  id: string;
  profile_id: string;
  category: "goal" | "preference" | "constraint" | "interview" | "note" | "other";
  key: string;
  value: string;
  source: string;
  created_at: string;
  updated_at: string;
};
type AgentStatus = {
  profile_id: string;
  runtime_mode: string;
  runtime_label: string;
  ollama_reachable: boolean;
  ollama_model_available: boolean;
  model_name: string;
  privacy_notice: string;
  human_boundary_notice: string;
};
type LocalAiOverview = {
  ollama?: { reachable?: boolean };
  required_models?: Array<{ present?: boolean }>;
};

const MEMORY_CATEGORIES: Memory["category"][] = [
  "goal",
  "preference",
  "constraint",
  "interview",
  "note",
  "other",
];

function memoryCategoryLabel(category: Memory["category"], t: TranslateFn): string {
  switch (category) {
    case "goal":
      return t("agent.memoryCatGoal");
    case "preference":
      return t("agent.memoryCatPreference");
    case "constraint":
      return t("agent.memoryCatConstraint");
    case "interview":
      return t("agent.memoryCatInterview");
    case "note":
      return t("agent.memoryCatNote");
    case "other":
      return t("agent.memoryCatOther");
  }
}

function messageFrom(value: unknown, fallback: string): string {
  if (typeof value === "object" && value) {
    const payload = value as {
      detail?: unknown;
      error?: { message?: unknown };
    };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
    if (typeof payload.detail === "object" && payload.detail) {
      const nested = payload.detail as { error?: { message?: unknown } };
      if (typeof nested.error?.message === "string") return nested.error.message;
    }
  }
  return fallback;
}

function isAssistedMode(mode?: string | null): boolean {
  return mode === "assisted";
}

function sourceHref(source: GroundedSource): string | null {
  if (!source.href) return null;
  if (source.href.startsWith("/")) return source.href;
  return null;
}

export default function AgentPage() {
  const { t } = useI18n();
  const [token, setToken] = useState("");
  const [status, setStatus] = useState<StorageSecurityStatus | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileId, setProfileId] = useState("");
  const [threads, setThreads] = useState<Thread[]>([]);
  const [threadId, setThreadId] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [memories, setMemories] = useState<Memory[]>([]);
  const [agentStatus, setAgentStatus] = useState<AgentStatus | null>(null);
  const [localAiOverview, setLocalAiOverview] = useState<LocalAiOverview | null>(null);
  const [draft, setDraft] = useState("");
  const [useAi, setUseAi] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [unlockError, setUnlockError] = useState("");
  const [memoryCategory, setMemoryCategory] = useState<Memory["category"]>("goal");
  const [memoryKey, setMemoryKey] = useState("");
  const [memoryValue, setMemoryValue] = useState("");
  const [editingMemoryId, setEditingMemoryId] = useState("");
  const [lastRuntimeAssisted, setLastRuntimeAssisted] = useState(false);

  const selectedThread = useMemo(
    () => threads.find((item) => item.id === threadId) ?? null,
    [threads, threadId],
  );

  const quickActions = useMemo(
    () => [
      { label: t("agent.quickFollowups"), prompt: t("agent.quickFollowupsPrompt") },
      { label: t("agent.quickInterview"), prompt: t("agent.quickInterviewPrompt") },
      { label: t("agent.quickGaps"), prompt: t("agent.quickGapsPrompt") },
      { label: t("agent.quickAts"), prompt: t("agent.quickAtsPrompt") },
      { label: t("agent.quickMemory"), prompt: t("agent.quickMemoryPrompt") },
    ],
    [t],
  );

  async function request<T>(path: string, init: RequestInit = {}, session = token): Promise<T> {
    const headers = new Headers(init.headers);
    if (session) headers.set("X-JOBN-Session", session);
    if (init.body && !(init.body instanceof FormData)) {
      headers.set("Content-Type", "application/json");
    }
    const response = await localFetch(path, { ...init, headers });
    if (!response.ok) {
      let payload: unknown = null;
      try {
        payload = await response.json();
      } catch {
        /* HTTP status remains explicit. */
      }
      throw new Error(
        `${messageFrom(payload, t("agent.errorOperation"))} (HTTP ${response.status})`,
      );
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }

  async function refreshStatus(session = token) {
    const next = await fetchStorageStatus(session);
    setStatus(next);
    return next;
  }

  async function loadWorkspace(nextProfileId: string, session = token) {
    if (!nextProfileId) {
      setThreads([]);
      setMessages([]);
      setMemories([]);
      setAgentStatus(null);
      setThreadId("");
      return;
    }
    const [nextThreads, nextMemories, nextStatus] = await Promise.all([
      request<Thread[]>(`/api/v1/profiles/${nextProfileId}/career-agent/threads`, {}, session),
      request<Memory[]>(`/api/v1/profiles/${nextProfileId}/career-agent/memories`, {}, session),
      request<AgentStatus>(`/api/v1/profiles/${nextProfileId}/career-agent/status`, {}, session),
    ]);
    setThreads(nextThreads);
    setMemories(nextMemories);
    setAgentStatus(nextStatus);
    const nextThreadId = nextThreads.some((item) => item.id === threadId)
      ? threadId
      : (nextThreads[0]?.id ?? "");
    setThreadId(nextThreadId);
    if (nextThreadId) {
      const nextMessages = await request<Message[]>(
        `/api/v1/career-agent/threads/${nextThreadId}/messages`,
        {},
        session,
      );
      setMessages(nextMessages);
      const lastAssistant = [...nextMessages].reverse().find((item) => item.role === "assistant");
      setLastRuntimeAssisted(isAssistedMode(lastAssistant?.generation_mode));
    } else {
      setMessages([]);
      setLastRuntimeAssisted(false);
    }
  }

  useEffect(() => {
    void (async () => {
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const [storageStatus, aiStatus] = await Promise.all([
          refreshStatus(sessionToken),
          request<LocalAiOverview>("/api/v1/local-ai/status", {}, sessionToken).catch(() => null),
        ]);
        setLocalAiOverview(aiStatus);
        if (!storageStatus.unlocked) return;
        const loaded = await request<Profile[]>("/api/v1/profiles", {}, sessionToken);
        setProfiles(loaded);
        const first = loaded[0]?.id ?? "";
        setProfileId(first);
        if (first) await loadWorkspace(first, sessionToken);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : t("dashboard.backendUnavailable"));
      }
    })();
    // Initial local session bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleUnlock(passphrase?: string) {
    setUnlockError("");
    try {
      await unlockStorage(token, passphrase);
      const storageStatus = await refreshStatus(token);
      if (!storageStatus.unlocked) return;
      const loaded = await request<Profile[]>("/api/v1/profiles", {}, token);
      setProfiles(loaded);
      const first = loaded[0]?.id ?? "";
      setProfileId(first);
      if (first) await loadWorkspace(first, token);
    } catch (reason) {
      setUnlockError(reason instanceof Error ? reason.message : t("agent.errorUnlock"));
    }
  }

  async function handleProfileChange(nextProfileId: string) {
    setProfileId(nextProfileId);
    setError("");
    setNotice("");
    setBusy(true);
    try {
      await loadWorkspace(nextProfileId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("agent.errorLoad"));
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateThread() {
    if (!profileId) return;
    setBusy(true);
    setError("");
    try {
      const created = await request<Thread>(
        `/api/v1/profiles/${profileId}/career-agent/threads`,
        { method: "POST", body: JSON.stringify({}) },
      );
      await loadWorkspace(profileId);
      setThreadId(created.id);
      setMessages([]);
      setNotice(t("agent.noticeThreadCreated"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("agent.errorCreateThread"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSelectThread(nextThreadId: string) {
    setThreadId(nextThreadId);
    setBusy(true);
    setError("");
    try {
      const nextMessages = await request<Message[]>(
        `/api/v1/career-agent/threads/${nextThreadId}/messages`,
      );
      setMessages(nextMessages);
      const lastAssistant = [...nextMessages].reverse().find((item) => item.role === "assistant");
      setLastRuntimeAssisted(isAssistedMode(lastAssistant?.generation_mode));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("agent.errorLoadMessages"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteThread() {
    if (!threadId) return;
    if (!window.confirm(t("agent.confirmDeleteThread"))) return;
    setBusy(true);
    setError("");
    try {
      await request<void>(`/api/v1/career-agent/threads/${threadId}`, {
        method: "DELETE",
        headers: { "X-JOBN-Confirm": "delete-career-agent-thread" },
      });
      setThreadId("");
      await loadWorkspace(profileId);
      setNotice(t("agent.noticeThreadDeleted"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("agent.errorDeleteThread"));
    } finally {
      setBusy(false);
    }
  }

  async function sendPrompt(content: string) {
    const text = content.trim();
    if (!text) return;
    setBusy(true);
    setError("");
    try {
      let activeThreadId = threadId;
      if (!activeThreadId) {
        const created = await request<Thread>(
          `/api/v1/profiles/${profileId}/career-agent/threads`,
          { method: "POST", body: JSON.stringify({ title: text.slice(0, 80) }) },
        );
        activeThreadId = created.id;
        setThreadId(created.id);
      }
      const result = await request<{
        assistant_message: Message;
        runtime_label: string;
        fallback_reason?: string | null;
      }>(`/api/v1/career-agent/threads/${activeThreadId}/messages`, {
        method: "POST",
        body: JSON.stringify({ content: text, use_ai: useAi }),
      });
      setDraft("");
      setLastRuntimeAssisted(isAssistedMode(result.assistant_message?.generation_mode));
      if (result.fallback_reason) {
        setNotice(t("agent.fallbackNotice"));
      } else {
        setNotice("");
      }
      await loadWorkspace(profileId);
      setThreadId(activeThreadId);
      const nextMessages = await request<Message[]>(
        `/api/v1/career-agent/threads/${activeThreadId}/messages`,
      );
      setMessages(nextMessages);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("agent.errorSend"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await sendPrompt(draft);
  }

  async function handleSaveMemory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profileId) return;
    setBusy(true);
    setError("");
    try {
      if (editingMemoryId) {
        await request<Memory>(`/api/v1/career-agent/memories/${editingMemoryId}`, {
          method: "PATCH",
          body: JSON.stringify({
            category: memoryCategory,
            key: memoryKey,
            value: memoryValue,
          }),
        });
        setNotice(t("agent.memoryUpdated"));
      } else {
        await request<Memory>(`/api/v1/profiles/${profileId}/career-agent/memories`, {
          method: "POST",
          body: JSON.stringify({
            category: memoryCategory,
            key: memoryKey,
            value: memoryValue,
            source: "user",
          }),
        });
        setNotice(t("agent.memorySaved"));
      }
      setEditingMemoryId("");
      setMemoryKey("");
      setMemoryValue("");
      await loadWorkspace(profileId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("agent.errorSaveMemory"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteMemory(memoryId: string) {
    if (!window.confirm(t("agent.confirmDeleteMemory"))) return;
    setBusy(true);
    setError("");
    try {
      await request<void>(`/api/v1/career-agent/memories/${memoryId}`, {
        method: "DELETE",
        headers: { "X-JOBN-Confirm": "delete-career-agent-memory" },
      });
      await loadWorkspace(profileId);
      setNotice(t("agent.noticeMemoryDeleted"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("agent.errorDeleteMemory"));
    } finally {
      setBusy(false);
    }
  }

  async function handleClearMemories() {
    if (!profileId) return;
    if (!window.confirm(t("agent.confirmClearMemories"))) return;
    setBusy(true);
    setError("");
    try {
      await request<void>(`/api/v1/profiles/${profileId}/career-agent/memories`, {
        method: "DELETE",
        headers: { "X-JOBN-Confirm": "clear-career-agent-memories" },
      });
      await loadWorkspace(profileId);
      setNotice(t("agent.noticeMemoriesCleared"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("agent.errorClearMemories"));
    } finally {
      setBusy(false);
    }
  }

  const locked = Boolean(status && !status.unlocked);
  const aiReachable = Boolean(agentStatus?.ollama_reachable || localAiOverview?.ollama?.reachable);
  const aiModelReady = Boolean(
    agentStatus?.ollama_model_available ||
      (localAiOverview?.ollama?.reachable &&
        localAiOverview.required_models?.some((item) => item.present)),
  );
  const aiStateLabel = aiModelReady
    ? t("agent.cardAiReady")
    : aiReachable
      ? t("agent.cardAiStandby")
      : t("agent.cardAiNotInstalled");
  const aiStateDesc = aiModelReady
    ? t("agent.cardAiReadyDesc")
    : aiReachable
      ? t("agent.cardAiStandbyDesc")
      : t("agent.cardAiNotInstalledDesc");

  return (
    <div className="jobs-shell">
      <header className="jobs-intro">
        <p className="eyebrow">{t("agent.engineSectionKicker")}</p>
        <h1 id="agent-heading" tabIndex={-1}>
          {t("agent.title")}
        </h1>
        <p className="lede">{t("agent.subtitle")}</p>
      </header>

      <section className="work-grid three" aria-label={t("agent.statusCardsAria")}>
        <article className="work-card">
          <div className="engine-status-head">
            <h2>{t("agent.cardPrivacyTitle")}</h2>
            <span className="badge confirmed">{t("agent.cardPrivacyBadge")}</span>
          </div>
          <p className="work-card-sub">{t("agent.cardPrivacyDesc")}</p>
        </article>

        <article className="work-card">
          <div className="engine-status-head">
            <h2>{t("agent.cardDeterministicTitle")}</h2>
            <span className="badge confirmed">{t("agent.cardDeterministicBadge")}</span>
          </div>
          <p className="work-card-sub">{t("agent.cardDeterministicDesc")}</p>
        </article>

        <article className="work-card">
          <div className="engine-status-head">
            <h2>{t("agent.cardAiTitle")}</h2>
            <span className={aiModelReady ? "badge confirmed" : "badge"}>{aiStateLabel}</span>
          </div>
          <p className="work-card-sub">{aiStateDesc}</p>
        </article>
      </section>

      <section className="safe-mode-card" aria-labelledby="safe-mode-heading">
        <h2 id="safe-mode-heading">{t("agent.safeModeTitle")}</h2>
        <p>{t("agent.safeModeSubtitle")}</p>
        <ul className="safe-mode-list" role="list">
          <li>
            <span className="safe-mode-check" aria-hidden="true">
              ✓
            </span>
            <span>{t("agent.safeModeItem1")}</span>
          </li>
          <li>
            <span className="safe-mode-check" aria-hidden="true">
              ✓
            </span>
            <span>{t("agent.safeModeItem2")}</span>
          </li>
          <li>
            <span className="safe-mode-check" aria-hidden="true">
              ✓
            </span>
            <span>{t("agent.safeModeItem3")}</span>
          </li>
          <li>
            <span className="safe-mode-check" aria-hidden="true">
              ✓
            </span>
            <span>{t("agent.safeModeItem4")}</span>
          </li>
        </ul>
      </section>

      {locked ? (
        <StorageUnlockPanel
          status={status}
          busy={busy}
          error={unlockError}
          onUnlock={handleUnlock}
        />
      ) : null}

      {error ? (
        <p className="error-banner" role="alert">
          {error}
        </p>
      ) : null}
      {notice ? (
        <p className="announcer" role="status">
          {notice}
        </p>
      ) : null}

      {!locked ? (
        <>
          <div className="field">
            <label htmlFor="agent-profile">{t("agent.profileLabel")}</label>
            <select
              id="agent-profile"
              value={profileId}
              onChange={(event) => void handleProfileChange(event.target.value)}
            >
              <option value="">{t("agent.profilePlaceholder")}</option>
              {profiles.map((profile) => (
                <option key={profile.id} value={profile.id}>
                  {formatDisplayName(profile.name)}
                </option>
              ))}
            </select>
          </div>

          <p className="privacy-note">{t("agent.privacyNotice")}</p>
          <p className="agent-runtime">
            <span className="badge confirmed">
              {lastRuntimeAssisted ? t("agent.runtimeAi") : t("agent.runtimeSafe")}
            </span>
            {aiModelReady ? (
              <span className="hint">{t("agent.statusReadyHint")}</span>
            ) : (
              <span className="hint">{t("agent.statusSafeHint")}</span>
            )}
          </p>

          <div className="agent-layout">
            <section className="agent-panel" aria-labelledby="threads-heading">
              <h2 id="threads-heading">{t("agent.threadsHeading")}</h2>
              <div className="button-row">
                <button
                  type="button"
                  onClick={() => void handleCreateThread()}
                  disabled={busy || !profileId}
                >
                  {t("agent.newThread")}
                </button>
                <button
                  type="button"
                  className="danger-subtle"
                  onClick={() => void handleDeleteThread()}
                  disabled={busy || !threadId}
                >
                  {t("agent.deleteThread")}
                </button>
              </div>
              {threads.length === 0 ? (
                <p className="empty">{t("agent.threadsEmpty")}</p>
              ) : (
                <ul className="agent-thread-list">
                  {threads.map((thread) => (
                    <li key={thread.id}>
                      <button
                        type="button"
                        aria-current={thread.id === threadId}
                        onClick={() => void handleSelectThread(thread.id)}
                      >
                        {thread.title}
                        <span className="meta">
                          {" "}
                          · {t("agent.threadMessages", { count: thread.message_count })}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="agent-panel" aria-labelledby="chat-heading">
              <h2 id="chat-heading">{selectedThread?.title ?? t("agent.chatFallbackTitle")}</h2>
              <p className="hint">{t("agent.humanBoundary")}</p>
              <div className="agent-chips" aria-label={t("agent.quickActionsAria")}>
                {quickActions.map((action) => (
                  <button
                    key={action.label}
                    type="button"
                    className="agent-chip"
                    disabled={busy || !profileId}
                    onClick={() => void sendPrompt(action.prompt)}
                  >
                    {action.label}
                  </button>
                ))}
              </div>
              {messages.length === 0 ? (
                <p className="empty">{t("agent.messagesEmpty")}</p>
              ) : (
                <ol className="agent-messages">
                  {messages.map((message) => (
                    <li key={message.id} className="agent-message" data-role={message.role}>
                      <strong>{message.role === "user" ? t("agent.roleUser") : "JOBN"}</strong>
                      {message.generation_mode ? (
                        <span className="badge">
                          {isAssistedMode(message.generation_mode)
                            ? t("agent.runtimeAi")
                            : t("agent.runtimeSafe")}
                        </span>
                      ) : null}
                      <p>{message.content}</p>
                      {message.grounded_sources.length > 0 ? (
                        <div className="agent-sources" aria-label={t("agent.sourcesAria")}>
                          {message.grounded_sources.map((source) => {
                            const href = sourceHref(source);
                            const label = `${source.kind}: ${source.label}`;
                            return href ? (
                              <Link key={source.source_id} href={href}>
                                {label}
                              </Link>
                            ) : (
                              <span key={source.source_id}>{label}</span>
                            );
                          })}
                        </div>
                      ) : null}
                    </li>
                  ))}
                </ol>
              )}
              <form onSubmit={(event) => void handleSend(event)}>
                <div className="field">
                  <label htmlFor="agent-draft">{t("agent.messageLabel")}</label>
                  <textarea
                    id="agent-draft"
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    rows={4}
                    maxLength={4000}
                    required
                  />
                </div>
                <label className="checks">
                  <input
                    type="checkbox"
                    checked={useAi}
                    onChange={(event) => setUseAi(event.target.checked)}
                  />
                  {t("agent.useLocalAiLabel")}
                </label>
                <button className="primary" type="submit" disabled={busy || !profileId}>
                  {t("agent.sendCta")}
                </button>
              </form>
            </section>

            <section className="agent-panel" aria-labelledby="memory-heading">
              <h2 id="memory-heading">{t("agent.memoryHeading")}</h2>
              <p className="hint">{t("agent.memoryPrivacyHint")}</p>
              <form onSubmit={(event) => void handleSaveMemory(event)}>
                <div className="field">
                  <label htmlFor="memory-category">{t("agent.memoryCategory")}</label>
                  <select
                    id="memory-category"
                    value={memoryCategory}
                    onChange={(event) =>
                      setMemoryCategory(event.target.value as Memory["category"])
                    }
                  >
                    {MEMORY_CATEGORIES.map((category) => (
                      <option key={category} value={category}>
                        {memoryCategoryLabel(category, t)}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="memory-key">{t("agent.memoryKey")}</label>
                  <input
                    id="memory-key"
                    value={memoryKey}
                    onChange={(event) => setMemoryKey(event.target.value)}
                    maxLength={120}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="memory-value">{t("agent.memoryValue")}</label>
                  <textarea
                    id="memory-value"
                    value={memoryValue}
                    onChange={(event) => setMemoryValue(event.target.value)}
                    rows={3}
                    maxLength={4000}
                    required
                  />
                </div>
                <div className="button-row">
                  <button className="primary" type="submit" disabled={busy || !profileId}>
                    {editingMemoryId ? t("agent.memorySaveEdit") : t("agent.memoryAdd")}
                  </button>
                  {editingMemoryId ? (
                    <button
                      type="button"
                      onClick={() => {
                        setEditingMemoryId("");
                        setMemoryKey("");
                        setMemoryValue("");
                      }}
                    >
                      {t("agent.memoryCancelEdit")}
                    </button>
                  ) : null}
                </div>
              </form>
              {memories.length === 0 ? (
                <p className="empty">{t("agent.memoryEmpty")}</p>
              ) : (
                <ul className="agent-memory-list">
                  {memories.map((memory) => (
                    <li key={memory.id} className="agent-memory-item">
                      <strong>
                        {memoryCategoryLabel(memory.category, t)}: {memory.key}
                      </strong>
                      <p>{memory.value}</p>
                      <p className="meta">{t("agent.memorySource", { source: memory.source })}</p>
                      <div className="button-row">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingMemoryId(memory.id);
                            setMemoryCategory(memory.category);
                            setMemoryKey(memory.key);
                            setMemoryValue(memory.value);
                          }}
                        >
                          {t("agent.memoryEdit")}
                        </button>
                        <button
                          type="button"
                          className="danger-subtle"
                          onClick={() => void handleDeleteMemory(memory.id)}
                        >
                          {t("agent.memoryDelete")}
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              <button
                type="button"
                className="danger"
                onClick={() => void handleClearMemories()}
                disabled={busy || memories.length === 0}
              >
                {t("agent.memoryClearAll")}
              </button>
            </section>
          </div>
        </>
      ) : null}

      {token ? (
        <section className="panel" aria-labelledby="local-ai-engine-heading">
          <h2 id="local-ai-engine-heading">{t("localAi.title")}</h2>
          <p>{t("agent.engineSectionIntro")}</p>
          <LocalAiPanel sessionToken={token} />
        </section>
      ) : null}
    </div>
  );
}
