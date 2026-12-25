const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost"]);

export const DEFAULT_API_BASE = "http://127.0.0.1:8000";

export function isLoopbackApiBase(value: string): boolean {
  try {
    const parsed = new URL(value);
    if (parsed.protocol !== "http:") {
      return false;
    }
    if (!LOOPBACK_HOSTS.has(parsed.hostname)) {
      return false;
    }
    if (parsed.username || parsed.password) {
      return false;
    }
    if (parsed.pathname && parsed.pathname !== "/") {
      return false;
    }
    return true;
  } catch {
    return false;
  }
}

export function normalizeLoopbackApiBase(value: string | null | undefined): string {
  const candidate = (value ?? DEFAULT_API_BASE).trim().replace(/\/+$/, "");
  if (!isLoopbackApiBase(candidate)) {
    throw new Error("JOBN API URL must be http://127.0.0.1 or http://localhost with an optional port.");
  }
  return candidate;
}

export function loopbackPortFromBase(base: string): string {
  const parsed = new URL(normalizeLoopbackApiBase(base));
  return parsed.port || "80";
}
