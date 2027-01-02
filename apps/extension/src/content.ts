/**
 * On-demand content script. Injected only after an explicit popup click.
 * Reads text via textContent / value. Never injects markup, never submits forms,
 * never clicks Apply/Submit, never logs in, never solves CAPTCHA.
 */

import { fillChoice, isChoiceType } from "./lib/forms.ts";
import { resolveFillPolicy } from "./lib/sensitive.ts";

type ContentRequest =
  | { type: "JOBN_PING" }
  | { type: "JOBN_EXTRACT_JOB" }
  | { type: "JOBN_INSPECT_FORMS" }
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

function collectControls() {
  const elements = Array.from(
    document.querySelectorAll("input, textarea, select"),
  ) as HTMLElement[];
  const radioGroups = new Set<string>();
  const controls = [];
  for (const [index, element] of elements.entries()) {
    const input = element as HTMLInputElement;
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
    return { ok: false, error: "This field is blocked and must be answered manually." };
  }
  if (!confirmed) {
    return { ok: false, error: "Fill requires explicit user confirmation." };
  }
  const element = document.querySelector(`[data-jobn-field="${CSS.escape(fieldId)}"]`) as
    | HTMLInputElement
    | HTMLTextAreaElement
    | HTMLSelectElement
    | null;
  if (!element) {
    return { ok: false, error: "Field is no longer on the page." };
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
    return { ok: false, error: "JOBN never fills passwords or clicks Submit/Apply." };
  }
  if (policy === "auto_fill" && resolveFillPolicy(policy, text, element.name) !== "auto_fill") {
    return { ok: false, error: "Sensitive fields cannot be filled automatically." };
  }
  if (tag === "input" && isChoiceType(type)) {
    const input = element as HTMLInputElement;
    const group =
      type === "radio" && input.name
        ? Array.from(document.querySelectorAll<HTMLInputElement>('input[type="radio"]')).filter(
            (option) => option.name === input.name && option.form === input.form,
          )
        : [input];
    return fillChoice(input, value, group, labelFor);
  }
  if (tag === "select") {
    const select = element as HTMLSelectElement;
    const match = Array.from(select.options).find(
      (option) => option.textContent?.trim() === value || option.value === value,
    );
    if (!match) {
      return { ok: false, error: "No matching option. Copy the value and choose it yourself." };
    }
    select.value = match.value;
  } else {
    (element as HTMLInputElement | HTMLTextAreaElement).value = value;
  }
  element.dispatchEvent(new Event("input", { bubbles: true }));
  element.dispatchEvent(new Event("change", { bubbles: true }));
  return { ok: true };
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
      sendResponse({ ok: true, controls: collectControls(), url: location.href });
      return;
    }
    if (request.type === "JOBN_FILL_FIELD") {
      sendResponse(fillField(request.fieldId, request.value, request.confirmed === true, request.policy));
      return;
    }
    sendResponse({ ok: false, error: "Unknown request" });
  } catch (error) {
    sendResponse({
      ok: false,
      error: error instanceof Error ? error.message : "Content script failed",
    });
  }
});
