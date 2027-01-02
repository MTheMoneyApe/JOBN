export type CheckboxPolicy = "auto_fill" | "ask_first" | "never_auto";

export const MAX_PATTERN_LENGTH = 100;

const BUILTIN_PATTERNS = new Set([
  "visa_sponsorship",
  "work_auth",
  "relocation",
  "legal_declaration",
  "diversity_consent",
]);

// Mirrors the built-in sensitive categories used by form assist.
const SENSITIVE_WORDING = new RegExp(
  "\\b(diversity|diversidad|demographic\\w*|demografic\\w*|eeo|equal (employment )?opportunity" +
    "|gender|genero|ethnicit\\w*|etnia|race|disabilit\\w*|discapacidad|veteran\\w*" +
    "|legal declaration|declaracion|i certify|certify|attest\\w*|i declare|i agree" +
    "|terms|condiciones|terminos|privacy|privacidad|gdpr|rgpd|consent\\w*|acknowledge" +
    "|acepto|under penalty|background check|non ?compete" +
    "|visa|visado|sponsor\\w*|patrocinio|h ?1b|immigration|inmigracion" +
    "|work auth\\w*|authori[sz]\\w* to work|eligible to work|eligibility to work" +
    "|right to work|work permit|permiso de trabajo|autoriza\\w* (para|a) trabajar" +
    "|relocat\\w*|reubica\\w*|traslad\\w*|mudar\\w*|mudanza)\\b",
);

export function normalizePattern(value: string): string {
  const text = value
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .toLowerCase()
    .normalize("NFKD")
    .replace(/\p{M}/gu, "");
  return (text.match(/[a-z0-9]+/g) ?? []).join(" ");
}

export function isSensitivePattern(pattern: string): boolean {
  return BUILTIN_PATTERNS.has(pattern) || SENSITIVE_WORDING.test(normalizePattern(pattern));
}

export function allowedPolicies(pattern: string): CheckboxPolicy[] {
  return isSensitivePattern(pattern)
    ? ["ask_first", "never_auto"]
    : ["auto_fill", "ask_first", "never_auto"];
}

export function effectivePolicy(pattern: string, policy: CheckboxPolicy): CheckboxPolicy {
  return policy === "auto_fill" && isSensitivePattern(pattern) ? "ask_first" : policy;
}

export function checkboxRuleBody(
  pattern: string,
  policy: CheckboxPolicy,
  defaultValue: boolean | null,
) {
  return {
    policy: effectivePolicy(pattern, policy),
    default_value: defaultValue,
    confirm_auto_fill: false,
  };
}

export function defaultValueToOption(value: boolean | null): string {
  return value === null ? "" : String(value);
}

export function optionToDefaultValue(option: string): boolean | null {
  if (option === "true") return true;
  if (option === "false") return false;
  return null;
}

export function validateCustomPattern(
  value: string,
  existing: string[],
): "invalid" | "duplicate" | null {
  const trimmed = value.trim();
  const normalized = normalizePattern(trimmed);
  // The pattern travels in the URL path, where slashes and dot segments break routing.
  if (!normalized || trimmed.length > MAX_PATTERN_LENGTH || /[/\\]/.test(trimmed)) {
    return "invalid";
  }
  return existing.some((item) => normalizePattern(item) === normalized) ? "duplicate" : null;
}
