import type { Locale } from "./i18n";

/**
 * Formats an ISO-8601 timestamp into a readable localized date/time string.
 * Falls back cleanly if the input is nullish or not a valid date.
 */
export function formatLocalDateTime(
  iso: string | null | undefined,
  locale: Locale = "es",
): string {
  if (!iso || typeof iso !== "string") return "";
  const trimmed = iso.trim();
  if (!trimmed) return "";
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) return trimmed;
  try {
    return new Intl.DateTimeFormat(locale === "en" ? "en-US" : "es-ES", {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(parsed);
  } catch {
    return trimmed;
  }
}
