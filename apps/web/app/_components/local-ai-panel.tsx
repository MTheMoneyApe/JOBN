"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";

import { useI18n, type TranslateFn } from "./app-preferences-provider";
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
  deterministic_fallback_available: boolean;
  active_pull: PullStatus | null;
};

type InstallGuidance = {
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

function humanRoleTitle(role: string, t: TranslateFn): string {
  if (role === "generation") return t("localAi.roleWriting");
  if (role === "embedding") return t("localAi.roleSemantic");
  return t("localAi.roleOther");
}

function humanModelTitle(
  modelName: string,
  requiredModels: RequiredModel[] | undefined,
  t: TranslateFn,
): string {
  const matched = requiredModels?.find((item) => item.name === modelName);
  if (matched) return humanRoleTitle(matched.role, t);
  if (modelName.toLowerCase().includes("embed")) return t("localAi.roleSemantic");
  return t("localAi.roleWriting");
}

function pullStateLabel(state: PullStatus["state"], t: TranslateFn): string {
  switch (state) {
    case "queued":
      return t("localAi.pullStateQueued");
    case "pulling":
      return t("localAi.pullStatePulling");
    case "succeeded":
      return t("localAi.pullStateSucceeded");
    case "failed":
      return t("localAi.pullStateFailed");
    case "cancelled":
      return t("localAi.pullStateCancelled");
  }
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
  const { t } = useI18n();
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
        throw new Error(`${messageFrom(payload, t("dashboard.unexpectedError"))} (HTTP ${response.status})`);
      }
      return payload;
    },
    [sessionToken, t],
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
      setError(reason instanceof Error ? reason.message : t("localAi.errorStatus"));
    });
  }, [refresh, t]);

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
          setError(reason instanceof Error ? reason.message : t("localAi.errorPullProgress"));
        }
      })();
    }, 750);
    return () => {
      if (pollRef.current !== null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [pull, refresh, request, t]);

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
      setError(reason instanceof Error ? reason.message : t("localAi.errorStartPull"));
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
      setError(reason instanceof Error ? reason.message : t("localAi.errorCancelPull"));
    }
  }

  const pullActive = pull !== null && !TERMINAL_PULL_STATES.has(pull.state);

  return (
    <section className="local-ai-panel" aria-labelledby={headingId}>
      <h3 id={headingId}>{t("localAi.title")}</h3>
      <p className="hint">{t("localAi.intro")}</p>
      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}
      {!status && !error && <progress aria-label={t("localAi.loading")} />}
      {status && (
        <>
          <dl className="status-list">
            <div>
              <dt>{t("localAi.engineLabel")}</dt>
              <dd data-state={status.ollama.reachable ? "ok" : "warn"}>
                {status.ollama.reachable
                  ? t("localAi.engineDetected")
                  : t("localAi.engineNotDetected")}
              </dd>
            </div>
            <div>
              <dt>{t("localAi.memoryLabel")}</dt>
              <dd>
                {t("localAi.memoryValue", {
                  available: status.hardware.ram_available_gib,
                  total: status.hardware.ram_total_gib,
                })}
              </dd>
            </div>
            <div>
              <dt>{t("localAi.profileLabel")}</dt>
              <dd>
                {status.recommendation.profile === "deterministic"
                  ? t("localAi.profileSafe")
                  : t("localAi.profileCompatible")}
              </dd>
            </div>
          </dl>
          <p className="hint">
            {status.recommendation.profile === "deterministic"
              ? t("localAi.explainSafe")
              : t("localAi.explainCompatible")}
          </p>
          {status.deterministic_fallback_available && (
            <p className="hint">{t("localAi.fallbackAlways")}</p>
          )}
          {!status.ollama.reachable && guidance && (
            <div className="local-ai-guidance">
              <h4>{t("localAi.installHeading")}</h4>
              <p>
                {t("localAi.installDownloadLabel")}{" "}
                <a href={guidance.official_url} rel="noreferrer">
                  {guidance.official_url}
                </a>
              </p>
              <ol>
                <li>{t("localAi.installStep1")}</li>
                <li>{t("localAi.installStep2")}</li>
                <li>{t("localAi.installStep3")}</li>
                <li>{t("localAi.installStep4")}</li>
              </ol>
              <p className="hint">{t("localAi.installControlNote")}</p>
            </div>
          )}
          <ul className="local-ai-models">
            {status.required_models.map((model) => (
              <li key={model.name}>
                <div>
                  <strong>{humanRoleTitle(model.role, t)}</strong>
                  <p>
                    {model.present
                      ? t("localAi.modelInstalled")
                      : t("localAi.modelNotInstalled")}
                  </p>
                </div>
                {!model.present && (
                  <button
                    type="button"
                    onClick={() => void downloadModel(model.name)}
                    disabled={!status.ollama.reachable || pullActive || busyModel !== null}
                  >
                    {busyModel === model.name
                      ? t("localAi.startingButton")
                      : t("localAi.downloadButton")}
                  </button>
                )}
              </li>
            ))}
          </ul>
          {status.loaded_models.length > 0 && (
            <p className="hint">
              {t("localAi.activeInMemory", {
                models: status.loaded_models
                  .map((item) => humanModelTitle(item.name, status.required_models, t))
                  .join(", "),
              })}
            </p>
          )}
          {pull && (
            <div className="local-ai-pull" aria-live="polite">
              <p>
                {t("localAi.pullHeading", {
                  model: humanModelTitle(pull.model, status.required_models, t),
                  state: pullStateLabel(pull.state, t),
                })}
              </p>
              <progress
                max={100}
                value={pull.percent ?? 0}
                aria-label={t("localAi.pullHeading", {
                  model: humanModelTitle(pull.model, status.required_models, t),
                  state: pullStateLabel(pull.state, t),
                })}
              />
              <p className="hint">
                {pull.percent !== null ? `${pull.percent}%` : t("localAi.pullPreparing")}
                {pull.total_bytes > 0
                  ? ` · ${Math.round(pull.completed_bytes / (1024 * 1024))} / ${Math.max(1, Math.round(pull.total_bytes / (1024 * 1024)))} MB`
                  : ""}
              </p>
              {pull.error && <p className="hint">{pull.error}</p>}
              {pullActive && (
                <button type="button" onClick={() => void cancelPull()}>
                  {t("localAi.pullCancel")}
                </button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
