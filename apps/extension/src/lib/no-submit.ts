const SUBMIT_TEXT_RE =
  /\b(submit|apply|send application|enviar|postular|confirm application|complete application)\b/i;

export interface ControlLike {
  tag?: string | null;
  type?: string | null;
  text?: string | null;
  name?: string | null;
  id?: string | null;
}

export function isSubmitControl(control: ControlLike): boolean {
  const tag = (control.tag ?? "").toLowerCase();
  const type = (control.type ?? "").toLowerCase();
  const text = `${control.text ?? ""} ${control.name ?? ""} ${control.id ?? ""}`;
  if (type === "submit" || type === "image") {
    return true;
  }
  if (tag === "button" && (type === "" || type === "submit")) {
    return SUBMIT_TEXT_RE.test(text) || type === "submit";
  }
  if (tag === "input" && type === "submit") {
    return true;
  }
  return SUBMIT_TEXT_RE.test(text) && (tag === "button" || type === "submit");
}

export function assertNoSubmit(control: ControlLike): void {
  if (isSubmitControl(control)) {
    throw new Error("JOBN never clicks Submit or Apply buttons.");
  }
}

export const FORBIDDEN_AUTOMATION = [
  "form.submit",
  "HTMLFormElement.submit",
  "requestSubmit",
  "auto-submit",
  "autosubmit",
] as const;
