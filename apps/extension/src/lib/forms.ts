import { isManualOnlyForAssist, resolveFillPolicy, type FillPolicy } from "./sensitive.ts";
import { toPlainText } from "./sanitize.ts";
import { assertNoSubmit, isSubmitControl } from "./no-submit.ts";

export interface RawFormControl {
  fieldId: string;
  tag: string;
  type: string;
  name: string;
  id: string;
  label: string;
  visible: boolean;
}

export interface InspectedField {
  field_id: string;
  label: string;
  name: string | null;
  input_type: string | null;
  tag: string | null;
  manual_only: boolean;
}

const SKIP_TYPES = new Set(["hidden", "submit", "button", "reset", "image", "password", "file"]);

export function inspectFormControls(controls: RawFormControl[]): InspectedField[] {
  const fields: InspectedField[] = [];
  const radioGroups = new Set<string>();
  for (const control of controls) {
    if (!control.visible) {
      continue;
    }
    if (isSubmitControl({ tag: control.tag, type: control.type, text: control.label, name: control.name, id: control.id })) {
      continue;
    }
    const type = (control.type || "").toLowerCase();
    if (SKIP_TYPES.has(type)) {
      continue;
    }
    const label = toPlainText(control.label || control.name || control.id, 2000);
    if (!label) {
      continue;
    }
    if (type === "radio" && control.name) {
      if (radioGroups.has(control.name)) {
        continue;
      }
      radioGroups.add(control.name);
    }
    fields.push({
      field_id: control.fieldId,
      label,
      name: control.name || null,
      input_type: control.type || null,
      tag: control.tag || null,
      manual_only: isManualOnlyForAssist(label),
    });
  }
  return fields.slice(0, 80);
}

export function canOfferFill(field: InspectedField, suggestedValue: string | null, manualOnly: boolean): boolean {
  if (manualOnly || field.manual_only) {
    return false;
  }
  return Boolean(suggestedValue && suggestedValue.trim());
}

export interface FillDecision {
  policy: FillPolicy;
  canFill: boolean;
  /** Every fill needs confirmation: per field, or once for a batch of auto_fill fields. */
  requiresConfirmation: boolean;
}

export function decideFill(field: {
  label: string;
  name?: string | null;
  policy?: unknown;
  suggested_value: string | null;
  manual_only: boolean;
}): FillDecision {
  const policy = resolveFillPolicy(field.policy, field.label, field.name);
  const canFill =
    policy !== "never_auto" && !field.manual_only && Boolean(field.suggested_value?.trim());
  return { policy, canFill, requiresConfirmation: true };
}

export function isChoiceType(type: string | null | undefined): boolean {
  const normalized = (type ?? "").toLowerCase();
  return normalized === "checkbox" || normalized === "radio";
}

function normalizeChoice(value: string | null | undefined): string {
  return (value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .trim()
    .toLowerCase();
}

const TRUE_CHOICES = new Set(["true", "yes", "si", "1"]);
const FALSE_CHOICES = new Set(["false", "no", "0"]);

export function parseChoice(value: string | null | undefined): boolean | null {
  const normalized = normalizeChoice(value);
  if (TRUE_CHOICES.has(normalized)) {
    return true;
  }
  if (FALSE_CHOICES.has(normalized)) {
    return false;
  }
  return null;
}

export function describeChoice(type: string | null | undefined, value: string): string {
  if (!isChoiceType(type)) {
    return value;
  }
  const choice = parseChoice(value);
  if (choice === null) {
    return value;
  }
  if ((type ?? "").toLowerCase() === "checkbox") {
    return choice ? "Marcar casilla" : "Desmarcar casilla";
  }
  return choice ? "Sí" : "No";
}

export interface ChoiceControl {
  type: string;
  value: string;
  checked: boolean;
  disabled?: boolean;
  name?: string;
  id?: string;
  dispatchEvent(event: Event): boolean;
}

export interface FillResult {
  ok: boolean;
  error?: string;
}

function setChecked(control: ChoiceControl, checked: boolean): FillResult {
  assertNoSubmit({ tag: "input", type: control.type, name: control.name, id: control.id });
  if (control.disabled) {
    return { ok: false, error: "Este control está deshabilitado." };
  }
  control.checked = checked;
  control.dispatchEvent(new Event("input", { bubbles: true }));
  control.dispatchEvent(new Event("change", { bubbles: true }));
  return { ok: true };
}

/** Sets .checked on a checkbox or radio group. Never rewrites .value and never clicks. */
export function fillChoice<T extends ChoiceControl>(
  control: T,
  value: string,
  group: T[] = [control],
  optionLabel: (option: T) => string = () => "",
): FillResult {
  const choice = parseChoice(value);
  if (control.type.toLowerCase() === "checkbox") {
    if (choice === null) {
      return { ok: false, error: "Esta casilla necesita un valor de sí o no." };
    }
    return setChecked(control, choice);
  }
  const wanted = normalizeChoice(value);
  const candidates = (option: T) => [normalizeChoice(optionLabel(option)), normalizeChoice(option.value)];
  let matches = group.filter((option) => wanted !== "" && candidates(option).includes(wanted));
  if (matches.length === 0 && choice !== null) {
    // Only worded yes/no options are mapped; numeric codes are ambiguous.
    matches = group.filter((option) =>
      candidates(option).some(
        (candidate) => !/^\d+$/.test(candidate) && parseChoice(candidate) === choice,
      ),
    );
  }
  if (matches.length !== 1) {
    return { ok: false, error: "Ninguna opción coincide. Elígela tú." };
  }
  return setChecked(matches[0]!, true);
}
