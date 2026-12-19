const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8001";

const ACCESS = "hms.access";
const REFRESH = "hms.refresh";
const FACILITY = "hms.facility";
let refreshInFlight: Promise<boolean> | null = null;
let authSessionEnded = false;

export function getFacility(): string {
  return sessionStorage.getItem(FACILITY) ?? "A01";
}

export function setFacility(code: string): void {
  sessionStorage.setItem(FACILITY, code);
}

export function isLoggedIn(): boolean {
  return Boolean(sessionStorage.getItem(ACCESS));
}

async function parseError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    const describe = (value: unknown): string => {
      if (typeof value === "string") return value;
      if (Array.isArray(value)) return value.map(describe).filter(Boolean).join(" ");
      if (value && typeof value === "object") {
        return Object.entries(value as Record<string, unknown>)
          .map(([field, issue]) => {
            const message = describe(issue);
            if (!message) return "";
            return field === "detail" || field === "non_field_errors" ? message : `${field.replaceAll("_", " ")}: ${message}`;
          })
          .filter(Boolean)
          .join(" ");
      }
      return "";
    };
    const message = describe(body);
    if (message) return message;
  } catch {
    // Use the HTTP status when the response has no JSON error body.
  }
  return `HTTP ${response.status}`;
}

export async function logout(): Promise<void> {
  authSessionEnded = true;
  if (refreshInFlight) await refreshInFlight.catch(() => false);
  const refresh = sessionStorage.getItem(REFRESH);
  sessionStorage.removeItem(ACCESS);
  sessionStorage.removeItem(REFRESH);
  if (!refresh) return;
  const response = await fetch(`${API_URL}/api/v1/auth/logout/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh }),
  });
  if (!response.ok && response.status !== 401) throw new Error(await parseError(response));
}

function refreshAccess(): Promise<boolean> {
  if (authSessionEnded) return Promise.resolve(false);
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = performRefresh();
  return refreshInFlight.finally(() => {
    refreshInFlight = null;
  });
}

async function performRefresh(): Promise<boolean> {
  const refresh = sessionStorage.getItem(REFRESH);
  if (!refresh) return false;
  try {
    const response = await fetch(`${API_URL}/api/v1/auth/refresh/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh }),
    });
    if (!response.ok) {
      sessionStorage.removeItem(ACCESS);
      sessionStorage.removeItem(REFRESH);
      return false;
    }
    const data = (await response.json()) as { access: string; refresh?: string };
    if (authSessionEnded) return false;
    sessionStorage.setItem(ACCESS, data.access);
    if (data.refresh) sessionStorage.setItem(REFRESH, data.refresh);
    return true;
  } catch {
    sessionStorage.removeItem(ACCESS);
    sessionStorage.removeItem(REFRESH);
    return false;
  }
}

export async function api<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers);
  const token = sessionStorage.getItem(ACCESS);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  headers.set("X-Facility-Code", getFacility());
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (response.status === 401 && retry) {
    if (await refreshAccess()) return api<T>(path, init, false);
    if (typeof window !== "undefined") window.dispatchEvent(new Event("hms:session-expired"));
  }
  if (!response.ok) throw new Error(await parseError(response));
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export async function login(username: string, password: string, facility: string): Promise<void> {
  setFacility(facility.trim().toUpperCase());
  const response = await fetch(`${API_URL}/api/v1/auth/login/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) throw new Error(await parseError(response));
  const data = (await response.json()) as { access: string; refresh: string };
  authSessionEnded = false;
  sessionStorage.setItem(ACCESS, data.access);
  sessionStorage.setItem(REFRESH, data.refresh);
}
