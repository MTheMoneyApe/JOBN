/**
 * On-demand content script. Injected only after an explicit popup click.
 * Reads text via textContent / value. Never injects markup, never submits forms,
 * never clicks Apply/Submit, never logs in, never solves CAPTCHA.
 */

type ContentRequest =
  | { type: "JOBN_PING" }
  | { type: "JOBN_EXTRACT_JOB" }
  | { type: "JOBN_INSPECT_FORMS" }
  | { type: "JOBN_FILL_FIELD"; fieldId: string; value: string; confirmed: boolean };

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

function collectControls() {
  const elements = Array.from(
    document.querySelectorAll("input, textarea, select"),
  ) as HTMLElement[];
  return elements.map((element, index) => {
    const input = element as HTMLInputElement;
    const fieldId = element.getAttribute("data-jobn-field") || `jobn-${index}`;
    element.setAttribute("data-jobn-field", fieldId);
    return {
      fieldId,
      tag: element.tagName.toLowerCase(),
      type: (input.type || "").toLowerCase(),
      name: input.name || "",
      id: element.id || "",
      label: labelFor(element),
      visible: visible(element),
    };
  });
}

function fillField(fieldId: string, value: string, confirmed: boolean): { ok: boolean; error?: string } {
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
  const text = `${labelFor(element)} ${element.textContent ?? ""}`;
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
      sendResponse(fillField(request.fieldId, request.value, request.confirmed === true));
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
