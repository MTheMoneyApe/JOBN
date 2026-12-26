"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { useI18n } from "./app-preferences-provider";
import { localFetch } from "../_lib/local-api";

export type PipelineStage = "applied" | "screening" | "interviewing" | "offer" | "rejected";
export type FollowUpStatus = "pending" | "completed" | "dismissed";
export type StageOutcome =
  | "pending"
  | "passed"
  | "failed"
  | "cancelled"
  | "no_show"
  | "offer"
  | "rejected"
  | "other";

export type TrackingOverview = {
  profile_id: string;
  pipeline_counts: Record<string, number>;
  follow_up_overdue_count: number;
  follow_up_upcoming_count: number;
  follow_up_pending_count: number;
  applications: Array<{
    application_id: string;
    job_id: string;
    state: string;
    pipeline_stage?: PipelineStage | null;
    overdue_follow_up_count: number;
    upcoming_follow_up_count: number;
    pending_follow_up_count: number;
    note_count: number;
  }>;
  human_boundary_notice: string;
};

type StageEvent = {
  id: string;
  application_id: string;
  stage_name: PipelineStage;
  round_type?: string | null;
  scheduled_at?: string | null;
  completed_at?: string | null;
  outcome?: StageOutcome | null;
  created_at: string;
  updated_at: string;
};

type FollowUp = {
  id: string;
  application_id: string;
  due_at: string;
  summary: string;
  status: FollowUpStatus;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
  is_overdue: boolean;
  is_upcoming: boolean;
};

type Note = {
  id: string;
  application_id: string;
  body: string;
  created_at: string;
  updated_at: string;
};

type TrackingSnapshot = {
  application_id: string;
  profile_id: string;
  state: string;
  submission_mode: "manual_only";
  pipeline_stage?: PipelineStage | null;
  pipeline_stage_updated_at?: string | null;
  tracking_available: boolean;
  stage_events: StageEvent[];
  follow_ups: FollowUp[];
  notes: Note[];
  overdue_follow_up_count: number;
  upcoming_follow_up_count: number;
  human_boundary_notice: string;
};

const PIPELINE_STAGES: Array<{ value: PipelineStage; es: string; en: string }> = [
  { value: "applied", es: "Enviada", en: "Applied" },
  { value: "screening", es: "Filtro inicial", en: "Screening" },
  { value: "interviewing", es: "Entrevistas", en: "Interviewing" },
  { value: "offer", es: "Oferta", en: "Offer" },
  { value: "rejected", es: "Descartada", en: "Rejected" },
];

export function pipelineLabel(
  stage?: PipelineStage | string | null,
  locale: "es" | "en" = "es",
): string {
  const found = PIPELINE_STAGES.find((item) => item.value === stage);
  if (!found) return locale === "en" ? "No stage" : "Sin etapa";
  return locale === "en" ? found.en : found.es;
}

function outcomeLabel(outcome?: StageOutcome | null): string {
  switch (outcome) {
    case "pending":
      return "Pendiente";
    case "passed":
      return "Superada";
    case "failed":
      return "No superada";
    case "cancelled":
      return "Cancelada";
    case "no_show":
      return "No presentado";
    case "offer":
      return "Oferta";
    case "rejected":
      return "Rechazo";
    case "other":
      return "Otro";
    default:
      return "Sin resultado";
  }
}

function followUpStatusLabel(status: FollowUpStatus): string {
  switch (status) {
    case "pending":
      return "Pendiente";
    case "completed":
      return "Completado";
    case "dismissed":
      return "Descartado";
  }
}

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

function toIso(value: string): string | null {
  if (!value.trim()) return null;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toISOString();
}

type Props = {
  token: string;
  profileId: string;
  applicationId: string | null;
  applicationState: string | null;
  overview: TrackingOverview | null;
  pipelineFilter: string;
  followUpFilter: string;
  onPipelineFilter: (value: string) => void;
  onFollowUpFilter: (value: string) => void;
  onChanged: () => Promise<void>;
};

