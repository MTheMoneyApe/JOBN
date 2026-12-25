"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";

import { localFetch } from "../_lib/local-api";

type RequiredModel = {
  name: string;
  present: boolean;
  role: string;
};

type LoadedModel = {
  name: string;
  size?: number | null;
  digest?: string | null;
};

type LocalAiStatus = {
  ollama: { reachable: boolean; version: string | null; base_url: string };
  installed_models: string[];
  required_models: RequiredModel[];
  loaded_models: LoadedModel[];
  hardware: { ram_total_gib: number; ram_available_gib: number };
  recommendation: { profile: string; models: string[]; reason: string };
  guardrails: { sequential: boolean; keep_alive: number; auto_pull: boolean };
  deterministic_fallback_available: boolean;
  active_pull: PullStatus | null;
};

type InstallGuidance = {
  auto_install: boolean;
  auto_pull: boolean;
  official_url: string;
  listen_address: string;
  approved_models: string[];
  steps: string[];
  notes: string;
};

type PullStatus = {
  pull_id: string;
  model: string;
  state: "queued" | "pulling" | "succeeded" | "failed" | "cancelled";
  status_text: string;
  completed_bytes: number;
  total_bytes: number;
  percent: number | null;
  error: string | null;
};

type LocalAiPanelProps = {
  sessionToken: string;
};

const TERMINAL_PULL_STATES = new Set(["succeeded", "failed", "cancelled"]);

function roleLabel(role: string): string {
  if (role === "generation") return "Generación";
  if (role === "embedding") return "Embeddings";
  return role;
}

function messageFrom(value: unknown, fallback: string): string {
  if (typeof value === "object" && value) {
    const data = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof data.error?.message === "string") return data.error.message;
    if (typeof data.detail === "string") return data.detail;
  }
  return fallback;
}

