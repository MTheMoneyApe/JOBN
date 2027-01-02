/**
 * On-demand content script. Injected only after an explicit popup click.
 * Reads text via textContent / value. Never injects markup, never submits forms,
 * never clicks Apply/Submit, never logs in, never solves CAPTCHA.
 */

import { runBulkFill, type BulkEntry } from "./lib/bulk-fill.ts";
import { CAPTCHA_SCOPE, detectCaptcha, isCaptchaControl } from "./lib/captcha.ts";
import { fillChoice, isChoiceType } from "./lib/forms.ts";
import { assertNoSubmit } from "./lib/no-submit.ts";
import { resolveFillPolicy } from "./lib/sensitive.ts";

type ContentRequest =
  | { type: "JOBN_PING" }
  | { type: "JOBN_EXTRACT_JOB" }
  | { type: "JOBN_INSPECT_FORMS" }
  | { type: "JOBN_BULK_FILL"; entries: BulkEntry[]; confirmed: boolean }
  | { type: "JOBN_FILL_FIELD"; fieldId: string; value: string; confirmed: boolean; policy?: string };

function visible(element: Element): boolean {
  const style = window.getComputedStyle(element);
  if (style.display === "none" || style.visibility === "hidden") {
    return false;
  }
  const rect = element.getBoundingClientRect();
  return rect.width > 0 && rect.height > 0;
}

function collectJsonLd(): unknown[] {
  const nodes: unknown[] = [];
  const scripts = document.querySelectorAll('script[type="application/ld+json"]');
  for (const script of scripts) {
    const raw = script.textContent ?? "";
    try {
      nodes.push(JSON.parse(raw) as unknown);
    } catch {
      // Untrusted page text: ignore invalid JSON-LD.
    }
  }
  return nodes;
}

function collectSnapshot() {
  const h1 = Array.from(document.querySelectorAll("h1"))
    .map((node) => (node.textContent ?? "").trim())
    .filter(Boolean)
    .slice(0, 5);
  const main =
    document.querySelector("main") ??
    document.querySelector("[role='main']") ??
    document.body;
  return {
    url: location.href,
    documentTitle: document.title,
    hostname: location.hostname,
    h1,
    ogTitle: document.querySelector('meta[property="og:title"]')?.getAttribute("content") ?? "",
    ogSiteName:
      document.querySelector('meta[property="og:site_name"]')?.getAttribute("content") ?? "",
    metaDescription: document.querySelector('meta[name="description"]')?.getAttribute("content") ?? "",
    jsonLd: collectJsonLd(),
    mainText: (main?.textContent ?? "").slice(0, 50_000),
  };
}

function labelFor(element: HTMLElement): string {
  const labelledBy = element.getAttribute("aria-labelledby");
  if (labelledBy) {
    const text = labelledBy
      .split(/\s+/)
      .map((id) => document.getElementById(id)?.textContent ?? "")
      .join(" ");
    if (text.trim()) {
      return text;
    }
  }
  const aria = element.getAttribute("aria-label");
  if (aria) {
    return aria;
  }
  if (element.id) {
    const label = document.querySelector(`label[for="${CSS.escape(element.id)}"]`);
    if (label?.textContent) {
      return label.textContent;
    }
  }
  const parentLabel = element.closest("label");
  if (parentLabel?.textContent) {
    return parentLabel.textContent;
  }
  return (
    element.getAttribute("placeholder") ||
    element.getAttribute("name") ||
    element.id ||
    ""
  );
}

function groupLabelFor(element: HTMLElement): string {
  const group = element.closest("fieldset, [role='radiogroup'], [role='group']");
  if (!group) {
    return "";
  }
  const legend = group.querySelector("legend")?.textContent?.trim();
  if (legend) {
    return legend;
  }
  const labelledBy = group.getAttribute("aria-labelledby");
  if (labelledBy) {
    const text = labelledBy
      .split(/\s+/)
      .map((id) => document.getElementById(id)?.textContent ?? "")
      .join(" ")
      .trim();
    if (text) {
      return text;
    }
  }
  return group.getAttribute("aria-label")?.trim() ?? "";
}

function fieldLabelFor(element: HTMLElement): string {
  const input = element as HTMLInputElement;
  const type = (input.type || "").toLowerCase();
  const own = labelFor(element);
  if (!isChoiceType(type)) {
    return own;
  }
  const group = groupLabelFor(element);
  if (type === "radio") {
    return group || input.name || own;
  }
  // Keep the group question so a bare "Yes" checkbox is still classified correctly.
  return group && group !== own.trim() ? `${group} ${own}` : own;
}

type FormControl = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

const HIGHLIGHT_MS = 15_000;
const activeHighlights = new Map<HTMLElement, () => void>();

function isCaptchaElement(element: Element): boolean {
  return (
    isCaptchaControl(element.getAttribute("name"), element.id) ||
    element.closest(CAPTCHA_SCOPE) !== null
  );
}

function findField(fieldId: string): FormControl | null {
  const element = document.querySelector<FormControl>(
    `[data-jobn-field="${CSS.escape(fieldId)}"]`,
  );
  return element && !isCaptchaElement(element) ? element : null;
}

function choiceGroup(input: HTMLInputElement): HTMLInputElement[] {
  return input.type.toLowerCase() === "radio" && input.name
    ? Array.from(document.querySelectorAll<HTMLInputElement>('input[type="radio"]')).filter(
        (option) => option.name === input.name && option.form === input.form,
      )
    : [input];
}

