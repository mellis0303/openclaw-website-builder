export type JsonValue = Record<string, unknown>;

const DEFAULT_API_BASE = "http://localhost:8000";
const envApiBase = String(import.meta.env.VITE_API_BASE_URL || "").trim();
const envAdminToken = String(import.meta.env.VITE_ADMIN_TOKEN || "").trim();

export function sanitizeApiBase(value: string): string {
  const raw = String(value || "").trim();
  if (!raw) return "";
  const candidate = /^https?:\/\//i.test(raw) ? raw : `https://${raw}`;
  try {
    const parsed = new URL(candidate);
    return parsed.origin.replace(/\/$/, "");
  } catch {
    return "";
  }
}

export function getApiBase(): string {
  const local = sanitizeApiBase(localStorage.getItem("openclaw_api_base") || "");
  if (local) return local;
  const fromEnv = sanitizeApiBase(envApiBase);
  if (fromEnv) return fromEnv;
  return DEFAULT_API_BASE;
}

export function getAdminToken(): string {
  return (localStorage.getItem("openclaw_admin_token") || envAdminToken || "").trim();
}

export function setApiConfig(base: string, token: string): void {
  localStorage.setItem("openclaw_api_base", base.trim());
  localStorage.setItem("openclaw_admin_token", token.trim());
}

export async function adminFetch<T = JsonValue>(path: string): Promise<T> {
  const base = getApiBase();
  const token = getAdminToken();
  if (!token) {
    throw new Error("Admin token is not configured in Settings.");
  }
  if (!base) {
    throw new Error(
      "API Base URL is invalid. Open Settings and enter a full URL like https://api.openclaw.fueki-tech.com",
    );
  }

  const requestUrl = new URL(path, `${base}/`).toString();

  let response: Response;
  try {
    response = await fetch(requestUrl, {
      headers: { Authorization: `Bearer ${token}` },
    });
  } catch {
    throw new Error(
      `Could not reach API at ${base}. Check API Base URL in Settings and verify CORS includes this dashboard origin.`,
    );
  }

  if (!response.ok) {
    throw new Error(`API ${response.status}: ${await response.text()}`);
  }

  return (await response.json()) as T;
}
