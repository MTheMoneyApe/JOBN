"use client";

export const API = "http://127.0.0.1:8000";

const SESSION_RETRY_DELAYS_MS = [0, 500, 1000, 2000, 3000, 4000, 5000];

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

export async function localFetch(
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  try {
    return await fetch(`${API}${path}`, { cache: "no-store", ...init });
  } catch {
    throw new LocalBackendUnavailableError();
  }
}

export async function bootstrapLocalSession(): Promise<string> {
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
