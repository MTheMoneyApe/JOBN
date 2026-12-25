"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";

import { MainNav } from "../_components/main-nav";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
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
  auto_pull: boolean;
  privacy_notice: string;
  human_boundary_notice: string;
};

const QUICK_ACTIONS = [
  { label: "Seguimientos vencidos", prompt: "Prioriza candidaturas activas y seguimientos vencidos" },
  { label: "Preparar entrevista", prompt: "Prepárame para las entrevistas próximas" },
  { label: "Brechas de skills", prompt: "Cuáles son mis skill gaps frente a las ofertas guardadas" },
  { label: "Preparación ATS", prompt: "Revisa mi preparación ATS del CV" },
  { label: "Memoria de carrera", prompt: "Resume mi memoria de carrera" },
] as const;

const MEMORY_CATEGORIES: Memory["category"][] = [
  "goal",
  "preference",
  "constraint",
  "interview",
  "note",
  "other",
];

function messageFrom(value: unknown): string {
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
  return "La operación no pudo completarse.";
}

function runtimeLabel(mode?: string | null, fallback?: string | null): string {
  if (mode === "assisted") return "Local Ollama";
  if (fallback) return "Local Deterministic";
  return "Local Deterministic";
}

function sourceHref(source: GroundedSource): string | null {
  if (!source.href) return null;
  if (source.href.startsWith("/")) return source.href;
  return null;
}

