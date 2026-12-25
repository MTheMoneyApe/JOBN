const DANGEROUS_BLOCK_RE =
  /<(script|style|iframe|object|noscript|svg|math|template)\b[^>]*>[\s\S]*?<\/\1\s*>/gi;
const ANY_TAG_RE = /<\/?[a-zA-Z!?][^>]*>/g;
const CONTROL_RE = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g;

export function decodeBasicEntities(input: string): string {
  return input
    .replace(/&nbsp;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'");
}

/** Convert untrusted HTML/text into plain text. Never returns markup. */
export function toPlainText(raw: string | null | undefined, maxLength = 50_000): string {
  if (!raw) {
    return "";
  }
  let text = decodeBasicEntities(String(raw));
  text = text.replace(DANGEROUS_BLOCK_RE, " ");
  text = text.replace(ANY_TAG_RE, " ");
  text = text.replace(CONTROL_RE, "");
  text = text.replace(/\s+/g, " ").trim();
  return text.slice(0, maxLength);
}

export function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function containsMarkup(raw: string): boolean {
  return /<\/?[a-zA-Z!?]/.test(raw);
}
