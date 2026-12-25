import { localFetch } from "./local-api";
import type { StorageSecurityStatus } from "../_components/storage-unlock-panel";

function messageFrom(value: unknown): string {
  if (typeof value === "object" && value) {
    const payload = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
  }
  return "La operación no pudo completarse.";
}

async function parseError(response: Response): Promise<never> {
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    /* HTTP status remains explicit. */
  }
  const raw = messageFrom(payload);
  const localized =
    response.status === 401 && /passphrase/i.test(raw)
      ? "Frase de acceso incorrecta o ausente."
      : raw;
  throw new Error(`${localized} (HTTP ${response.status})`);
}

export async function fetchStorageStatus(session: string): Promise<StorageSecurityStatus> {
  const response = await localFetch("/api/v1/storage/status", {
    headers: { "X-JOBN-Session": session },
  });
  if (!response.ok) await parseError(response);
  return response.json() as Promise<StorageSecurityStatus>;
}

export async function unlockStorage(session: string, passphrase?: string): Promise<void> {
  const headers = new Headers({ "X-JOBN-Session": session });
  const init: RequestInit = { method: "POST", headers };
  if (passphrase) {
    headers.set("Content-Type", "application/json");
    init.body = JSON.stringify({ passphrase });
  }
  const response = await localFetch("/api/v1/storage/unlock", init);
  if (!response.ok) await parseError(response);
}
