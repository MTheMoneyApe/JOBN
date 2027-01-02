"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { formatLocalDateTime } from "../_lib/date-format";
import { localFetch } from "../_lib/local-api";
import {
  canSubmitAnswer,
  MAX_MOCK_ANSWER,
  MOCK_DIMENSIONS,
  turnScore,
  upsertSession,
  type MockDimension,
  type MockSession,
  type MockSessionHeader,
  type MockTurn,
} from "../_lib/mock-interview";
import { useI18n } from "./app-preferences-provider";
import { MockInterviewAudio } from "./mock-interview-audio";
import { MockInterviewCall } from "./mock-interview-call";

type ErrorKey = "mock.loadError" | "mock.actionError" | "mock.locked";

class MockRequestError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`);
  }
}

function errorKey(reason: unknown, fallback: ErrorKey): ErrorKey {
  return reason instanceof MockRequestError && reason.status === 423 ? "mock.locked" : fallback;
}

function Scores({ value }: { value: (dimension: MockDimension) => number }) {
  const { t } = useI18n();
  return (
    <dl className="mock-scores">
      {MOCK_DIMENSIONS.map((dimension) => (
        <div key={dimension}>
          <dt>{t(`mock.${dimension}`)}</dt>
          <dd>{value(dimension)}</dd>
        </div>
      ))}
    </dl>
  );
}

function Points({ title, items, empty }: { title: string; items: string[]; empty?: string }) {
  return (
    <div>
      <h4>{title}</h4>
      {items.length > 0 ? (
        <ul>
          {items.map((item, index) => (
            <li key={index}>{item}</li>
          ))}
        </ul>
      ) : (
        <p className="hint">{empty}</p>
      )}
    </div>
  );
}

function Evaluation({ turn }: { turn: MockTurn }) {
  const { t } = useI18n();
  if (!turn.feedback) return null;
  return (
    <div className="mock-interview">
      <span className="badge match-badge">{t("mock.turnScore", { score: turn.turn_score ?? 0 })}</span>
      <Scores value={(dimension) => turnScore(turn, dimension)} />
      <Points
        title={t("mock.strengths")}
        items={turn.feedback.strengths}
        empty={t("mock.noStrengths")}
      />
      <Points title={t("mock.improvements")} items={turn.feedback.improvements} />
      <Points
        title={t("mock.support")}
        items={turn.feedback.support_points.map((point) => point.text)}
        empty={t("mock.noSupport")}
      />
      <div>
        <h4>{t("mock.yourAnswer")}</h4>
        <p className="mock-answer">{turn.user_answer}</p>
      </div>
    </div>
  );
}

export function MockInterviewPanel({
  token,
  profileId,
  applicationId,
}: {
  token: string;
  profileId: string;
  applicationId: string;
}) {
  const { locale, t } = useI18n();
  const [open, setOpen] = useState(false);
  const [history, setHistory] = useState<MockSessionHeader[] | null>(null);
  const [session, setSession] = useState<MockSession | null>(null);
  const [reviewed, setReviewed] = useState<number | null>(null);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);
  const stage = useRef<HTMLHeadingElement>(null);
  const [focusTick, setFocusTick] = useState(0);
  const [ttsConfigured, setTtsConfigured] = useState<boolean | null>(null);
  const [ttsConsent, setTtsConsent] = useState(false);
  const [callConfigured, setCallConfigured] = useState<boolean | null>(null);
  const [callOpen, setCallOpen] = useState(false);
  // Held in memory only, for the length of one practice session.
  const [callPhone, setCallPhone] = useState("");
  const sessionId = session?.id ?? null;

  const base = `/api/v1/applications/${encodeURIComponent(applicationId)}/mock-interviews`;
  const scope = `?profile_id=${encodeURIComponent(profileId)}`;

  const request = useCallback(
    async <T,>(path: string, body?: Record<string, string>): Promise<T> => {
      const response = await localFetch(
        path,
        body
          ? {
              method: "POST",
              headers: { "X-JOBN-Session": token, "Content-Type": "application/json" },
              body: JSON.stringify({ ...body, profile_id: profileId }),
            }
          : { headers: { "X-JOBN-Session": token } },
      );
      if (!response.ok) throw new MockRequestError(response.status);
      return response.json() as Promise<T>;
    },
    [profileId, token],
  );

  const load = useCallback(async () => {
    setError(null);
    try {
      setHistory(await request<MockSessionHeader[]>(`${base}${scope}`));
    } catch (reason) {
      setError(errorKey(reason, "mock.loadError"));
    }
  }, [base, scope, request]);

  useEffect(() => {
    if (open && history === null) void load();
  }, [open, history, load]);

  useEffect(() => {
    setTtsConsent(false);
    setCallOpen(false);
    setCallPhone("");
    if (!sessionId) return;
    let active = true;
    request<{ configured: boolean }>(`/api/v1/mock-interviews/call-status${scope}`)
      .then((status) => active && setCallConfigured(status.configured === true))
      .catch(() => active && setCallConfigured(null));
    request<{ configured: boolean }>(`/api/v1/mock-interviews/tts-status${scope}`)
      .then((status) => active && setTtsConfigured(status.configured === true))
      .catch(() => active && setTtsConfigured(null));
    return () => {
      active = false;
    };
  }, [sessionId, scope, request]);

  useEffect(() => {
    if (focusTick > 0) stage.current?.focus();
  }, [focusTick]);

  function show(next: MockSession, turn: number | null = null) {
    setSession(next);
    setHistory((current) => upsertSession(current ?? [], next));
    setReviewed(turn);
    setAnswer("");
    setFocusTick((tick) => tick + 1);
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (reason) {
      setError(errorKey(reason, "mock.actionError"));
    } finally {
      setBusy(false);
    }
  }

  const start = () => run(async () => show(await request<MockSession>(base, { locale })));

  function pick(id: string) {
    if (!id) {
      setSession(null);
      setReviewed(null);
      setAnswer("");
      return;
    }
    void run(async () =>
      show(await request<MockSession>(`/api/v1/mock-interviews/${encodeURIComponent(id)}${scope}`)),
    );
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const turn = session?.current_turn;
    if (!session || !turn || !canSubmitAnswer(answer)) return;
    void run(async () => {
      const path = `/api/v1/mock-interviews/${encodeURIComponent(session.id)}/turns/${turn.turn_index}/answer`;
      show(await request<MockSession>(path, { answer: answer.trim() }), turn.turn_index);
    });
  }

  const reviewedTurn = session && reviewed !== null ? session.turns[reviewed] : null;
  const activeTurn = reviewedTurn ?? session?.current_turn ?? null;

  return (
    <details
      className="settings-advanced"
      data-mock-interview="true"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        <span>{t("mock.title")}</span>
        <span className="hint">{t("mock.hint")}</span>
      </summary>
      <div className="settings-advanced-body">
        <div className="mock-interview">
          <p className="hint">{t("mock.intro")}</p>
          {error ? (
            <div className="error-banner" role="alert">
              {t(error)}{" "}
              {history === null ? (
                <button type="button" onClick={() => void load()}>
                  {t("mock.retry")}
                </button>
              ) : null}
            </div>
          ) : null}

          <div className="actions compact-controls">
            {!session ? (
              <button type="button" className="primary" disabled={busy} onClick={() => void start()}>
                {t("mock.start")}
              </button>
            ) : null}
            {history && history.length > 0 ? (
              <label>
                {t("mock.history")}
                <select
                  value={session?.id ?? ""}
                  disabled={busy}
                  onChange={(event) => pick(event.target.value)}
                >
                  <option value="">{t("mock.historyPick")}</option>
                  {history.map((item) => (
                    <option key={item.id} value={item.id}>
                      {formatLocalDateTime(item.created_at, locale)} ·{" "}
                      {item.status === "completed"
                        ? t("mock.completed", { score: item.overall_score ?? 0 })
                        : t("mock.inProgress", {
                            done: item.current_index,
                            total: item.total_questions,
                          })}
                    </option>
                  ))}
                </select>
              </label>
            ) : history ? (
              <span className="meta">{t("mock.historyEmpty")}</span>
            ) : null}
          </div>

          {session && activeTurn ? (
            <article className="fact mock-interview">
              <div className="actions">
                <h3 ref={stage} tabIndex={-1}>
                  {t("mock.progress", {
                    current: activeTurn.turn_index + 1,
                    total: session.total_questions,
                  })}
                </h3>
                <span className="badge">{t(`mock.cat.${activeTurn.category}`)}</span>
              </div>
              <progress
                value={session.current_index}
                max={session.total_questions}
                aria-label={t("mock.progress", {
                  current: activeTurn.turn_index + 1,
                  total: session.total_questions,
                })}
              />
              <p className="mock-question" lang={session.locale}>
                {activeTurn.question_text}
              </p>
              {open && !reviewedTurn && ttsConfigured !== null ? (
                <MockInterviewAudio
                  key={activeTurn.id}
                  token={token}
                  profileId={profileId}
                  sessionId={session.id}
                  turnIndex={activeTurn.turn_index}
                  configured={ttsConfigured}
                  consent={ttsConsent}
                  onConsentChange={setTtsConsent}
                />
              ) : null}
              {open && !reviewedTurn && callConfigured !== null ? (
                <MockInterviewCall
                  key={`call-${activeTurn.id}`}
                  token={token}
                  profileId={profileId}
                  sessionId={session.id}
                  turnIndex={activeTurn.turn_index}
                  configured={callConfigured}
                  open={callOpen}
                  phone={callPhone}
                  onOpenChange={setCallOpen}
                  onPhoneChange={setCallPhone}
                />
              ) : null}
              {reviewedTurn ? (
                <section className="mock-interview" aria-label={t("mock.evaluation")}>
                  <Evaluation turn={reviewedTurn} />
                  <div className="actions">
                    <button
                      type="button"
                      className="primary"
                      onClick={() => {
                        setReviewed(null);
                        setFocusTick((tick) => tick + 1);
                      }}
                    >
                      {t(session.current_turn ? "mock.next" : "mock.seeSummary")}
                    </button>
                  </div>
                </section>
              ) : (
                <form onSubmit={submit}>
                  <label htmlFor="mock-answer">{t("mock.answerLabel")}</label>
                  <textarea
                    id="mock-answer"
                    rows={6}
                    maxLength={MAX_MOCK_ANSWER}
                    aria-describedby="mock-answer-hint"
                    value={answer}
                    disabled={busy}
                    onChange={(event) => setAnswer(event.target.value)}
                  />
                  <p className="hint" id="mock-answer-hint">
                    {t("mock.answerHint")}
                  </p>
                  <button
                    type="submit"
                    className="primary"
                    disabled={busy || !canSubmitAnswer(answer)}
                  >
                    {t(busy ? "mock.sending" : "mock.submit")}
                  </button>
                </form>
              )}
            </article>
          ) : null}

          {session?.summary && !activeTurn ? (
            <article className="fact mock-interview">
              <h3 ref={stage} tabIndex={-1}>
                {t("mock.summary")}
              </h3>
              <p className="mock-question">
                {t("mock.overallLabel")}: {t("mock.overall", { score: session.overall_score ?? 0 })}
              </p>
              <Scores value={(dimension) => session.summary?.averages[dimension] ?? 0} />
              <Points title={t("mock.strengths")} items={session.summary.strengths} />
              <Points title={t("mock.gaps")} items={session.summary.gaps_to_strengthen} />
              <div>
                <h4>{t("mock.nextStep")}</h4>
                <p>{session.summary.next_step}</p>
              </div>
              <div className="actions">
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() => void start()}
                >
                  {t("mock.again")}
                </button>
              </div>
              <h4>{t("mock.review")}</h4>
              {session.turns.map((turn) => (
                <details key={turn.id}>
                  <summary>
                    {turn.question_text} ({turn.turn_score ?? 0}/100)
                  </summary>
                  <Evaluation turn={turn} />
                </details>
              ))}
            </article>
          ) : null}
        </div>
      </div>
    </details>
  );
}
