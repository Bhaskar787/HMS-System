/** Shared HTTP and session lifecycle. Each instance owns a separate token namespace. */
const configuredUrl = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8001";
const base = new URL(configuredUrl);
if (!["http:", "https:"].includes(base.protocol) || base.username || base.password ||
    base.pathname !== "/" || base.search || base.hash) {
  throw new Error("VITE_API_URL must be an HTTP(S) origin.");
}

export class ApiError extends Error {
  status: number;
  retryAfter: number | null;
  constructor(message: string, status: number, retryAfter: number | null = null) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
    this.name = "ApiError";
  }
}

export class SessionChangedError extends Error {
  constructor() { super("Your session or workspace has changed. Please try again."); this.name = "SessionChangedError"; }
}

function describe(value: unknown, depth = 0): string {
  if (depth > 3) return "";
  if (typeof value === "string") return value.slice(0, 300);
  if (Array.isArray(value)) return value.map(item => describe(item, depth + 1)).filter(Boolean).join(" ");
  if (value && typeof value === "object") {
    return Object.entries(value).filter(([key]) => !["token", "password", "code", "traceback", "exception"].includes(key.toLowerCase()))
      .map(([key, item]) => {
        const message = describe(item, depth + 1);
        return message ? (["detail", "non_field_errors"].includes(key) ? message : `${key.replaceAll("_", " ")}: ${message}`) : "";
      }).filter(Boolean).join(" ").slice(0, 600);
  }
  return "";
}

async function responseError(response: Response): Promise<ApiError> {
  const rawRetry = response.headers.get("Retry-After");
  let retryAfter = rawRetry && /^\d+$/.test(rawRetry) ? Number(rawRetry) : null;
  if (response.status === 429 && retryAfter === null) {
    try {
      const body = await response.json() as { retry_after?: unknown };
      if (typeof body.retry_after === "number" && body.retry_after > 0) retryAfter = Math.ceil(body.retry_after);
    } catch { /* The response may not be JSON. */ }
  }
  if (response.status >= 500) return new ApiError("The service is temporarily unavailable. Please try again later.", response.status);
  if (response.status === 429) return new ApiError(
    retryAfter ? `Too many requests. Try again in ${retryAfter} seconds.` : "Too many requests. Please try again later.", 429, retryAfter);
  let message = "";
  try { message = describe(await response.json()); } catch { /* Non-JSON responses are not displayed. */ }
  return new ApiError(message || `Request failed (${response.status}).`, response.status);
}

function endpoint(path: string): string {
  if (!path.startsWith("/api/v1/") || path.includes("\\") || path.includes("#")) throw new Error("Invalid API path.");
  const url = new URL(path, base.origin);
  const pathname = path.split("?")[0];
  if (url.origin !== base.origin || !url.pathname.startsWith("/api/v1/") ||
      url.pathname !== pathname || /%(?:2e|2f|5c)/i.test(pathname)) throw new Error("Invalid API path.");
  return url.href;
}

type Tokens = { access: string; refresh: string };
type Options = { accessKey: string; refreshKey: string; expiredEvent: string; contextHeaders?: () => HeadersInit; allowsPath?: (path: string) => boolean };
type RequestOptions = { public?: boolean; retry?: boolean; facilityWide?: boolean; responseType?: "pdf" };

async function send(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(endpoint(path), { ...init, redirect: "error", credentials: "omit", cache: "no-store" });
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") throw error;
    throw new Error("Cannot reach the hospital service. Check your connection and try again.", { cause: error });
  }
}

