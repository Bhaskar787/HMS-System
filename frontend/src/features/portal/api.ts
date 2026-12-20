const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8001";
const ACCESS = "hms.portal.access";
const REFRESH = "hms.portal.refresh";

export type PatientAccount = { uhid: string; name: string; sex: string; dob: string; phone: string | null; email: string | null; is_verified: boolean };
export type PortalTokens = { access: string; refresh: string; account: PatientAccount };
export type PortalDoctor = { id: number; name: string; specialty: string; department: string };
export type PortalSlot = { id: number; practitioner_id: number; department_id: number; practitioner_name: string; department_name: string; start_at: string; end_at: string };
export type PortalAppointment = { id: number; status: string; appointment_date: string; start_at: string; end_at: string; doctor: string; department: string; channel: string; hold_expires_at: string | null; fee_npr: string; cancel_reason: string; created_at: string; payment?: { mode: string; amount_npr: string } };

export function savePortalTokens(tokens: PortalTokens) {
  sessionStorage.setItem(ACCESS, tokens.access);
  sessionStorage.setItem(REFRESH, tokens.refresh);
}
export function clearPortalTokens() { sessionStorage.removeItem(ACCESS); sessionStorage.removeItem(REFRESH); }
export function hasPortalSession() { return Boolean(sessionStorage.getItem(ACCESS)); }

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json() as { detail?: string; [key: string]: unknown };
    if (body.detail) return body.detail;
    return Object.entries(body).map(([key, value]) => `${key.replaceAll("_", " ")}: ${Array.isArray(value) ? value.join(" ") : String(value)}`).join(" ");
  } catch { return `Request failed (${response.status})`; }
}

async function refreshPortalAccess(): Promise<boolean> {
  const refresh = sessionStorage.getItem(REFRESH);
  if (!refresh) return false;
  try {
    const response = await fetch(`${API_URL}/api/v1/auth/refresh/`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh }) });
    if (!response.ok) { clearPortalTokens(); return false; }
    const tokens = await response.json() as { access: string; refresh?: string };
    sessionStorage.setItem(ACCESS, tokens.access);
    if (tokens.refresh) sessionStorage.setItem(REFRESH, tokens.refresh);
    return true;
  } catch { return false; }
}

export async function portalApi<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers);
  const token = sessionStorage.getItem(ACCESS);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(`${API_URL}/api/v1/portal/${path}`, { ...init, headers });
  if (response.status === 401 && retry && await refreshPortalAccess()) return portalApi<T>(path, init, false);
  if (!response.ok) throw new Error(await errorMessage(response));
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const portalLogin = (login: string, password: string) => portalApi<PortalTokens>("login/", { method: "POST", body: JSON.stringify({ login, password }) });
export const portalRegister = (data: { name: string; sex: string; dob: string; phone?: string; email?: string; password: string; consent: true }) => portalApi<PortalTokens>("register/", { method: "POST", body: JSON.stringify(data) });
export const portalLink = (data: { uhid: string; login: string; password: string; consent: true }) => portalApi<PortalTokens>("link/", { method: "POST", body: JSON.stringify(data) });
export const portalMe = () => portalApi<PatientAccount>("me/");
export const portalDoctors = () => portalApi<PortalDoctor[]>("doctors/");
export const portalSlots = (doctorId: number, dateFrom: string, days = 14) => portalApi<PortalSlot[]>(`slots/free/?practitioner_id=${doctorId}&date_from=${encodeURIComponent(dateFrom)}&days=${days}`);
export const portalAppointments = () => portalApi<PortalAppointment[]>("appointments/");
export const portalBook = (slot_id: number) => portalApi<PortalAppointment>("appointments/", { method: "POST", body: JSON.stringify({ slot_id }) });
export const portalPay = (id: number) => portalApi<PortalAppointment>(`appointments/${id}/pay/`, { method: "POST" });
export const portalCancel = (id: number) => portalApi<PortalAppointment>(`appointments/${id}/cancel/`, { method: "POST", body: JSON.stringify({ reason: "Cancelled by the patient online" }) });
