import { extractJobFromSnapshot, type PageSnapshot } from "./lib/extract.ts";
import {
  decideFill,
  describeChoice,
  inspectFormControls,
  isChoiceType,
  type InspectedField,
  type RawFormControl,
} from "./lib/forms.ts";
import { DEFAULT_API_BASE, normalizeLoopbackApiBase } from "./lib/loopback.ts";
import { toPlainText } from "./lib/sanitize.ts";
import { POLICY_LABELS, type FillPolicy } from "./lib/sensitive.ts";

interface ApiResult {
  ok: boolean;
  status: number;
  payload?: unknown;
  error?: { code?: string; message?: string };
}

interface AssistField {
  field_id: string;
  label: string;
  action: string;
  suggested_value: string | null;
  policy?: FillPolicy;
  manual_only: boolean;
  reason: string;
}

const statusLine = document.querySelector("#status-line") as HTMLParagraphElement;
const feedback = document.querySelector("#feedback") as HTMLParagraphElement;
const apiBaseInput = document.querySelector("#api-base") as HTMLInputElement;
const tokenInput = document.querySelector("#session-token") as HTMLInputElement;
const captureForm = document.querySelector("#capture-form") as HTMLFormElement;
const assistPanel = document.querySelector("#panel-assist") as HTMLElement;
const capturePanel = document.querySelector("#panel-capture") as HTMLElement;
const applicationSelect = document.querySelector("#application-select") as HTMLSelectElement;
const assistFields = document.querySelector("#assist-fields") as HTMLDivElement;

function setFeedback(message: string): void {
  feedback.textContent = message;
}

function setText(id: string, value: string): void {
  const element = document.querySelector(id) as HTMLInputElement | HTMLTextAreaElement;
  element.value = value;
}