export function LocalAiPanel({ sessionToken }: LocalAiPanelProps) {
  const headingId = useId();
  const [status, setStatus] = useState<LocalAiStatus | null>(null);
  const [guidance, setGuidance] = useState<InstallGuidance | null>(null);
  const [pull, setPull] = useState<PullStatus | null>(null);
  const [error, setError] = useState("");
  const [busyModel, setBusyModel] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);

  const request = useCallback(
    async (path: string, init: RequestInit = {}) => {
      const headers = new Headers(init.headers);
      headers.set("X-JOBN-Session", sessionToken);
      if (init.body) headers.set("Content-Type", "application/json");
      const response = await localFetch(path, { ...init, headers });
      let payload: unknown = null;
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }
      if (!response.ok) {
        throw new Error(`${messageFrom(payload, "No se pudo completar la operación local.")} (HTTP ${response.status})`);
      }
      return payload;
    },
    [sessionToken],
  );

  const refresh = useCallback(async () => {
    const [nextStatus, nextGuidance] = await Promise.all([
      request("/api/v1/local-ai/status") as Promise<LocalAiStatus>,
      request("/api/v1/local-ai/install-guidance") as Promise<InstallGuidance>,
    ]);
    setStatus(nextStatus);
    setGuidance(nextGuidance);
    if (nextStatus.active_pull) {
      setPull(nextStatus.active_pull);
    }
  }, [request]);

  useEffect(() => {
    void refresh().catch((reason: unknown) => {
      setError(reason instanceof Error ? reason.message : "No se pudo leer el estado de la IA local.");
    });
  }, [refresh]);

  useEffect(() => {
    if (!pull || TERMINAL_PULL_STATES.has(pull.state)) {
      if (pollRef.current !== null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
      return;
    }
    pollRef.current = window.setInterval(() => {
      void (async () => {
        try {
          const next = (await request(`/api/v1/local-ai/pulls/${pull.pull_id}`)) as PullStatus;
          setPull(next);
          if (TERMINAL_PULL_STATES.has(next.state)) {
            await refresh();
          }
        } catch (reason: unknown) {
          setError(reason instanceof Error ? reason.message : "No se pudo consultar el progreso de descarga.");
        }
      })();
    }, 750);
    return () => {
      if (pollRef.current !== null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [pull, refresh, request]);

  async function downloadModel(model: string) {
    setError("");
    setBusyModel(model);
    try {
      const started = (await request("/api/v1/local-ai/pulls", {
        method: "POST",
        body: JSON.stringify({ model }),
      })) as { pull_id: string; model: string; state: PullStatus["state"] };
      setPull({
        pull_id: started.pull_id,
        model: started.model,
        state: started.state,
        status_text: "queued",
        completed_bytes: 0,
        total_bytes: 0,
        percent: null,
        error: null,
      });
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "No se pudo iniciar la descarga.");
    } finally {
      setBusyModel(null);
    }
  }

  async function cancelPull() {
    if (!pull) return;
    setError("");
    try {
      const cancelled = (await request(`/api/v1/local-ai/pulls/${pull.pull_id}/cancel`, {
        method: "POST",
      })) as PullStatus;
      setPull(cancelled);
      await refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "No se pudo cancelar la descarga.");
    }
  }

  const pullActive = pull !== null && !TERMINAL_PULL_STATES.has(pull.state);

  return (
    <section className="local-ai-panel" aria-labelledby={headingId}>
      <h3 id={headingId}>IA local y Ollama</h3>
      <p className="hint">
        JOBN usa modelos locales de forma secuencial. Si Ollama no está disponible, el modo
        determinista sigue funcionando.
      </p>
      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}
      {!status && !error && <progress aria-label="Consultando el runtime de IA local" />}
      {status && (
        <>
          <dl className="status-list">
            <div>
              <dt>Ollama</dt>
              <dd data-state={status.ollama.reachable ? "ok" : "warn"}>
                {status.ollama.reachable
                  ? `Disponible${status.ollama.version ? ` · ${status.ollama.version}` : ""}`
                  : "No detectado"}
              </dd>
            </div>
            <div>
              <dt>RAM</dt>
              <dd>
                {status.hardware.ram_available_gib} GiB libres / {status.hardware.ram_total_gib} GiB
              </dd>
            </div>
            <div>
              <dt>Perfil recomendado</dt>
              <dd>
                {status.recommendation.profile === "deterministic"
                  ? "Modo determinista"
                  : "Secuencial 8 GB"}
              </dd>
            </div>
          </dl>
          <p className="hint">
            {status.recommendation.profile === "deterministic"
              ? "La memoria disponible es justa para modelos locales. JOBN sigue con extracción, matching y documentos deterministas."
              : "Perfil secuencial para 8 GB de RAM: qwen3:1.7b y nomic-embed-text:latest, un modelo local cada vez, keep_alive 0 y sin descargas automáticas."}
          </p>
          <p className="hint">
            Guardarraíles: inferencia secuencial, keep_alive 0, sin descargas automáticas
            (auto_pull: false).
          </p>
          {status.deterministic_fallback_available && (
            <p className="hint">
              El fallback determinista permanece disponible aunque Ollama esté detenido o falle.
            </p>
          )}
          {!status.ollama.reachable && guidance && (
            <div className="local-ai-guidance">
              <h4>Instalar Ollama en este equipo</h4>
              <p>
                Descarga oficial:{" "}
                <a href={guidance.official_url} rel="noreferrer">
                  {guidance.official_url}
                </a>
              </p>
              <ol>
                <li>Abre {guidance.official_url} e instala Ollama en este equipo.</li>
                <li>Inicia Ollama y confirma que escucha solo en {guidance.listen_address}.</li>
                <li>
                  Vuelve a JOBN y pulsa Descargar en cada modelo aprobado. JOBN nunca descarga
                  modelos automáticamente.
                </li>
                <li>Si omites Ollama, JOBN sigue funcionando con fallbacks deterministas locales.</li>
              </ol>
              <p className="hint">
                JOBN nunca ejecuta un instalador ni descarga modelos al arrancar o al consultar el
                estado. Las descargas ocurren solo después de un clic explícito en Descargar.
              </p>
            </div>
          )}
          <ul className="local-ai-models">
            {status.required_models.map((model) => (
              <li key={model.name}>
                <div>
                  <strong>{model.name}</strong>
                  <p>
                    {roleLabel(model.role)} · {model.present ? "Instalado" : "No instalado"}
                  </p>
                </div>
                {!model.present && (
                  <button
                    type="button"
                    onClick={() => void downloadModel(model.name)}
                    disabled={!status.ollama.reachable || pullActive || busyModel !== null}
                  >
                    {busyModel === model.name ? "Iniciando…" : "Descargar"}
                  </button>
                )}
              </li>
            ))}
          </ul>
          {status.loaded_models.length > 0 && (
            <p className="hint">
              En RAM ahora: {status.loaded_models.map((item) => item.name).join(", ")}
            </p>
          )}
          {pull && (
            <div className="local-ai-pull" aria-live="polite">
              <p>
                Descarga de {pull.model}: {pull.status_text} ({pull.state})
              </p>
              <progress
                max={100}
                value={pull.percent ?? 0}
                aria-label={`Progreso de descarga de ${pull.model}`}
              />
              <p className="hint">
                {pull.percent !== null ? `${pull.percent}%` : "Preparando…"}
                {pull.total_bytes > 0
                  ? ` · ${pull.completed_bytes} / ${pull.total_bytes} bytes`
                  : ""}
              </p>
              {pull.error && <p className="hint">{pull.error}</p>}
              {pullActive && (
                <button type="button" onClick={() => void cancelPull()}>
                  Cancelar descarga
                </button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
