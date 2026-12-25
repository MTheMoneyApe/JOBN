"use client";

export const API = "http://127.0.0.1:8000";

const SESSION_RETRY_DELAYS_MS = [0, 500, 1000, 2000, 3000, 4000, 5000];

interface BackendConnection {
  apiBaseUrl: string;
  sessionToken: string;
}

interface TauriInternals {
  invoke: (cmd: string, args?: Record<string, unknown>) => Promise<unknown>;
}

declare global {
  interface Window {
    __TAURI_INTERNALS__?: TauriInternals;
  }
}

let cachedDesktopConnection: BackendConnection | null = null;
let pendingDesktopConnection: Promise<BackendConnection> | null = null;

export class LocalBackendUnavailableError extends Error {
  constructor() {
    super(
      "No podemos conectar con el motor local de JOBN. Espera unos segundos y vuelve a intentarlo.",
    );
    this.name = "LocalBackendUnavailableError";
  }
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

export function isDesktopRuntime(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

function isTauriRuntime(): boolean {
  return isDesktopRuntime();
}

export async function invokeDesktopCommand<T>(
  command: string,
  args?: Record<string, unknown>,
): Promise<T> {
  const tauri = typeof window !== "undefined" ? window.__TAURI_INTERNALS__ : undefined;
  if (!tauri || typeof tauri.invoke !== "function") {
    throw new LocalBackendUnavailableError();
  }
  return (await tauri.invoke(command, args)) as T;
}

function isLoopbackHttpUrl(value: string): boolean {
  try {
    const parsed = new URL(value);
    return (
      parsed.protocol === "http:" &&
      (parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost")
    );
  } catch {
    return false;
  }
}

async function invokeTauriBackendConnection(): Promise<BackendConnection> {
  const tauri = typeof window !== "undefined" ? window.__TAURI_INTERNALS__ : undefined;
  if (!tauri || typeof tauri.invoke !== "function") {
    throw new LocalBackendUnavailableError();
  }

  let raw: unknown;
  try {
    raw = await tauri.invoke("get_backend_connection");
  } catch {
    throw new LocalBackendUnavailableError();
  }

  if (typeof raw !== "object" || raw === null) {
    throw new Error("JOBN inició, pero no recibió una configuración local válida.");
  }

  const candidate = raw as { apiBaseUrl?: unknown; sessionToken?: unknown };
  if (
    typeof candidate.apiBaseUrl !== "string" ||
    !isLoopbackHttpUrl(candidate.apiBaseUrl) ||
    typeof candidate.sessionToken !== "string" ||
    candidate.sessionToken.length === 0
  ) {
    throw new Error("JOBN inició, pero no pudo crear una sesión local válida.");
  }

  return {
    apiBaseUrl: candidate.apiBaseUrl.replace(/\/+$/, ""),
    sessionToken: candidate.sessionToken,
  };
}

async function resolveDesktopConnection(): Promise<BackendConnection> {
  if (cachedDesktopConnection !== null) {
    return cachedDesktopConnection;
  }
  if (pendingDesktopConnection !== null) {
    return pendingDesktopConnection;
  }

  pendingDesktopConnection = (async () => {
    for (const waitMs of SESSION_RETRY_DELAYS_MS) {
      if (waitMs > 0) await delay(waitMs);
      try {
        const connection = await invokeTauriBackendConnection();
        cachedDesktopConnection = connection;
        return connection;
      } catch (reason) {
        if (!(reason instanceof LocalBackendUnavailableError)) {
          throw reason;
        }
      }
    }
    throw new LocalBackendUnavailableError();
  })();

  try {
    return await pendingDesktopConnection;
  } finally {
    pendingDesktopConnection = null;
  }
}

async function resolveApiBaseUrl(): Promise<string> {
  if (isTauriRuntime()) {
    const connection = await resolveDesktopConnection();
    return connection.apiBaseUrl;
  }
  return API;
}

export async function getLocalApiBaseUrl(): Promise<string> {
  return resolveApiBaseUrl();
}

export async function localFetch(
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const baseUrl = await resolveApiBaseUrl();
  try {
    return await fetch(`${baseUrl}${path}`, { cache: "no-store", ...init });
  } catch {
    throw new LocalBackendUnavailableError();
  }
}

export async function bootstrapLocalSession(): Promise<string> {
  if (isTauriRuntime()) {
    const connection = await resolveDesktopConnection();
    return connection.sessionToken;
  }

  let lastHttpStatus: number | null = null;

  for (const waitMs of SESSION_RETRY_DELAYS_MS) {
    if (waitMs > 0) await delay(waitMs);

    try {
      const response = await localFetch("/api/session");
      if (response.ok) {
        const payload = (await response.json()) as { token?: unknown };
        if (typeof payload.token === "string" && payload.token.length > 0) {
          return payload.token;
        }
        throw new Error("JOBN inició, pero no pudo crear una sesión local válida.");
      }

      lastHttpStatus = response.status;
      if (response.status < 500) {
        throw new Error(`No se pudo iniciar la sesión local de JOBN (HTTP ${response.status}).`);
      }
    } catch (reason) {
      if (!(reason instanceof LocalBackendUnavailableError)) throw reason;
    }
  }

  if (lastHttpStatus !== null) {
    throw new Error(`El motor local de JOBN todavía no está listo (HTTP ${lastHttpStatus}).`);
  }
  throw new LocalBackendUnavailableError();
}
