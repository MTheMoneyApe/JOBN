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

type BackgroundMessage = ApiRequest | StatusRequest | InjectRequest | { type: string };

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

async function apiCall(path: string, method: string, body: unknown): Promise<unknown> {
  if (!path.startsWith("/")) {
    throw new Error("API path must be relative.");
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
        message: "JOBN local API is stopped or unreachable on loopback.",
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
      message: error instanceof Error ? error.message : "Invalid loopback URL",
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
        message: "JOBN local API did not return a healthy loopback response.",
      };
    }
  } catch {
    return {
      reachable: false,
      locked: null,
      session: false,
      base,
      message: "JOBN local API is stopped. Start JOBN on this computer, then retry.",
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
        "Loopback API is running, but no session token is available. Paste the desktop session token if JOBN Desktop is in use.",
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
      message: "Session token was rejected. Reconnect or paste a current token.",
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
      ? "Encrypted storage is locked. Unlock JOBN, then retry."
      : "Connected to the local JOBN API.",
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
    if (request.type === "JOBN_INJECT") {
      const inject = request as InjectRequest;
      await chrome.scripting.executeScript({
        target: { tabId: inject.tabId },
        files: ["content.js"],
      });
      return { ok: true };
    }
    return { ok: false, error: "Unknown background request" };
  };
  run()
    .then((result) => sendResponse(result))
    .catch((error: unknown) =>
      sendResponse({
        ok: false,
        error: error instanceof Error ? error.message : "Background request failed",
      }),
    );
  return true;
});
