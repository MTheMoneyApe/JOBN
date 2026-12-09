const NAMED_ENTITIES: Record<string, string> = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: " ",
  ndash: "–",
  mdash: "—",
  hellip: "…",
  bull: "•",
  lsquo: "‘",
  rsquo: "’",
  ldquo: "“",
  rdquo: "”",
  laquo: "«",
  raquo: "»",
  copy: "©",
  reg: "®",
  trade: "™",
  euro: "€",
  pound: "£",
  yen: "¥",
  middot: "·",
};

const DANGEROUS_BLOCK_RE =
  /<(script|style|iframe|object|noscript|svg|math|template|head)\b(?:"[^"]*"|'[^']*'|[^<>"'])*>[\s\S]*?<\/\1\s*>/gi;

const UNCLOSED_DANGEROUS_RE =
  /<(script|style|iframe|object|noscript|svg|math|template|head)\b(?:"[^"]*"|'[^']*'|[^<>"'])*>[\s\S]*$/gi;

const COMMENT_RE = /<!--[\s\S]*?-->/g;
const UNCLOSED_COMMENT_RE = /<!--[\s\S]*$/g;

const LIST_ITEM_OPEN_RE = /<li\b(?:"[^"]*"|'[^']*'|[^<>"'])*>/gi;
const BREAK_RE = /<br\s*\/?>/gi;
const BLOCK_TAG_RE =
  /<\/?(?:p|div|section|article|header|footer|aside|main|blockquote|pre|h[1-6]|ul|ol|dl|dt|dd|table|thead|tbody|tr|th|td|hr|li|embed)\b(?:"[^"]*"|'[^']*'|[^<>"'])*>/gi;

const ANY_TAG_RE = /<\/?[a-zA-Z!?](?:"[^"]*"|'[^']*'|[^<>"'])*>/g;
const UNCLOSED_TAG_RE = /<\/?[a-zA-Z!?](?:"[^"\n]*"|'[^'\n]*'|[^<>"'\n])*(?=<|\n|$)/g;

function decodeCodePoint(raw: string, radix: number): string {
  const code = Number.parseInt(raw, radix);
  if (!Number.isFinite(code) || code <= 0 || code > 0x10ffff) {
    return "";
  }
  if (code >= 0xd800 && code <= 0xdfff) {
    return "";
  }
  try {
    return String.fromCodePoint(code);
  } catch {
    return "";
  }
}

export function decodeHtmlEntities(input: string): string {
  let current = input;
  for (let pass = 0; pass < 3; pass += 1) {
    const next = current
      .replace(/&#x([0-9a-fA-F]+);?/g, (_, hex: string) => decodeCodePoint(hex, 16))
      .replace(/&#([0-9]+);?/g, (_, dec: string) => decodeCodePoint(dec, 10))
      .replace(/&([a-zA-Z][a-zA-Z0-9]+);/g, (match, name: string) => {
        const mapped = NAMED_ENTITIES[name.toLowerCase()];
        return mapped !== undefined ? mapped : match;
      });
    if (next === current) {
      break;
    }
    current = next;
  }
  return current;
}

/**
 * Safely converts raw or entity-encoded HTML job descriptions into clean
 * plain-text paragraphs for React text-node rendering.
 */
export function formatJobDescription(raw: string | null | undefined): string[] {
  if (!raw) {
    return [];
  }

  let text = decodeHtmlEntities(raw);

  for (let pass = 0; pass < 8; pass += 1) {
    const before = text;
    text = text
      .replace(COMMENT_RE, " ")
      .replace(UNCLOSED_COMMENT_RE, " ")
      .replace(DANGEROUS_BLOCK_RE, "\n")
      .replace(UNCLOSED_DANGEROUS_RE, "\n");
    if (text === before) {
      break;
    }
  }

  text = text
    .replace(LIST_ITEM_OPEN_RE, "\n• ")
    .replace(BREAK_RE, "\n")
    .replace(BLOCK_TAG_RE, "\n");

  for (let pass = 0; pass < 8; pass += 1) {
    const before = text;
    text = text.replace(ANY_TAG_RE, " ");
    if (text === before) {
      break;
    }
  }

  text = text.replace(UNCLOSED_TAG_RE, "");

  // Re-decode once in case an entity was split or survived inside text,
  // then ensure no newly formed tags survive.
  text = decodeHtmlEntities(text)
    .replace(COMMENT_RE, " ")
    .replace(DANGEROUS_BLOCK_RE, "\n")
    .replace(ANY_TAG_RE, " ");

  return text
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((line) => line.replace(/[ \t\f\v]+/g, " ").trim())
    .filter((line) => line.length > 0 && line !== "•");
}