async function activeTabId(): Promise<number> {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tabId = tabs[0]?.id;
  if (!tabId) {
    throw new Error("No hay una pestaña activa.");
  }
  return tabId;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

async function injectAndSend(message: unknown): Promise<Record<string, unknown>> {
  const tabId = await activeTabId();
  const injected = (await chrome.runtime.sendMessage({ type: "JOBN_INJECT", tabId })) as
    | { ok?: boolean; error?: string }
    | undefined;
  if (injected && injected.ok === false) {
    throw new Error(injected.error ?? "No se pudo preparar la página.");
  }
  let lastError: unknown;
  for (const waitMs of [0, 50, 150]) {
    if (waitMs > 0) {
      await sleep(waitMs);
    }
    try {
      const response = (await chrome.tabs.sendMessage(tabId, message)) as
        | Record<string, unknown>
        | undefined;
      if (response) {
        return response;
      }
    } catch (error) {
      lastError = error;
    }
  }
  throw lastError instanceof Error ? lastError : new Error("Sin respuesta de la página.");
}

async function api(path: string, method = "GET", body?: unknown): Promise<ApiResult> {
  return (await chrome.runtime.sendMessage({
    type: "JOBN_API",
    path,
    method,
    body,
  })) as ApiResult;
}

function apiError(result: ApiResult): string {
  if (result.error?.message) {
    return result.error.message;
  }
  if (result.status === 0) {
    return "JOBN Desktop o la API local están cerrados. Ábrelos y, si el puerto de Desktop cambió, copia de nuevo la URL y el token desde Ajustes.";
  }
  if (result.status === 401) {
    return "Sesión local inválida. Revisa el token o vuelve a copiarlo desde Ajustes.";
  }
  if (result.status === 423) {
    return "El almacenamiento cifrado está bloqueado. Desbloquea JOBN y pulsa Reintentar.";
  }
  const payload = result.payload as { detail?: { error?: { message?: string } }; error?: { message?: string } } | undefined;
  return (
    payload?.error?.message ||
    payload?.detail?.error?.message ||
    `La API respondió ${result.status}.`
  );
}

async function refreshStatus(): Promise<void> {
  const stored = await chrome.storage.local.get(["jobnLoopbackBase"]);
  const base =
    typeof stored.jobnLoopbackBase === "string" ? stored.jobnLoopbackBase : DEFAULT_API_BASE;
  apiBaseInput.value = base;
  const status = (await chrome.runtime.sendMessage({ type: "JOBN_STATUS" })) as {
    message?: string;
  };
  statusLine.textContent = status.message ?? "Estado desconocido.";
}

async function saveConnection(): Promise<void> {
  const base = normalizeLoopbackApiBase(apiBaseInput.value || DEFAULT_API_BASE);
  await chrome.storage.local.set({ jobnLoopbackBase: base });
  const token = tokenInput.value.trim();
  if (token) {
    await chrome.storage.session.set({ jobnSessionToken: token });
    tokenInput.value = "";
  }
  await refreshStatus();
}

async function extractJob(): Promise<void> {
  setFeedback("Leyendo la página actual…");
  const response = await injectAndSend({ type: "JOBN_EXTRACT_JOB" });
  if (!response.ok) {
    throw new Error(String(response.error ?? "No se pudo leer la oferta."));
  }
  const extracted = extractJobFromSnapshot(response.snapshot as PageSnapshot);
  setText("#job-title", extracted.title);
  setText("#job-company", extracted.company);
  setText("#job-location", extracted.location);
  setText("#job-url", extracted.url);
  setText("#job-description", extracted.description);
  captureForm.hidden = false;
  setFeedback("Revisa y edita los datos antes de guardar. Nada se guarda todavía.");
}

async function saveJob(event: Event): Promise<void> {
  event.preventDefault();
  const payload = {
    title: toPlainText((document.querySelector("#job-title") as HTMLInputElement).value, 300),
    company: toPlainText((document.querySelector("#job-company") as HTMLInputElement).value, 200),
    location: toPlainText((document.querySelector("#job-location") as HTMLInputElement).value, 200) || null,
    url: (document.querySelector("#job-url") as HTMLInputElement).value.trim(),
    description:
      toPlainText((document.querySelector("#job-description") as HTMLTextAreaElement).value, 50_000) ||
      null,
  };
  const result = await api("/api/v1/jobs/capture", "POST", payload);
  if (!result.ok) {
    throw new Error(apiError(result));
  }
  const body = result.payload as { deduplicated?: boolean; job?: { title?: string } };
  const saved = body.deduplicated
    ? "Oferta actualizada en JOBN (URL ya existente)."
    : `Oferta guardada: ${body.job?.title ?? payload.title}.`;
  setFeedback(
    `${saved} Siguiente paso: ábrela en Explorar (/jobs) en JOBN Desktop y pulsa Calcular afinidad.`,
  );
}

async function loadApplications(): Promise<void> {
  const result = await api("/api/v1/extension/applications");
  applicationSelect.replaceChildren();
  if (!result.ok) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = apiError(result);
    applicationSelect.append(option);
    return;
  }
  const items = (result.payload as Array<{ id: string; job_title: string; company: string }>) ?? [];
  if (items.length === 0) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "No hay paquetes aprobados";
    applicationSelect.append(option);
    return;
  }
  for (const item of items) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = `${item.job_title} · ${item.company}`;
    applicationSelect.append(option);
  }
}

function renderAssistFields(fields: AssistField[], inspected: InspectedField[]): void {
  assistFields.replaceChildren();
  const byId = new Map(inspected.map((item) => [item.field_id, item]));
  for (const field of fields) {
    const local = byId.get(field.field_id);
    const decision = decideFill({ ...field, name: local?.name ?? null });
    const card = document.createElement("div");
    card.className = "field-card";
    const title = document.createElement("p");
    title.textContent = field.label;
    const badge = document.createElement("span");
    badge.className = `policy policy-${decision.policy}`;
    badge.textContent = POLICY_LABELS[decision.policy];
    card.append(title, badge);
    const reason = document.createElement("p");
    reason.className = "field-reason";
    reason.textContent = field.reason;
    card.append(reason);
    const fill = document.createElement("button");
    fill.type = "button";
    fill.textContent = "Rellenar este campo";
    if (!decision.canFill) {
      if (decision.policy === "never_auto" || field.manual_only) {
        reason.className = "field-reason manual";
        reason.textContent = `Solo manual: ${field.reason}`;
      }
      fill.disabled = true;
      fill.title = "Responde este campo tú en el formulario.";
      card.append(fill);
      assistFields.append(card);
      continue;
    }
    const suggested = field.suggested_value ?? "";
    const shown = describeChoice(local?.input_type, suggested);
    const value = document.createElement("p");
    value.textContent = shown;
    card.append(value);
    if (!isChoiceType(local?.input_type)) {
      const copy = document.createElement("button");
      copy.type = "button";
      copy.textContent = "Copiar";
      copy.addEventListener("click", async () => {
        await navigator.clipboard.writeText(suggested);
        setFeedback("Valor copiado. Pégalo tú en el formulario.");
      });
      card.append(copy);
    }
    fill.addEventListener("click", () => {
      void (async () => {
        if (decision.policy === "never_auto" || !decision.canFill) {
          return;
        }
        const prompt =
          decision.policy === "ask_first"
            ? `Confirma antes de rellenar «${field.label}» con «${shown}». JOBN no enviará el formulario.`
            : "¿Rellenar solo este campo? JOBN no enviará el formulario.";
        if (decision.requiresConfirmation && !window.confirm(prompt)) {
          return;
        }
        const response = await injectAndSend({
          type: "JOBN_FILL_FIELD",
          fieldId: field.field_id,
          value: suggested,
          confirmed: true,
          policy: decision.policy,
        });
        if (!response.ok) {
          throw new Error(String(response.error ?? "No se pudo rellenar el campo."));
        }
        setFeedback("Campo rellenado. Revisa el formulario y envíalo tú.");
      })().catch((error: unknown) =>
        setFeedback(error instanceof Error ? error.message : "No se pudo rellenar el campo."),
      );
    });
    card.append(fill);
    assistFields.append(card);
  }
}