export function createSessionClient(options: Options) {
  let generation = 0;
  let contextVersion = 0;
  let controller = new AbortController();
  let flight: { generation: number; promise: Promise<Tokens> } | null = null;
  let revocation: Promise<void> | null = null;
  const access = () => sessionStorage.getItem(options.accessKey);
  const refresh = () => sessionStorage.getItem(options.refreshKey);
  function resetRequests() {
    contextVersion++;
    controller.abort();
    controller = new AbortController();
  }
  function clear(notify = false) {
    generation++;
    resetRequests();
    sessionStorage.removeItem(options.accessKey);
    sessionStorage.removeItem(options.refreshKey);
    if (notify && typeof window !== "undefined") window.dispatchEvent(new Event(options.expiredEvent));
  }
  function save(tokens: Tokens) {
    if (!tokens.access || !tokens.refresh) throw new Error("Invalid session response.");
    clear();
    sessionStorage.setItem(options.accessKey, tokens.access);
    sessionStorage.setItem(options.refreshKey, tokens.refresh);
  }
  function refreshSession(version: number): Promise<Tokens> {
    if (flight?.generation === version) return flight.promise;
    const credential = refresh();
    if (!credential || version !== generation) return Promise.reject(new SessionChangedError());
    const promise = (async () => {
      const response = await send("/api/v1/auth/refresh/", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh: credential }),
      });
      if (!response.ok) throw await responseError(response);
      const result = await response.json() as Partial<Tokens>;
      if (!result.access) throw new Error("Invalid session response.");
      const tokens = { access: result.access, refresh: result.refresh ?? credential };
      if (generation === version) {
        sessionStorage.setItem(options.accessKey, tokens.access);
        sessionStorage.setItem(options.refreshKey, tokens.refresh);
      }
      return tokens;
    })();
    const current = { generation: version, promise };
    flight = current;
    void promise.finally(() => { if (flight === current) flight = null; }).catch(() => undefined);
    return promise;
  }
  async function request<T>(path: string, init: RequestInit = {}, config: RequestOptions = {}): Promise<T> {
    if (options.allowsPath && !options.allowsPath(path)) throw new Error("This endpoint is outside the session scope.");
    const version = generation;
    const context = contextVersion;
    const isPublic = config.public === true;
    const originalAccess = isPublic ? null : access();
    if (!isPublic && !originalAccess) throw new SessionChangedError();
    const ensureCurrent = () => {
      if (!isPublic && (generation !== version || contextVersion !== context)) throw new SessionChangedError();
    };
    async function attempt(token: string | null): Promise<Response> {
      ensureCurrent();
      const headers = new Headers(init.headers);
      headers.delete("Authorization");
      headers.delete("X-Facility-Code");
      headers.delete("X-Department-Code");
      if (!isPublic) {
        new Headers(options.contextHeaders?.()).forEach((value, key) => headers.set(key, value));
        if (config.facilityWide) headers.delete("X-Department-Code");
        headers.set("Authorization", `Bearer ${token}`);
      }
      if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
      const signal = isPublic ? init.signal : init.signal
        ? AbortSignal.any([init.signal, controller.signal]) : controller.signal;
      const response = await send(path, { ...init, headers, signal });
      ensureCurrent();
      return response;
    }
    let response = await attempt(originalAccess);
    if (!isPublic && response.status === 401 && config.retry !== false) {
      try {
        if (access() === originalAccess) await refreshSession(version);
        ensureCurrent();
      } catch (error) {
        if (generation === version && contextVersion === context) clear(true);
        throw error;
      }
      response = await attempt(access());
    }
    if (!isPublic && response.status === 401) {
      const error = await responseError(response);
      ensureCurrent();
      clear(true);
      throw error;
    }
    if (!response.ok) throw await responseError(response);
    if (config.responseType === "pdf") {
      if (response.headers.get("Content-Type")?.split(";")[0].trim() !== "application/pdf") {
        throw new ApiError("This report file is unavailable.", 502);
      }
      const document = await response.blob();
      ensureCurrent();
      return document as T;
    }
    const result = response.status === 204 ? undefined : await response.json();
    ensureCurrent();
    return result as T;
  }
  function logout(): Promise<void> {
    const credential = refresh();
    const pending = flight?.generation === generation ? flight.promise : null;
    clear(true);
    if (!credential && !pending) return revocation ?? Promise.resolve();
    const task = (async () => {
      // A refresh can rotate after local sign-out. Revoke the returned credential.
      const rotated = pending ? await pending.catch(() => null) : null;
      const latest = rotated?.refresh ?? credential;
      if (!latest) return;
      const response = await send("/api/v1/auth/logout/", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh: latest }),
      });
      if (!response.ok) throw await responseError(response);
    })();
    revocation = task;
    void task.finally(() => { if (revocation === task) revocation = null; }).catch(() => undefined);
    return task;
  }
  return {
    request, save, clear, logout, resetRequests,
    hasSession: () => Boolean(access() && refresh()),
    version: () => generation,
    waitForLogout: () => revocation?.catch(() => undefined) ?? Promise.resolve(),
  };
}
