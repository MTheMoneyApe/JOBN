import { isManualOnlyForAssist } from "./sensitive.ts";
import { toPlainText } from "./sanitize.ts";
import { isSubmitControl } from "./no-submit.ts";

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
