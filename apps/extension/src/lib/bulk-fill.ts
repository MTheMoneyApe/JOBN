import type { CaptchaStatus } from "./captcha.ts";
import { decideFill, type FillResult } from "./forms.ts";
import { isSubmitControl, type ControlLike } from "./no-submit.ts";

export interface BulkCandidate {
  field_id: string;
  label: string;
  name?: string | null;
  policy?: unknown;
  suggested_value: string | null;
  manual_only: boolean;
}

export interface BulkEntry {
  fieldId: string;
  policy: string;
  value?: string;
}

export interface BulkPlan {
  entries: BulkEntry[];
  autoCount: number;
  askCount: number;
  manualCount: number;
}

export interface BulkResult extends CaptchaStatus {
  ok: boolean;
  error?: string;
  filled: string[];
  failed: string[];
}

export function planBulkFill(fields: BulkCandidate[]): BulkPlan {
  const plan: BulkPlan = { entries: [], autoCount: 0, askCount: 0, manualCount: 0 };
  for (const field of fields) {
    const { policy, canFill } = decideFill(field);
    if (policy === "never_auto" || field.manual_only) {
      plan.manualCount += 1;
    } else if (policy === "auto_fill" && canFill) {
      plan.autoCount += 1;
      plan.entries.push({ fieldId: field.field_id, policy, value: field.suggested_value ?? "" });
    } else {
      plan.askCount += 1;
      plan.entries.push({ fieldId: field.field_id, policy: "ask_first" });
    }
  }
  return plan;
}

export function canBulkFill(plan: BulkPlan, captchaDetected: boolean): boolean {
  return plan.autoCount > 0 && !captchaDetected;
}

export function bulkButtonLabel(count: number): string {
  return `Rellenar campos Auto (${count})`;
}

export function bulkConfirmPrompt(count: number): string {
  return `¿Rellenar ${count} campo(s) Auto? Los demás campos no se modifican y JOBN no enviará el formulario.`;
}

export interface BulkTarget<T> {
  detect(): CaptchaStatus;
  find(fieldId: string): T | null;
  describe(target: T): ControlLike;
  fill(target: T, fieldId: string, value: string): FillResult;
  highlight(target: T): void;
}

const BULK_TAGS = new Set(["input", "textarea", "select"]);
const BULK_BLOCKED_TYPES = new Set(["submit", "button", "reset", "image", "hidden", "file", "password"]);

/** Runs in the page. Re-checks every guard so the popup is never the only barrier. */
export function runBulkFill<T>(
  entries: BulkEntry[],
  confirmed: boolean,
  target: BulkTarget<T>,
): BulkResult {
  const result: BulkResult = {
    ok: true,
    captchaDetected: false,
    captchaType: null,
    filled: [],
    failed: [],
  };
  if (confirmed !== true) {
    return { ...result, ok: false, error: "El relleno en bloque requiere tu confirmación." };
  }
  const paused = (): boolean => {
    const status = target.detect();
    if (status.captchaDetected) {
      Object.assign(result, status, { ok: false });
    }
    return status.captchaDetected;
  };
  if (paused()) {
    return result;
  }
  for (const entry of entries) {
    if (entry.policy !== "auto_fill" && entry.policy !== "ask_first") {
      continue;
    }
    const element = target.find(entry.fieldId);
    const control = element ? target.describe(element) : null;
    const allowed =
      element !== null &&
      control !== null &&
      BULK_TAGS.has((control.tag ?? "").toLowerCase()) &&
      !BULK_BLOCKED_TYPES.has((control.type ?? "").toLowerCase()) &&
      !isSubmitControl(control);
    if (entry.policy === "ask_first") {
      if (allowed) target.highlight(element as T);
      continue;
    }
    // Filling one field can make the page reveal a CAPTCHA.
    if (paused()) {
      return result;
    }
    let ok = false;
    if (allowed && typeof entry.value === "string" && entry.value.trim()) {
      try {
        ok = target.fill(element as T, entry.fieldId, entry.value).ok;
      } catch {
        ok = false;
      }
    }
    (ok ? result.filled : result.failed).push(entry.fieldId);
  }
  return result;
}

export function bulkSummary(result: BulkResult, plan: BulkPlan): string {
  const parts = [
    `Campos Auto rellenados: ${result.filled.length}.`,
    `Preguntar primero pendientes de revisión: ${plan.askCount}.`,
    `Manual / Bloqueado que requieren acción manual: ${plan.manualCount}.`,
  ];
  if (result.failed.length > 0) {
    parts.push(`No se pudieron rellenar ${result.failed.length} campo(s) Auto; complétalos tú.`);
  }
  parts.push("Revisa el formulario y envíalo tú.");
  return parts.join(" ");
}
