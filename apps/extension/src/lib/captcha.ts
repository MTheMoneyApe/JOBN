/** Read-only CAPTCHA detection. Nothing here writes to, clicks, or solves a CAPTCHA. */

export type CaptchaType = "recaptcha" | "hcaptcha" | "turnstile" | "generic";

export interface CaptchaStatus {
  captchaDetected: boolean;
  captchaType: CaptchaType | null;
}

export interface CaptchaElement {
  getAttribute(name: string): string | null;
  value?: unknown;
}

export interface CaptchaRoot {
  querySelectorAll(selector: string): ArrayLike<CaptchaElement>;
}

const CAPTCHA_CONTAINERS = ".g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey]";
const CAPTCHA_RESPONSES =
  '[name="g-recaptcha-response"], [name="h-captcha-response"], [name="cf-turnstile-response"], [name^="g-recaptcha-response-"], [name^="h-captcha-response-"]';

export const CAPTCHA_SELECTOR = `${CAPTCHA_CONTAINERS}, iframe, ${CAPTCHA_RESPONSES}`;
export const CAPTCHA_SCOPE = `${CAPTCHA_CONTAINERS}, ${CAPTCHA_RESPONSES}`;

const CAPTCHA_NAMES: Record<CaptchaType, string> = {
  recaptcha: "reCAPTCHA",
  hcaptcha: "hCaptcha",
  turnstile: "Cloudflare Turnstile",
  generic: "CAPTCHA",
};

function frameCaptchaType(src: string): CaptchaType | null {
  let url: URL;
  try {
    url = new URL(src, "https://invalid.local");
  } catch {
    return null;
  }
  const host = url.hostname.toLowerCase();
  const within = (domain: string) => host === domain || host.endsWith(`.${domain}`);
  if ((within("google.com") || within("recaptcha.net")) && url.pathname.includes("/recaptcha/")) {
    return "recaptcha";
  }
  if (within("hcaptcha.com")) {
    return "hcaptcha";
  }
  if (within("challenges.cloudflare.com")) {
    return "turnstile";
  }
  return null;
}

function responseCaptchaType(name: string): CaptchaType | null {
  if (name.startsWith("g-recaptcha-response")) return "recaptcha";
  if (name.startsWith("h-captcha-response")) return "hcaptcha";
  if (name === "cf-turnstile-response") return "turnstile";
  return null;
}

function containerCaptchaType(element: CaptchaElement): CaptchaType | null {
  const classes = (element.getAttribute("class") ?? "").split(/\s+/);
  if (classes.includes("g-recaptcha")) return "recaptcha";
  if (classes.includes("h-captcha")) return "hcaptcha";
  if (classes.includes("cf-turnstile")) return "turnstile";
  return element.getAttribute("data-sitekey") !== null ? "generic" : null;
}

export function isCaptchaControl(name?: string | null, id?: string | null): boolean {
  return /captcha|turnstile/i.test(`${name ?? ""} ${id ?? ""}`);
}

/**
 * A known provider counts as solved only when every response field of that provider
 * already holds a token the user earned. Unknown widgets always count as pending.
 */
export function detectCaptcha(root: CaptchaRoot): CaptchaStatus {
  const found = new Set<CaptchaType>();
  const responses = new Map<CaptchaType, boolean[]>();
  for (const element of Array.from(root.querySelectorAll(CAPTCHA_SELECTOR))) {
    const responseType = responseCaptchaType(element.getAttribute("name") ?? "");
    if (responseType) {
      const solved = typeof element.value === "string" && element.value.trim() !== "";
      responses.set(responseType, [...(responses.get(responseType) ?? []), solved]);
      found.add(responseType);
      continue;
    }
    const src = element.getAttribute("src");
    const type = containerCaptchaType(element) ?? (src ? frameCaptchaType(src) : null);
    if (type) {
      found.add(type);
    }
  }
  const known = (["recaptcha", "hcaptcha", "turnstile"] as const).filter((type) => found.has(type));
  for (const type of known) {
    const states = responses.get(type) ?? [];
    if (states.length === 0 || !states.every(Boolean)) {
      return { captchaDetected: true, captchaType: type };
    }
  }
  // A bare [data-sitekey] next to a known provider is that provider's own container.
  if (known.length === 0 && found.has("generic")) {
    return { captchaDetected: true, captchaType: "generic" };
  }
  return { captchaDetected: false, captchaType: null };
}

export function captchaNotice(type: CaptchaType | null): string {
  const name = CAPTCHA_NAMES[type ?? "generic"] ?? CAPTCHA_NAMES.generic;
  return `Se detectó ${name} en esta página. El relleno en bloque queda en pausa hasta que resuelvas el CAPTCHA manualmente y vuelvas a inspeccionar los campos. JOBN nunca interactúa con CAPTCHAs.`;
}
