import { createSessionClient, SessionChangedError } from "./session";
import { isStaffApiPath } from "./staffApiPaths";

const FACILITY = "hms.facility";
let department: string | null = null;
export function getFacility(): string { return sessionStorage.getItem(FACILITY) ?? "A01"; }
export function setFacility(code: string): void {
  if (getFacility() !== code) { department = null; staffSession.resetRequests(); }
  sessionStorage.setItem(FACILITY, code);
}

export function setStaffDepartment(code: string | null): void {
  if (department !== code) { department = code; staffSession.resetRequests(); }
}
export function getStaffDepartment(): string | null { return department; }

export const staffSession = createSessionClient({
  accessKey: "hms.access", refreshKey: "hms.refresh", expiredEvent: "hms:session-expired",
  contextHeaders: () => ({ "X-Facility-Code": getFacility(), ...(department ? { "X-Department-Code": department } : {}) }),
  allowsPath: isStaffApiPath,
});
export const isLoggedIn = staffSession.hasSession;
export const logout = staffSession.logout;
export function api<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  return staffSession.request<T>(path, init, { retry });
}
export function facilityApi<T>(path: string, init: RequestInit = {}): Promise<T> {
  return staffSession.request<T>(path, init, { facilityWide: true });
}
export function publicApi<T>(path: string, init: RequestInit = {}): Promise<T> {
  return staffSession.request<T>(path, init, { public: true });
}
export async function login(username: string, password: string, facility: string): Promise<string | null> {
  await staffSession.waitForLogout();
  const version = staffSession.version();
  const tokens = await publicApi<{ access?: string; refresh?: string; setup_authorization?: string }>("/api/v1/auth/login/", {
    method: "POST", body: JSON.stringify({ username, password }),
  });
  if (version !== staffSession.version()) throw new SessionChangedError();
  if (tokens.setup_authorization) return tokens.setup_authorization;
  if (!tokens.access || !tokens.refresh) throw new Error("Invalid sign-in response.");
  setFacility(facility.trim().toUpperCase());
  staffSession.save({ access: tokens.access, refresh: tokens.refresh });
  return null;
}