export default function AgentPage() {
  const [token, setToken] = useState("");
  const [status, setStatus] = useState<StorageSecurityStatus | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileId, setProfileId] = useState("");
  const [threads, setThreads] = useState<Thread[]>([]);
  const [threadId, setThreadId] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [memories, setMemories] = useState<Memory[]>([]);
  const [agentStatus, setAgentStatus] = useState<AgentStatus | null>(null);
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
  const [lastRuntime, setLastRuntime] = useState("Local Deterministic");

  const selectedThread = useMemo(
    () => threads.find((item) => item.id === threadId) ?? null,
    [threads, threadId],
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
      throw new Error(`${messageFrom(payload)} (HTTP ${response.status})`);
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
      setLastRuntime(runtimeLabel(lastAssistant?.generation_mode, lastAssistant?.generation_mode));
    } else {
      setMessages([]);
      setLastRuntime("Local Deterministic");
    }
  }

  useEffect(() => {
    void (async () => {
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const storageStatus = await refreshStatus(sessionToken);
        if (!storageStatus.unlocked) return;
        const loaded = await request<Profile[]>("/api/v1/profiles", {}, sessionToken);
        setProfiles(loaded);
        const first = loaded[0]?.id ?? "";
        setProfileId(first);
        if (first) await loadWorkspace(first, sessionToken);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Backend local no disponible.");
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
      setUnlockError(reason instanceof Error ? reason.message : "No se pudo desbloquear.");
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
      setError(reason instanceof Error ? reason.message : "No se pudo cargar el agente.");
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
      setNotice("Conversación local creada.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo crear el hilo.");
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
      setLastRuntime(runtimeLabel(lastAssistant?.generation_mode));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudieron cargar los mensajes.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteThread() {
    if (!threadId) return;
    if (!window.confirm("¿Eliminar este hilo y sus mensajes cifrados?")) return;
    setBusy(true);
    setError("");
    try {
      await request<void>(`/api/v1/career-agent/threads/${threadId}`, {
        method: "DELETE",
        headers: { "X-JOBN-Confirm": "delete-career-agent-thread" },
      });
      setThreadId("");
      await loadWorkspace(profileId);
      setNotice("Hilo eliminado del almacenamiento local.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo eliminar el hilo.");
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
      setLastRuntime(result.runtime_label);
      if (result.fallback_reason) {
        setNotice(
          `Ollama local no estuvo disponible (${result.fallback_reason}). Se usó el modo determinista.`,
        );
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
      setError(reason instanceof Error ? reason.message : "No se pudo enviar el mensaje.");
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
        setNotice("Memoria actualizada en SQLCipher.");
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
        setNotice("Memoria guardada en SQLCipher local.");
      }
      setEditingMemoryId("");
      setMemoryKey("");
      setMemoryValue("");
      await loadWorkspace(profileId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo guardar la memoria.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteMemory(memoryId: string) {
    if (!window.confirm("¿Eliminar esta memoria cifrada?")) return;
    setBusy(true);
    setError("");
    try {
      await request<void>(`/api/v1/career-agent/memories/${memoryId}`, {
        method: "DELETE",
        headers: { "X-JOBN-Confirm": "delete-career-agent-memory" },
      });
      await loadWorkspace(profileId);
      setNotice("Memoria eliminada.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo eliminar la memoria.");
    } finally {
      setBusy(false);
    }
  }

  async function handleClearMemories() {
    if (!profileId) return;
    if (!window.confirm("¿Borrar todas las memorias de carrera de este perfil?")) return;
    setBusy(true);
    setError("");
    try {
      await request<void>(`/api/v1/profiles/${profileId}/career-agent/memories`, {
        method: "DELETE",
        headers: { "X-JOBN-Confirm": "clear-career-agent-memories" },
      });
      await loadWorkspace(profileId);
      setNotice("Memorias de carrera eliminadas.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudieron borrar las memorias.");
    } finally {
      setBusy(false);
    }
  }

  const locked = Boolean(status && !status.unlocked);

  return (
    <>
      <a className="skip-link" href="#agent-heading">
        Saltar al agente
      </a>
      <header className="site-header">
        <Link className="brand" href="/">
          <span className="brand-mark" aria-hidden="true">
            J
          </span>{" "}
          JOBN
        </Link>
        <MainNav current="agent" />
        <div className="privacy-pill">
          <span aria-hidden="true">●</span> SQLCipher local
        </div>
      </header>

      <main className="jobs-shell">
        <header className="jobs-intro">
          <p className="eyebrow">Agente de carrera personal</p>
          <h1 id="agent-heading" tabIndex={-1}>
            Pregunta con evidencia local. Tú decides.
          </h1>
          <p className="lede">
            El agente conversa solo con registros confirmados en SQLCipher. El modo
            predeterminado es determinista y funciona sin Ollama. JOBN nunca inventa
            skills ni envía candidaturas.
          </p>
        </header>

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
              <label htmlFor="agent-profile">Perfil local</label>
              <select
                id="agent-profile"
                value={profileId}
                onChange={(event) => void handleProfileChange(event.target.value)}
              >
                <option value="">Selecciona un perfil</option>
                {profiles.map((profile) => (
                  <option key={profile.id} value={profile.id}>
                    {profile.name}
                  </option>
                ))}
              </select>
            </div>

            <p className="privacy-note">
              {agentStatus?.privacy_notice ??
                "Hilos, mensajes y memoria viven cifrados en SQLCipher en 127.0.0.1."}
            </p>
            <p className="agent-runtime">
              <span className="badge confirmed">{lastRuntime}</span>
              {agentStatus?.ollama_model_available ? (
                <span className="hint">Ollama local detectado; el uso es opcional y nunca auto-descarga modelos.</span>
              ) : (
                <span className="hint">Ollama no está disponible; el fallback determinista permanece activo.</span>
              )}
            </p>

            <div className="agent-layout">
              <section className="agent-panel" aria-labelledby="threads-heading">
                <h2 id="threads-heading">Hilos</h2>
                <div className="button-row">
                  <button type="button" onClick={() => void handleCreateThread()} disabled={busy || !profileId}>
                    Nuevo hilo
                  </button>
                  <button
                    type="button"
                    className="danger-subtle"
                    onClick={() => void handleDeleteThread()}
                    disabled={busy || !threadId}
                  >
                    Eliminar hilo
                  </button>
                </div>
                {threads.length === 0 ? (
                  <p className="empty">No hay conversaciones todavía.</p>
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
                          <span className="meta"> · {thread.message_count} mensajes</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="agent-panel" aria-labelledby="chat-heading">
                <h2 id="chat-heading">{selectedThread?.title ?? "Conversación"}</h2>
                <p className="hint">
                  {agentStatus?.human_boundary_notice ??
                    "JOBN solo usa evidencia local confirmada y nunca envía candidaturas."}
                </p>
                <div className="agent-chips" aria-label="Acciones rápidas">
                  {QUICK_ACTIONS.map((action) => (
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
                  <p className="empty">Envía una pregunta o usa una acción rápida.</p>
                ) : (
                  <ol className="agent-messages">
                    {messages.map((message) => (
                      <li
                        key={message.id}
                        className="agent-message"
                        data-role={message.role}
                      >
                        <strong>{message.role === "user" ? "Tú" : "JOBN"}</strong>
                        {message.generation_mode ? (
                          <span className="badge">
                            {runtimeLabel(message.generation_mode)}
                          </span>
                        ) : null}
                        <p>{message.content}</p>
                        {message.grounded_sources.length > 0 ? (
                          <div className="agent-sources" aria-label="Fuentes locales citadas">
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
                    <label htmlFor="agent-draft">Mensaje</label>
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
                    Usar Ollama local si está disponible
                  </label>
                  <button className="primary" type="submit" disabled={busy || !profileId}>
                    Enviar
                  </button>
                </form>
              </section>

              <section className="agent-panel" aria-labelledby="memory-heading">
                <h2 id="memory-heading">Memoria de carrera cifrada</h2>
                <p className="hint">
                  Indicador de privacidad: estos recuerdos se guardan solo en SQLCipher
                  local. Puedes editarlos o borrarlos cuando quieras.
                </p>
                <form onSubmit={(event) => void handleSaveMemory(event)}>
                  <div className="field">
                    <label htmlFor="memory-category">Categoría</label>
                    <select
                      id="memory-category"
                      value={memoryCategory}
                      onChange={(event) =>
                        setMemoryCategory(event.target.value as Memory["category"])
                      }
                    >
                      {MEMORY_CATEGORIES.map((category) => (
                        <option key={category} value={category}>
                          {category}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="memory-key">Clave</label>
                    <input
                      id="memory-key"
                      value={memoryKey}
                      onChange={(event) => setMemoryKey(event.target.value)}
                      maxLength={120}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="memory-value">Valor</label>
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
                      {editingMemoryId ? "Guardar cambios" : "Añadir memoria"}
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
                        Cancelar edición
                      </button>
                    ) : null}
                  </div>
                </form>
                {memories.length === 0 ? (
                  <p className="empty">No hay memorias guardadas.</p>
                ) : (
                  <ul className="agent-memory-list">
                    {memories.map((memory) => (
                      <li key={memory.id} className="agent-memory-item">
                        <strong>
                          {memory.category}: {memory.key}
                        </strong>
                        <p>{memory.value}</p>
                        <p className="meta">Fuente: {memory.source}</p>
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
                            Editar
                          </button>
                          <button
                            type="button"
                            className="danger-subtle"
                            onClick={() => void handleDeleteMemory(memory.id)}
                          >
                            Eliminar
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
                  Borrar todas las memorias
                </button>
              </section>
            </div>
          </>
        ) : null}
      </main>
    </>
  );
}
