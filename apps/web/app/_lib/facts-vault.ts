export type FactReviewState = "pending" | "confirmed" | "rejected";
export type FactFilter = "all" | FactReviewState;

export type ResumeFact = {
  id: string;
  profile_id: string;
  fact_type: string;
  value: Record<string, unknown>;
  source_resume_id: string | null;
  source_excerpt: string | null;
  source_locator: string | null;
  extraction_method: string;
  review_state: FactReviewState;
};

export type ExtractableResume = {
  id: string;
  extractable: boolean;
  is_active: boolean;
};

export function filterFacts(facts: ResumeFact[], filter: FactFilter): ResumeFact[] {
  if (filter === "all") return facts;
  return facts.filter((fact) => fact.review_state === filter);
}

export function formatFactValue(value: Record<string, unknown>): string {
  const parts = Object.entries(value)
    .map(([key, entry]) => {
      if (entry == null) return "";
      if (typeof entry === "string" || typeof entry === "number" || typeof entry === "boolean") {
        return `${key}: ${String(entry)}`;
      }
      return `${key}: ${JSON.stringify(entry)}`;
    })
    .filter(Boolean);
  return parts.join(" · ");
}

export function pickResumeForExtraction(resumes: ExtractableResume[]): ExtractableResume | null {
  return resumes.find((resume) => resume.is_active && resume.extractable)
    ?? resumes.find((resume) => resume.extractable)
    ?? null;
}

export function classifyFactsError(message: string): "locked" | "unextractable" | "other" {
  if (/\(HTTP 423\)/.test(message) || /locked/i.test(message)) return "locked";
  if (/\(HTTP 422\)/.test(message) || /no extractable text/i.test(message)) return "unextractable";
  return "other";
}

export function factStateLabelKey(
  state: FactReviewState,
): "profile.factsStatePending" | "profile.factsStateConfirmed" | "profile.factsStateRejected" {
  if (state === "confirmed") return "profile.factsStateConfirmed";
  if (state === "rejected") return "profile.factsStateRejected";
  return "profile.factsStatePending";
}

export function valueDraftFromFact(value: Record<string, unknown>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(value).map(([key, entry]) => [
      key,
      typeof entry === "string" ? entry : JSON.stringify(entry ?? ""),
    ]),
  );
}

export function valueFromDraft(draft: Record<string, string>): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(draft).map(([key, entry]) => {
      const trimmed = entry.trim();
      if ((trimmed.startsWith("{") && trimmed.endsWith("}")) || (trimmed.startsWith("[") && trimmed.endsWith("]"))) {
        try {
          return [key, JSON.parse(trimmed) as unknown];
        } catch {
          return [key, entry];
        }
      }
      return [key, entry];
    }),
  );
}
