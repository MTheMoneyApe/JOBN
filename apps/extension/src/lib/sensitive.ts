const MANUAL_ONLY_PATTERNS: RegExp[] = [
  /\b(work\s+authori[sz]ation|authori[sz]ed\s+to\s+work|right\s+to\s+work)\b/i,
  /\b(visa|sponsorship|sponsor\s+a\s+visa|h-?1b|immigration)\b/i,
  /\b(citizen(ship)?|nationality|permanent\s+resident)\b/i,
  /\b(date\s+of\s+birth|birth\s*date|how\s+old|age\s+group|over\s+18)\b/i,
  /\b(disabilit(y|ies)|medical\s+(condition|information|history)|accommodation)\b/i,
  /\b(veteran|military\s+status|protected\s+veteran)\b/i,
  /\b(race|ethnicit(y|ies)|hispanic|latino)\b/i,
  /\b(gender|sex(ual\s+orientation)?|pronouns|lgbtq)\b/i,
  /\b(religion|religious\s+belief)\b/i,
  /\b(criminal\s+(history|record|conviction)|felony|background\s+check)\b/i,
  /\b(security\s+clearance|clearance\s+level)\b/i,
  /\b(conflict\s+of\s+interest|non-?compete|non-?solicitation)\b/i,
  /\b(attest(ation)?|certify\s+that|under\s+penalty|terms\s+and\s+conditions|consent|privacy\s+policy|gdpr)\b/i,
];

const CONFIRMATION_PATTERNS: RegExp[] = [
  /\b(salary|compensation|pay\s+expectation|desired\s+(salary|pay|rate)|hourly\s+rate)\b/i,
  /\b(start\s+date|availability|earliest\s+start|when\s+can\s+you\s+start|notice\s+period)\b/i,
  /\b(relocat(e|ion)|willing\s+to\s+relocate|commute|on-?site|travel\s+percentage)\b/i,
];

export type Sensitivity = "standard" | "requires_user_confirmation" | "manual_only";

export function classifyFieldSensitivity(label: string): Sensitivity {
  if (MANUAL_ONLY_PATTERNS.some((pattern) => pattern.test(label))) {
    return "manual_only";
  }
  if (CONFIRMATION_PATTERNS.some((pattern) => pattern.test(label))) {
    return "requires_user_confirmation";
  }
  return "standard";
}

/** M12 extension policy: salary/legal/sponsorship stay manual-only in the browser. */
export function isManualOnlyForAssist(label: string): boolean {
  return classifyFieldSensitivity(label) !== "standard";
}

export type FillPolicy = "auto_fill" | "ask_first" | "never_auto";

export const POLICY_LABELS: Record<FillPolicy, string> = {
  auto_fill: "Auto",
  ask_first: "Preguntar primero",
  never_auto: "Manual / Bloqueado",
};

/** Unknown or missing policies fall back to ask_first; sensitive fields are never auto_fill. */
export function resolveFillPolicy(policy: unknown, label: string, name?: string | null): FillPolicy {
  if (policy === "never_auto") {
    return "never_auto";
  }
  if (policy !== "auto_fill") {
    return "ask_first";
  }
  const text = `${label} ${(name ?? "").replace(/[_-]+/g, " ")}`;
  return isManualOnlyForAssist(text) ? "ask_first" : "auto_fill";
}