async function inspectForm(): Promise<void> {
  const applicationId = applicationSelect.value;
  if (!applicationId) {
    throw new Error("Selecciona un paquete de candidatura aprobado.");
  }
  const inspected = await injectAndSend({ type: "JOBN_INSPECT_FORMS" });
  if (!inspected.ok) {
    throw new Error(String(inspected.error ?? "No se pudieron leer los campos."));
  }
  const fields = inspectFormControls((inspected.controls as RawFormControl[]) ?? []);
  const result = await api("/api/v1/extension/form-assist", "POST", {
    application_id: applicationId,
    page_url: inspected.url,
    fields: fields.map((field) => ({
      field_id: field.field_id,
      label: field.label,
      name: field.name,
      input_type: field.input_type,
      tag: field.tag,
    })),
  });
  if (!result.ok) {
    throw new Error(apiError(result));
  }
  const payload = result.payload as { fields: AssistField[]; auto_submit?: boolean };
  if (payload.auto_submit) {
    throw new Error("Respuesta insegura: auto_submit no está permitido.");
  }
  renderAssistFields(payload.fields ?? [], fields);
  setFeedback("Revisa cada campo. Nada se envía automáticamente.");
}

function showTab(which: "capture" | "assist"): void {
  const capture = which === "capture";
  capturePanel.hidden = !capture;
  assistPanel.hidden = capture;
  (document.querySelector("#tab-capture") as HTMLButtonElement).ariaPressed = String(capture);
  (document.querySelector("#tab-assist") as HTMLButtonElement).ariaPressed = String(!capture);
  if (!capture) {
    loadApplications().catch((error: unknown) =>
      setFeedback(error instanceof Error ? error.message : "No se pudieron cargar paquetes."),
    );
  }
}

document.querySelector("#save-connection")?.addEventListener("click", () => {
  saveConnection().catch((error: unknown) =>
    setFeedback(error instanceof Error ? error.message : "No se pudo guardar la conexión."),
  );
});
document.querySelector("#refresh-status")?.addEventListener("click", () => {
  refreshStatus().catch((error: unknown) =>
    setFeedback(error instanceof Error ? error.message : "No se pudo comprobar la API."),
  );
});
document.querySelector("#extract-job")?.addEventListener("click", () => {
  extractJob().catch((error: unknown) =>
    setFeedback(error instanceof Error ? error.message : "No se pudo leer la oferta."),
  );
});
captureForm.addEventListener("submit", (event) => {
  saveJob(event).catch((error: unknown) =>
    setFeedback(error instanceof Error ? error.message : "No se pudo guardar la oferta."),
  );
});
document.querySelector("#inspect-form")?.addEventListener("click", () => {
  inspectForm().catch((error: unknown) =>
    setFeedback(error instanceof Error ? error.message : "No se pudo inspeccionar el formulario."),
  );
});
document.querySelector("#tab-capture")?.addEventListener("click", () => showTab("capture"));
document.querySelector("#tab-assist")?.addEventListener("click", () => showTab("assist"));

refreshStatus().catch((error: unknown) => {
  statusLine.textContent = error instanceof Error ? error.message : "Sin conexión.";
});