function highlightField(element: FormControl): void {
  const target =
    ((element as HTMLInputElement).type === "radio" &&
      element.closest<HTMLElement>("fieldset, [role='radiogroup']")) ||
    element;
  activeHighlights.get(target)?.();
  const { outline, outlineOffset } = target.style;
  target.style.outline = "2px solid rgba(214, 150, 20, 0.75)";
  target.style.outlineOffset = "2px";
  const clear = () => {
    window.clearTimeout(timer);
    target.style.outline = outline;
    target.style.outlineOffset = outlineOffset;
    target.removeEventListener("input", clear);
    activeHighlights.delete(target);
  };
  const timer = window.setTimeout(clear, HIGHLIGHT_MS);
  target.addEventListener("input", clear);
  activeHighlights.set(target, clear);
}

function collectControls() {
  const elements = Array.from(
    document.querySelectorAll("input, textarea, select"),
  ) as HTMLElement[];
  const radioGroups = new Set<string>();
  const controls = [];
  for (const [index, element] of elements.entries()) {
    const input = element as HTMLInputElement;
    if (isCaptchaElement(element)) {
      continue;
    }
    const type = (input.type || "").toLowerCase();
    const fieldId = element.getAttribute("data-jobn-field") || `jobn-${index}`;
    element.setAttribute("data-jobn-field", fieldId);
    const isVisible = visible(element);
    if (type === "radio" && input.name && isVisible) {
      const key = input.name;
      if (radioGroups.has(key)) {
        continue;
      }
      radioGroups.add(key);
    }
    controls.push({
      fieldId,
      tag: element.tagName.toLowerCase(),
      type,
      name: input.name || "",
      id: element.id || "",
      label: fieldLabelFor(element),
      visible: isVisible,
    });
  }
  return controls;
}

function fillField(
  fieldId: string,
  value: string,
  confirmed: boolean,
  policy?: string,
): { ok: boolean; error?: string } {
  if (policy === "never_auto") {
    return { ok: false, error: "Este campo está bloqueado y debes responderlo tú." };
  }
  if (!confirmed) {
    return { ok: false, error: "Rellenar requiere tu confirmación explícita." };
  }
  const element = findField(fieldId);
  if (!element) {
    return { ok: false, error: "El campo ya no está disponible en la página." };
  }
  const tag = element.tagName.toLowerCase();
  const type = ((element as HTMLInputElement).type || "").toLowerCase();
  const text = `${fieldLabelFor(element)} ${element.textContent ?? ""}`;
  if (
    type === "submit" ||
    type === "button" ||
    type === "password" ||
    type === "file" ||
    type === "hidden" ||
    /\b(submit|apply)\b/i.test(text)
  ) {
    return { ok: false, error: "JOBN nunca rellena contraseñas ni pulsa Enviar o Apply." };
  }
  if (policy === "auto_fill" && resolveFillPolicy(policy, text, element.name) !== "auto_fill") {
    return { ok: false, error: "Los campos sensibles no se pueden rellenar automáticamente." };
  }
  if (tag === "input" && isChoiceType(type)) {
    const input = element as HTMLInputElement;
    return fillChoice(input, value, choiceGroup(input), labelFor);
  }
  if (tag === "select") {
    const select = element as HTMLSelectElement;
    const match = Array.from(select.options).find(
      (option) => option.textContent?.trim() === value || option.value === value,
    );
    if (!match) {
      return { ok: false, error: "Ninguna opción coincide. Copia el valor y elígela tú." };
    }
    select.value = match.value;
  } else {
    (element as HTMLInputElement | HTMLTextAreaElement).value = value;
  }
  element.dispatchEvent(new Event("input", { bubbles: true }));
  element.dispatchEvent(new Event("change", { bubbles: true }));
  return { ok: true };
}

function bulkFill(entries: BulkEntry[], confirmed: boolean) {
  return runBulkFill<FormControl>(entries, confirmed, {
    detect: () => detectCaptcha(document),
    find: findField,
    describe: (element) => ({
      tag: element.tagName,
      type: element.type,
      text: fieldLabelFor(element),
      name: element.name,
      id: element.id,
    }),
    fill: (element, fieldId, value) => {
      const input = element as HTMLInputElement;
      assertNoSubmit({ tag: element.tagName, type: element.type, name: element.name, id: element.id });
      if (element.disabled || input.readOnly || !visible(element)) {
        return { ok: false };
      }
      // Never overwrite something the user already entered.
      const type = (element.type || "").toLowerCase();
      const occupied = isChoiceType(type)
        ? choiceGroup(input).some((option) => option.checked)
        : element.tagName.toLowerCase() !== "select" && element.value.trim() !== "";
      if (occupied) {
        return { ok: false };
      }
      return fillField(fieldId, value, true, "auto_fill");
    },
    highlight: highlightField,
  });
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  const request = message as ContentRequest;
  try {
    if (request.type === "JOBN_PING") {
      sendResponse({ ok: true });
      return;
    }
    if (request.type === "JOBN_EXTRACT_JOB") {
      sendResponse({ ok: true, snapshot: collectSnapshot() });
      return;
    }
    if (request.type === "JOBN_INSPECT_FORMS") {
      sendResponse({
        ok: true,
        controls: collectControls(),
        url: location.href,
        ...detectCaptcha(document),
      });
      return;
    }
    if (request.type === "JOBN_BULK_FILL") {
      sendResponse(bulkFill(request.entries ?? [], request.confirmed === true));
      return;
    }
    if (request.type === "JOBN_FILL_FIELD") {
      sendResponse(fillField(request.fieldId, request.value, request.confirmed === true, request.policy));
      return;
    }
    sendResponse({ ok: false, error: "Solicitud desconocida." });
  } catch (error) {
    sendResponse({
      ok: false,
      error: error instanceof Error ? error.message : "No se pudo acceder a la página.",
    });
  }
});
