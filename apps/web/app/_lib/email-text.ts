import { formatJobDescription } from "./job-description";

/**
 * Render inbound email bodies as sanitized plain-text paragraphs.
 * Untrusted HTML is stripped; callers must render the result as React text nodes.
 */
export function formatEmailText(raw: string | null | undefined): string[] {
  return formatJobDescription(raw);
}