export function ApplicationTrackingPanel({
  token,
  applicationId,
  applicationState,
  overview,
  pipelineFilter,
  followUpFilter,
  onPipelineFilter,
  onFollowUpFilter,
  onChanged,
}: Props) {
  const { locale, t } = useI18n();
  const [snapshot, setSnapshot] = useState<TrackingSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [stage, setStage] = useState<PipelineStage>("screening");
  const [roundType, setRoundType] = useState("");
  const [scheduledAt, setScheduledAt] = useState("");
  const [outcome, setOutcome] = useState<StageOutcome>("pending");
  const [followUpDue, setFollowUpDue] = useState("");
  const [followUpSummary, setFollowUpSummary] = useState("");
  const [noteBody, setNoteBody] = useState("");
  const [editingNoteId, setEditingNoteId] = useState<string | null>(null);
  const [editingNoteBody, setEditingNoteBody] = useState("");

  const request = useCallback(
    async <T,>(path: string, init: RequestInit = {}): Promise<T> => {
      const headers = new Headers(init.headers);
      if (token) headers.set("X-JOBN-Session", token);
      if (init.body && !headers.has("Content-Type")) {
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
      if (response.status === 204) {
        return undefined as T;
      }
      return response.json() as Promise<T>;
    },
    [token],
  );

  const loadSnapshot = useCallback(async () => {
    if (!applicationId) {
      setSnapshot(null);
      return;
    }
    const detail = await request<TrackingSnapshot>(`/api/v1/applications/${applicationId}/tracking`);
    setSnapshot(detail);
  }, [applicationId, request]);

  useEffect(() => {
    void loadSnapshot().catch((reason: unknown) => {
      setError(reason instanceof Error ? reason.message : "No se pudo cargar el seguimiento.");
    });
  }, [loadSnapshot]);

  const summaryById = useMemo(() => {
    const map = new Map<string, TrackingOverview["applications"][number]>();
    for (const item of overview?.applications ?? []) {
      map.set(item.application_id, item);
    }
    return map;
  }, [overview]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
      await loadSnapshot();
      await onChanged();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo actualizar el seguimiento.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStageSubmit(event: FormEvent) {
    event.preventDefault();
    if (!applicationId) return;
    await run(async () => {
      await request(`/api/v1/applications/${applicationId}/pipeline-stage`, {
        method: "POST",
        body: JSON.stringify({
          pipeline_stage: stage,
          round_type: roundType.trim() || null,
          scheduled_at: toIso(scheduledAt),
          outcome,
        }),
      });
      setRoundType("");
      setScheduledAt("");
    });
  }

  async function handleFollowUpSubmit(event: FormEvent) {
    event.preventDefault();
    if (!applicationId) return;
    const due = toIso(followUpDue);
    if (!due || !followUpSummary.trim()) return;
    await run(async () => {
      await request(`/api/v1/applications/${applicationId}/follow-ups`, {
        method: "POST",
        body: JSON.stringify({ due_at: due, summary: followUpSummary.trim() }),
      });
      setFollowUpDue("");
      setFollowUpSummary("");
    });
  }

  async function handleNoteSubmit(event: FormEvent) {
    event.preventDefault();
    if (!applicationId || !noteBody.trim()) return;
    await run(async () => {
      await request(`/api/v1/applications/${applicationId}/notes`, {
        method: "POST",
        body: JSON.stringify({ body: noteBody.trim() }),
      });
      setNoteBody("");
    });
  }

  const selectedSummary = applicationId ? summaryById.get(applicationId) : undefined;
  const canTrackPipeline = applicationState === "submitted" || snapshot?.tracking_available;

  return (
    <section className="panel" aria-labelledby="tracking-heading">
      <h2 id="tracking-heading">{t("apps.trackingHeading")}</h2>
      <p className="privacy-note">
        {locale === "en"
          ? "Stages, reminders, and notes remain encrypted on your device. JOBN never sends follow-up emails or messages: you decide every external action."
          : "Las etapas, recordatorios y notas permanecen cifrados en tu equipo. JOBN no envía correos ni mensajes de seguimiento: tú decides cada acción fuera de la aplicación."}
      </p>
      {error && (
        <div className="error-banner" role="alert">
          <strong>{locale === "en" ? "Tracking paused." : "Seguimiento detenido."}</strong> {error}
        </div>
      )}

      {overview && (
        <dl
          className="status-list"
          aria-label={locale === "en" ? "Pipeline summary" : "Resumen de etapas"}
        >
          {PIPELINE_STAGES.map((item) => (
            <div key={item.value}>
              <dt>{locale === "en" ? item.en : item.es}</dt>
              <dd>{overview.pipeline_counts[item.value] ?? 0}</dd>
            </div>
          ))}
          <div>
            <dt>{locale === "en" ? "Overdue reminders" : "Recordatorios vencidos"}</dt>
            <dd data-state={overview.follow_up_overdue_count > 0 ? "warn" : "ok"}>
              {overview.follow_up_overdue_count}
            </dd>
          </div>
          <div>
            <dt>{locale === "en" ? "Upcoming reminders" : "Recordatorios próximos"}</dt>
            <dd>{overview.follow_up_upcoming_count}</dd>
          </div>
        </dl>
      )}

      <div className="jobs-tools">
        <div className="field">
          <label htmlFor="pipeline-filter">
            {locale === "en" ? "Filter by stage" : "Filtrar por etapa"}
          </label>
          <select
            id="pipeline-filter"
            value={pipelineFilter}
            onChange={(event) => onPipelineFilter(event.target.value)}
          >
            <option value="">{locale === "en" ? "All stages" : "Todas las etapas"}</option>
            {PIPELINE_STAGES.map((item) => (
              <option key={item.value} value={item.value}>
                {locale === "en" ? item.en : item.es}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="follow-up-filter">
            {locale === "en" ? "Filter reminders" : "Filtrar recordatorios"}
          </label>
          <select
            id="follow-up-filter"
            value={followUpFilter}
            onChange={(event) => onFollowUpFilter(event.target.value)}
          >
            <option value="">
              {locale === "en" ? "All reminders" : "Todos los recordatorios"}
            </option>
            <option value="overdue">{locale === "en" ? "Overdue" : "Vencidos"}</option>
            <option value="upcoming">
              {locale === "en" ? "Next 7 days" : "Próximos 7 días"}
            </option>
            <option value="pending">{locale === "en" ? "Pending" : "Pendientes"}</option>
          </select>
        </div>
      </div>

      {!applicationId ? (
        <p className="empty">
          {locale === "en"
            ? "Select an application to record stages, reminders, and encrypted notes."
            : "Selecciona una candidatura para registrar etapas, recordatorios y notas."}
        </p>
      ) : (
        <>
          {selectedSummary && (
            <p className="meta">
              {locale === "en"
                ? `This application · overdue: ${selectedSummary.overdue_follow_up_count} · upcoming: ${selectedSummary.upcoming_follow_up_count} · notes: ${selectedSummary.note_count}`
                : `Esta candidatura · vencidos: ${selectedSummary.overdue_follow_up_count} · próximos: ${selectedSummary.upcoming_follow_up_count} · notas: ${selectedSummary.note_count}`}
            </p>
          )}

          <h3>{t("apps.trackingStageHeading")}</h3>
          <p>
            {locale === "en" ? "Current stage:" : "Etapa actual:"}{" "}
            <strong>{pipelineLabel(snapshot?.pipeline_stage, locale)}</strong>
            {snapshot?.pipeline_stage_updated_at
              ? ` · ${locale === "en" ? "updated" : "actualizada"} ${snapshot.pipeline_stage_updated_at}`
              : ""}
          </p>
          {!canTrackPipeline ? (
            <p className="hint">
              {locale === "en"
                ? "Interview tracking activates once you mark this application as submitted manually. JOBN never submits applications."
                : "El seguimiento de entrevistas se activa cuando marcas la candidatura como enviada manualmente. JOBN nunca envía la solicitud."}
            </p>
          ) : (
            <form onSubmit={(event) => void handleStageSubmit(event)}>
              <div className="field">
                <label htmlFor="pipeline-stage-select">
                  {locale === "en" ? "New stage" : "Nueva etapa"}
                </label>
                <select
                  id="pipeline-stage-select"
                  value={stage}
                  onChange={(event) => setStage(event.target.value as PipelineStage)}
                  disabled={busy}
                >
                  {PIPELINE_STAGES.map((item) => (
                    <option key={item.value} value={item.value}>
                      {locale === "en" ? item.en : item.es}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="pipeline-round-type">Ronda o tipo</label>
                <input
                  id="pipeline-round-type"
                  type="text"
                  value={roundType}
                  onChange={(event) => setRoundType(event.target.value)}
                  placeholder="Ej. técnica, cultural, take-home"
                  disabled={busy}
                />
              </div>
              <div className="field">
                <label htmlFor="pipeline-scheduled-at">Fecha programada</label>
                <input
                  id="pipeline-scheduled-at"
                  type="datetime-local"
                  value={scheduledAt}
                  onChange={(event) => setScheduledAt(event.target.value)}
                  disabled={busy}
                />
              </div>
              <div className="field">
                <label htmlFor="pipeline-outcome">Resultado</label>
                <select
                  id="pipeline-outcome"
                  value={outcome}
                  onChange={(event) => setOutcome(event.target.value as StageOutcome)}
                  disabled={busy}
                >
                  <option value="pending">Pendiente</option>
                  <option value="passed">Superada</option>
                  <option value="failed">No superada</option>
                  <option value="cancelled">Cancelada</option>
                  <option value="no_show">No presentado</option>
                  <option value="offer">Oferta</option>
                  <option value="rejected">Rechazo</option>
                  <option value="other">Otro</option>
                </select>
              </div>
              <div className="button-row">
                <button className="primary" type="submit" disabled={busy}>
                  Registrar etapa
                </button>
              </div>
            </form>
          )}

          <h3>Línea temporal</h3>
          {snapshot && snapshot.stage_events.length === 0 ? (
            <p className="empty">Todavía no hay rondas registradas.</p>
          ) : (
            <ol className="item-list">
              {(snapshot?.stage_events ?? []).map((event) => (
                <li key={event.id} className="item">
                  <div>
                    <strong>{pipelineLabel(event.stage_name)}</strong>
                    {event.round_type ? ` · ${event.round_type}` : ""}
                    <p className="meta">
                      Programada: {event.scheduled_at ?? "Sin fecha"} · Completada:{" "}
                      {event.completed_at ?? "Pendiente"} · Resultado: {outcomeLabel(event.outcome)}
                    </p>
                  </div>
                </li>
              ))}
            </ol>
          )}

          <h3>Recordatorios locales</h3>
          <p className="hint">
            Estos avisos solo existen en tu espacio cifrado. Completarlos no envía ningún correo.
          </p>
          <form onSubmit={(event) => void handleFollowUpSubmit(event)}>
            <div className="field">
              <label htmlFor="follow-up-due">Vence</label>
              <input
                id="follow-up-due"
                type="datetime-local"
                value={followUpDue}
                onChange={(event) => setFollowUpDue(event.target.value)}
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="follow-up-summary">Resumen</label>
              <input
                id="follow-up-summary"
                type="text"
                value={followUpSummary}
                onChange={(event) => setFollowUpSummary(event.target.value)}
                placeholder="Ej. Preguntar por el resultado de la entrevista"
                disabled={busy}
              />
            </div>
            <div className="button-row">
              <button className="primary" type="submit" disabled={busy || !followUpSummary.trim()}>
                Añadir recordatorio
              </button>
            </div>
          </form>
          {(snapshot?.follow_ups ?? []).length === 0 ? (
            <p className="empty">No hay recordatorios para esta candidatura.</p>
          ) : (
            <ul className="item-list">
              {(snapshot?.follow_ups ?? []).map((item) => (
                <li key={item.id} className="item">
                  <div>
                    <strong>{item.summary}</strong>
                    <p className="meta">
                      {item.due_at} · {followUpStatusLabel(item.status)}
                      {item.is_overdue ? " · vencido" : ""}
                      {item.is_upcoming ? " · próximo" : ""}
                    </p>
                  </div>
                  {item.status === "pending" && (
                    <div className="button-row">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void run(async () => {
                            await request(
                              `/api/v1/applications/${applicationId}/follow-ups/${item.id}`,
                              {
                                method: "PATCH",
                                body: JSON.stringify({ status: "completed" }),
                              },
                            );
                          })
                        }
                      >
                        Completar
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void run(async () => {
                            await request(
                              `/api/v1/applications/${applicationId}/follow-ups/${item.id}`,
                              {
                                method: "PATCH",
                                body: JSON.stringify({ status: "dismissed" }),
                              },
                            );
                          })
                        }
                      >
                        Descartar
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}

          <h3>Notas cifradas</h3>
          <form onSubmit={(event) => void handleNoteSubmit(event)}>
            <div className="field">
              <label htmlFor="application-note-body">Nueva nota</label>
              <textarea
                id="application-note-body"
                rows={3}
                value={noteBody}
                onChange={(event) => setNoteBody(event.target.value)}
                disabled={busy}
              />
            </div>
            <div className="button-row">
              <button className="primary" type="submit" disabled={busy || !noteBody.trim()}>
                Guardar nota
              </button>
            </div>
          </form>
          {(snapshot?.notes ?? []).length === 0 ? (
            <p className="empty">No hay notas para esta candidatura.</p>
          ) : (
            <ul className="item-list">
              {(snapshot?.notes ?? []).map((note) => (
                <li key={note.id} className="item">
                  <div>
                    {editingNoteId === note.id ? (
                      <textarea
                        rows={3}
                        value={editingNoteBody}
                        onChange={(event) => setEditingNoteBody(event.target.value)}
                        disabled={busy}
                      />
                    ) : (
                      <p>{note.body}</p>
                    )}
                    <p className="meta">
                      Creada: {note.created_at} · Actualizada: {note.updated_at}
                    </p>
                  </div>
                  <div className="button-row">
                    {editingNoteId === note.id ? (
                      <>
                        <button
                          type="button"
                          disabled={busy || !editingNoteBody.trim()}
                          onClick={() =>
                            void run(async () => {
                              await request(
                                `/api/v1/applications/${applicationId}/notes/${note.id}`,
                                {
                                  method: "PATCH",
                                  body: JSON.stringify({ body: editingNoteBody.trim() }),
                                },
                              );
                              setEditingNoteId(null);
                              setEditingNoteBody("");
                            })
                          }
                        >
                          Guardar cambios
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => {
                            setEditingNoteId(null);
                            setEditingNoteBody("");
                          }}
                        >
                          Cancelar
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          setEditingNoteId(note.id);
                          setEditingNoteBody(note.body);
                        }}
                      >
                        Editar
                      </button>
                    )}
                    <button
                      className="danger"
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        if (
                          !window.confirm(
                            "¿Eliminar esta nota cifrada? Esta acción no se puede deshacer.",
                          )
                        ) {
                          return;
                        }
                        void run(async () => {
                          await request(`/api/v1/applications/${applicationId}/notes/${note.id}`, {
                            method: "DELETE",
                            headers: { "X-JOBN-Confirm": "delete-application-note" },
                          });
                        });
                      }}
                    >
                      Eliminar nota
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
