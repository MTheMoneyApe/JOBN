// Display-only text normalization. Never use the result to persist or send data:
// the raw value stored locally must stay untouched.

const PRESERVED_ACRONYMS: Record<string, string> = {
  ai: "AI",
  ux: "UX",
  ui: "UI",
  qa: "QA",
  cto: "CTO",
  ceo: "CEO",
  sql: "SQL",
  api: "API",
  ios: "iOS",
};

// Lowercase connectors kept lowercase when not at the start (names and roles).
const SMALL_WORDS = new Set(["de", "del", "la", "las", "los", "y", "of", "and", "the", "for", "in", "at", "van", "von", "da", "di"]);

function hasLowercase(value: string): boolean {
  return /\p{Ll}/u.test(value);
}

function hasLetters(value: string): boolean {
  return /\p{L}/u.test(value);
}

function capitalizeWord(word: string): string {
  const chars = Array.from(word);
  const [first, ...rest] = chars;
  return first.toLocaleUpperCase() + rest.join("").toLocaleLowerCase();
}

function titleCaseToken(token: string, wordIndex: number): string {
  if (!hasLetters(token)) return token;
  const isStandaloneWord = /^[\p{L}]+$/u.test(token);
  return token
    .split(/([\p{L}]+)/u)
    .map((part) => {
      if (!part || !hasLetters(part)) return part;
      const lower = part.toLowerCase();
      const acronym = PRESERVED_ACRONYMS[lower];
      if (acronym) return acronym;
      if (wordIndex > 0 && isStandaloneWord && SMALL_WORDS.has(lower)) {
        return lower;
      }
      return capitalizeWord(part);
    })
    .join("");
}

function normalizeCase(value: string | null | undefined): string {
  if (!value) return "";
  const trimmed = value.trim();
  if (!trimmed) return "";
  // Only ALL-CAPS input is rewritten; mixed-case input ("iOS Engineer", "McDonald") is kept as is.
  if (hasLowercase(trimmed) || !hasLetters(trimmed)) return trimmed;
  return trimmed
    .split(/(\s+)/)
    .map((token, index, all) => {
      if (/^\s+$/.test(token)) return token;
      const wordIndex = all.slice(0, index).filter((item) => !/^\s+$/.test(item)).length;
      return titleCaseToken(token, wordIndex);
    })
    .join("");
}

export function formatDisplayName(value: string | null | undefined): string {
  return normalizeCase(value);
}

export function formatDisplayRole(value: string | null | undefined): string {
  return normalizeCase(value);
}
