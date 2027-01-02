import { markSubmittedRequest, type MarkSubmittedMessage } from "./lib/mark-submitted.ts";
import { DEFAULT_API_BASE, normalizeLoopbackApiBase } from "./lib/loopback.ts";

const CONFIG_KEY = "jobnLoopbackBase";
const SESSION_KEY = "jobnSessionToken";

interface ApiRequest {
  type: "JOBN_API";
  path: string;
  method?: string;
  body?: unknown;
}

interface StatusRequest {
  type: "JOBN_STATUS";
}

interface InjectRequest {
  type: "JOBN_INJECT";
  tabId: number;
}

type BackgroundMessage = ApiRequest | StatusRequest | InjectRequest | MarkSubmittedMessage | { type: string };

async function getConfig(): Promise<{ base: string; token: string | null }> {
  const local = await chrome.storage.local.get([CONFIG_KEY]);
  const session = await chrome.storage.session.get([SESSION_KEY]);
  const base = normalizeLoopbackApiBase(
    typeof local[CONFIG_KEY] === "string" ? (local[CONFIG_KEY] as string) : DEFAULT_API_BASE,
  );
  const token = typeof session[SESSION_KEY] === "string" ? (session[SESSION_KEY] as string) : null;
  return { base, token };
}

async function fetchSession(base: string): Promise<string | null> {
  try {
    const response = await fetch(`${base}/api/session`, { method: "GET" });
    if (!response.ok) {
      return null;
    }
    const payload = (await response.json()) as { token?: unknown };
    return typeof payload.token === "string" && payload.token ? payload.token : null;
  } catch {
    return null;
  }
}

async function ensureToken(base: string, existing: string | null): Promise<string | null> {
  if (existing) {
    return existing;
  }
  const token = await fetchSession(base);
  if (token) {
    await chrome.storage.session.set({ [SESSION_KEY]: token });
  }
  return token;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

async function pingContentScript(tabId: number): Promise<boolean> {
  try {
    const response = (await chrome.tabs.sendMessage(tabId, { type: "JOBN_PING" })) as
      | { ok?: boolean }
      | undefined;
    return response?.ok === true;
  } catch {
    return false;
  }
}

async function injectContentScript(tabId: number): Promise<{ ok: boolean; error?: string }> {
  await chrome.scripting.executeScript({
    target: { tabId },
    files: ["content.js"],
  });
  for (const waitMs of [0, 40, 120]) {
    if (waitMs > 0) {
      await sleep(waitMs);
    }
    if (await pingContentScript(tabId)) {
      return { ok: true };
    }
  }
  return {
    ok: false,
    error: "La página aún no responde. Vuelve a pulsar la acción.",
  };
}

async function apiCall(path: string, method: string, body: unknown): Promise<unknown> {
  if (!path.startsWith("/")) {
    throw new Error("La ruta de la API debe ser relativa.");
  }
  const { base, token: stored } = await getConfig();
  const token = await ensureToken(base, stored);
  const headers: Record<string, string> = { Accept: "application/json" };
  if (token) {
    headers["X-JOBN-Session"] = token;
  }
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  let response: Response;
  try {
    response = await fetch(`${base}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    return {
      ok: false,
      status: 0,
      error: {
        code: "api_unreachable",
        message:
          "JOBN Desktop o la API local están cerrados. Ábrelos en este equipo. Si usas Desktop, el puerto cambia en cada arranque: copia de nuevo la URL y el token desde Ajustes → Emparejamiento de la extensión y pulsa Reintentar.",
      },
    };
  }
  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text) as unknown;
    } catch {
      payload = { message: text.slice(0, 200) };
    }
  }
  return { ok: response.ok, status: response.status, payload };
}

async function connectionStatus(): Promise<unknown> {
  let base: string;
  try {
    ({ base } = await getConfig());
  } catch (error) {
    return {
      reachable: false,
      locked: null,
      session: false,
      base: DEFAULT_API_BASE,
      message: error instanceof Error ? error.message : "URL local no válida.",
    };
  }
  try {
    const health = await fetch(`${base}/health`);
    if (!health.ok) {
      return {
        reachable: false,
        locked: null,
        session: false,
        base,
        message: "La API local de JOBN no respondió correctamente.",
      };
    }
  } catch {
    return {
      reachable: false,
      locked: null,
      session: false,
      base,
      message:
        "JOBN Desktop o la API local están cerrados. Ábrelos en este equipo. Si usas Desktop, el puerto cambia en cada arranque: copia de nuevo la URL y el token desde Ajustes → Emparejamiento de la extensión y pulsa Reintentar.",
    };
  }

  const { token: stored } = await getConfig();
  const token = await ensureToken(base, stored);
  if (!token) {
    return {
      reachable: true,
      locked: null,
      session: false,
      desktopTokenRequired: true,
      base,
      message:
        "La API local está en marcha, pero falta el token de sesión. Si usas JOBN Desktop, copia la URL y el token desde Ajustes → Emparejamiento de la extensión.",
    };
  }
  const status = await fetch(`${base}/api/v1/storage/status`, {
    headers: { "X-JOBN-Session": token },
  });
  if (status.status === 401) {
    await chrome.storage.session.remove(SESSION_KEY);
    return {
      reachable: true,
      locked: null,
      session: false,
      base,
      message:
        "El token de sesión fue rechazado. Si el puerto de Desktop cambió, copia de nuevo la URL y el token desde Ajustes.",
    };
  }
  const payload = (await status.json()) as { locked?: boolean; unlocked?: boolean };
  const locked = payload.locked === true || payload.unlocked === false;
  return {
    reachable: true,
    locked,
    session: true,
    base,
    message: locked
      ? "El almacenamiento cifrado está bloqueado. Desbloquea JOBN y pulsa Reintentar."
      : "Conectado a la API local de JOBN.",
  };
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  const request = message as BackgroundMessage;
  const run = async () => {
    if (request.type === "JOBN_STATUS") {
      return connectionStatus();
    }
    if (request.type === "JOBN_API") {
      const api = request as ApiRequest;
      return apiCall(api.path, api.method ?? "GET", api.body);
    }
    if (request.type === "JOBN_MARK_SUBMITTED") {
      const call = markSubmittedRequest(request as MarkSubmittedMessage);
      return apiCall(call.path, call.method, call.body);
    }
    if (request.type === "JOBN_INJECT") {
      const inject = request as InjectRequest;
      return injectContentScript(inject.tabId);
    }
    return { ok: false, error: "Solicitud desconocida." };
  };
  run()
    .then((result) => sendResponse(result))
    .catch((error: unknown) =>
      sendResponse({
        ok: false,
        error: error instanceof Error ? error.message : "No se pudo completar la solicitud.",
      }),
    );
  return true;
});
