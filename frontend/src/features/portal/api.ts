import type { Page } from "../../shared/api/pagination";
import { ApiError, createSessionClient, SessionChangedError } from "../../shared/api/session";
export const portalSession = createSessionClient({
  accessKey: "hms.portal.access", refreshKey: "hms.portal.refresh", expiredEvent: "hms:portal-session-expired",
  allowsPath: path => path.startsWith("/api/v1/portal/") && !path.includes(".."),
});
export type PortalCapabilities = {
  portal_available: boolean; registration_available: boolean; appointments_available: boolean;
  online_confirmation_available: boolean; booking_available: boolean; lab_reports_available: boolean;
};
export type PatientAccount = { uhid: string; name: string; sex: string; dob: string; phone: string | null; email: string | null; is_verified: boolean };
export type PortalTokens = { access: string; refresh: string; account: PatientAccount };
export type PortalDoctor = { id: number; name: string; specialty: string; department: string; fee_npr: string };
export type PortalSlot = { id: number; practitioner_id: number; department_id: number; practitioner_name: string; department_name: string; start_at: string; end_at: string };
export type PortalAppointment = { id: number; status: string; appointment_date: string; start_at: string; end_at: string; doctor: string; department: string; channel: string; hold_expires_at: string | null; fee_npr: string; demo_confirmation_enabled: boolean; cancel_reason: string; created_at: string; payment?: { mode: string; amount_npr: string } };


export function savePortalTokens(tokens: PortalTokens) { portalSession.save(tokens); }
export const revokePortalSession = portalSession.logout;
export const hasPortalSession = portalSession.hasSession;
export function portalApi<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const isPublic = ["capabilities/", "login/", "register/", "link/", "otp/verify/"].includes(path);
  if (!/^[a-z0-9/-]+(?:\?[^#]*)?$/.test(path) || path.includes("..")) return Promise.reject(new Error("Invalid portal path."));
  return portalSession.request<T>(`/api/v1/portal/${path}`, init, { public: isPublic, retry }).catch((error: unknown) => {
    if (!isPublic && error instanceof ApiError && [403, 503].includes(error.status) && typeof window !== "undefined") {
      window.dispatchEvent(new Event("hms:portal-capabilities-changed"));
    }
    throw error;
  });
}

export type OtpPurpose = "login" | "register" | "link";
export type OtpChallenge = { challenge_id: string; expires_in: number; resend_after: number };
export const requestPortalOtp = (purpose: OtpPurpose, data: Record<string, unknown>) =>
  portalApi<OtpChallenge>(`${purpose}/`, { method: "POST", body: JSON.stringify(data) });
export async function verifyPortalOtp(purpose: OtpPurpose, challenge_id: string, code: string) {
  await portalSession.waitForLogout();
  const version = portalSession.version();
  const tokens = await portalApi<PortalTokens>("otp/verify/", { method: "POST", body: JSON.stringify({ purpose, challenge_id, code }) });
  if (version !== portalSession.version()) throw new SessionChangedError();
  return tokens;
}
export const portalCapabilities = () => portalApi<PortalCapabilities>("capabilities/");
export const portalMe = () => portalApi<PatientAccount>("me/");
export const portalDoctors = () => portalApi<PortalDoctor[]>("doctors/");
export const portalSlots = (doctorId: number, dateFrom: string, days = 14) => portalApi<PortalSlot[]>(`slots/free/?practitioner_id=${doctorId}&date_from=${encodeURIComponent(dateFrom)}&days=${days}`);
export const portalAppointments = (page = 1) => portalApi<Page<PortalAppointment>>(`appointments/?page=${page}`);
export const portalBook = (slot_id: number, key: string) => portalApi<PortalAppointment>("appointments/", { method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify({ slot_id }) });
export const portalPay = (id: number) => portalApi<PortalAppointment>(`appointments/${id}/pay/`, { method: "POST" });
export const portalCancel = (id: number) => portalApi<PortalAppointment>(`appointments/${id}/cancel/`, { method: "POST", body: JSON.stringify({ reason: "Cancelled by the patient online" }) });

export type PortalReport = {
  id: string; version: number; report_number: string; accession: string; issued_at: string;
  facility: string; department: string; categories: string[]; synthetic: boolean;
};
export type PortalReportPage = Page<PortalReport> & { categories: string[] };
export type PortalReportReference = {
  lower: string | null; upper: string | null; lower_inclusive: boolean; upper_inclusive: boolean; codes: string[];
};
export type PortalReportDetail = PortalReport & {
  tests: {
    name: string; category: string; panel: string | null;
    specimens: { type: string; collected: string | null; received: string | null }[];
    observations: { parameter: string; type: string; value: string; unit: string; flag: string; reference: PortalReportReference | null }[];
  }[];
};
export type PortalReportFilters = { q: string; category: string; issued_from: string; issued_through: string };

const reportRoot = "/api/v1/portal/lab-reports/";
function reportPath(id: string) {
  if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id)) throw new ApiError("This report is unavailable.", 404);
  return reportRoot + id + "/";
}

export function portalReports(filters: PortalReportFilters, page: number, signal: AbortSignal) {
  const query = new URLSearchParams({ page: String(page) });
  for (const [key, value] of Object.entries(filters)) if (value.trim()) query.set(key, value.trim());
  return portalSession.request<PortalReportPage>(reportRoot + "?" + query, { signal });
}
export async function portalReport(id: string, signal: AbortSignal) {
  return portalSession.request<PortalReportDetail>(reportPath(id), { signal });
}
export async function portalReportPdf(id: string, signal: AbortSignal) {
  return portalSession.request<Blob>(reportPath(id) + "pdf/", { signal }, { responseType: "pdf" });
}
