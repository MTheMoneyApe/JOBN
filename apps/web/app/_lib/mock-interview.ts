export const MOCK_DIMENSIONS = ["clarity", "evidence", "alignment"] as const;
export type MockDimension = (typeof MOCK_DIMENSIONS)[number];

export type MockCategory = "role_fit" | "gap_probe" | "evidence_metric" | "behavioral" | "closing";

export type MockTurn = {
  id: string;
  turn_index: number;
  category: MockCategory;
  question_text: string;
  user_answer: string | null;
  score_clarity: number | null;
  score_evidence: number | null;
  score_alignment: number | null;
  turn_score: number | null;
  feedback: {
    strengths: string[];
    improvements: string[];
    support_points: { fact_id: string; text: string }[];
  } | null;
};

export type MockSessionHeader = {
  id: string;
  profile_id: string;
  application_id: string;
  locale: "es" | "en";
  status: "in_progress" | "completed";
  total_questions: number;
  current_index: number;
  overall_score: number | null;
  created_at: string;
};

export type MockSession = MockSessionHeader & {
  summary: {
    strengths: string[];
    gaps_to_strengthen: string[];
    next_step: string;
    averages: Record<MockDimension, number>;
  } | null;
  current_turn: MockTurn | null;
  turns: MockTurn[];
};

export const MAX_MOCK_ANSWER = 6000;

export function canSubmitAnswer(answer: string): boolean {
  const length = answer.trim().length;
  return length > 0 && length <= MAX_MOCK_ANSWER;
}

export function upsertSession(
  history: MockSessionHeader[],
  session: MockSessionHeader,
): MockSessionHeader[] {
  return history.some((item) => item.id === session.id)
    ? history.map((item) => (item.id === session.id ? session : item))
    : [session, ...history];
}

export function turnScore(turn: MockTurn, dimension: MockDimension): number {
  return turn[`score_${dimension}`] ?? 0;
}

export type MockAudioError = "mock.locked" | "mock.audioUnavailable" | "mock.audioError";

export function mockAudioPath(sessionId: string, turnIndex: number): string {
  return `/api/v1/mock-interviews/${encodeURIComponent(sessionId)}/turns/${turnIndex}/audio`;
}

export function mockAudioError(status: number): MockAudioError {
  if (status === 423) return "mock.locked";
  return status === 503 ? "mock.audioUnavailable" : "mock.audioError";
}

export type MockCallError =
  | "mock.locked"
  | "mock.callInvalidPhone"
  | "mock.callBusy"
  | "mock.callUnavailable"
  | "mock.callError";

export function isE164(phone: string): boolean {
  return /^\+[1-9][0-9]{6,14}$/.test(phone);
}

export function mockCallPath(sessionId: string, turnIndex: number): string {
  return `/api/v1/mock-interviews/${encodeURIComponent(sessionId)}/turns/${turnIndex}/call`;
}

export function mockCallError(status: number): MockCallError {
  if (status === 423) return "mock.locked";
  if (status === 400) return "mock.callInvalidPhone";
  if (status === 409) return "mock.callBusy";
  return status === 503 ? "mock.callUnavailable" : "mock.callError";
}
