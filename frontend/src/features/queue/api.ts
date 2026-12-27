import { api } from "../../shared/api/client";

/* Walk-in queue API (backend: apps/queue, all under /api/v1/queue/). */

const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8001";

export type TicketStatus = "issued" | "waiting" | "called" | "in_consultation" | "completed" | "cancelled" | "no_show";
export type PriorityReason = "" | "elderly" | "disabled" | "pregnant";

export const PRIORITY_OPTIONS: { value: PriorityReason; label: string }[] = [
  { value: "", label: "No priority" },
  { value: "elderly", label: "Elderly" },
  { value: "disabled", label: "Disabled" },
  { value: "pregnant", label: "Pregnant" },
];

export const STATUS_LABELS: Record<TicketStatus, string> = {
  issued: "Issued (not arrived)",
  waiting: "Waiting",
  called: "Called",
  in_consultation: "With doctor",
  completed: "Completed",
  cancelled: "Cancelled",
  no_show: "No-show",
};

export function statusTone(status: TicketStatus): "neutral" | "success" | "warning" | "info" {
  if (status === "completed") return "success";
  if (status === "cancelled" || status === "no_show") return "warning";
  if (status === "issued") return "neutral";
  return "info";
}

/* --- desk --- */

export type NextSession = {
  practitioner_id: number;
  doctor_name: string;
  department_name: string;
  session_date: string;
  session_start: string;
  session_end: string;
  last_ticket_before: string;
  room: string;
  minutes_per_patient: number;
  capacity: number;
  issued: number;
  tickets_left: number;
  next_token: string;
  approx_time: string;
};

export type WalkInTicket = {
  id: number;
  token: string;
  token_number: number;
  status: TicketStatus;
  session_date: string;
  session_start_at: string;
  session_end_at: string;
  approx_time: string;
  room: string;
  practitioner_id: number;
  doctor_name: string;
  department_name: string;
  patient_id: string;
  uhid: string;
  patient_name: string;
  priority_reason: PriorityReason;
  fee_npr: string;
  payment_reference: string;
  public_code: string;
  arrived_at: string | null;
  issued_by: string | null;
  created_at: string;
};

export type TicketPrint = {
  hospital: string;
  token: string;
  doctor_name: string;
  department_name: string;
  room: string;
  session_date: string;
  session_time: string;
  approx_time: string;
  uhid: string;
  patient_name: string;
  priority: string;
  fee_npr: string;
  payment: string;
  status: TicketStatus;
  public_code: string;
  issued_at: string;
  note: string;
};

export type TicketFilters = { date?: string; practitioner_id?: string; status?: string; patient_q?: string };

export const fetchTicketHistoryOptions = () => api<{
  departments: { id: number; code: string; name: string }[];
  practitioners: { id: number; name: string }[];
}>("/api/v1/queue/walk-in/tickets/filter-options/");

export const fetchWalkInDiscovery = () => api<{
  configured_department_count: number;
  departments: import("../scheduling/api").SchedulingDepartment[];
  practitioners: import("../scheduling/api").PractitionerChoice[];
}>("/api/v1/queue/walk-in/discovery/");

export const fetchNextSession = (practitionerId: number, departmentId?: number | null) =>
  api<NextSession>(`/api/v1/queue/walk-in/next-session/?practitioner_id=${practitionerId}${departmentId ? `&department_id=${departmentId}` : ""}`);

export const issueTicket = (data: { patient_id: string; practitioner_id: number; department_id?: number; priority_reason?: PriorityReason; payment_reference?: string }) =>
  api<WalkInTicket>("/api/v1/queue/walk-in/tickets/", { method: "POST", body: JSON.stringify(data) });

export const fetchTickets = (filters: TicketFilters = {}) => {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => { if (value) params.set(key, value); });
  return api<WalkInTicket[]>(`/api/v1/queue/walk-in/tickets/${params.size ? `?${params}` : ""}`);
};

export const checkInTicket = (id: number) =>
  api<WalkInTicket>(`/api/v1/queue/walk-in/tickets/${id}/check-in/`, { method: "POST" });

export const cancelTicket = (id: number, reason: string) =>
  api<WalkInTicket>(`/api/v1/queue/walk-in/tickets/${id}/cancel/`, { method: "POST", body: JSON.stringify({ reason }) });

export const fetchTicketPrint = (id: number) => api<TicketPrint>(`/api/v1/queue/walk-in/tickets/${id}/print/`);

/* --- doctor's own queue --- */

export type DoctorQueueTicket = {
  id: number;
  token: string;
  status: TicketStatus;
  uhid: string;
  patient_name: string;
  priority_reason: PriorityReason;
  priority: string;
  arrived_at: string | null;
  called_at: string | null;
  consultation_started_at: string | null;
  recall_count: number;
  room: string;
};

export type DoctorQueue = {
  doctor_name: string;
  date: string;
  now_serving: DoctorQueueTicket | null;
  waiting: DoctorQueueTicket[];
  not_arrived: number;
  completed: number;
  cancelled: number;
  no_show: number;
};

export const fetchDoctorQueue = () => api<DoctorQueue>("/api/v1/queue/doctor/today/");
export const callNext = () => api<DoctorQueueTicket>("/api/v1/queue/doctor/call-next/", { method: "POST" });
export const doctorTicketAction = (id: number, action: "start" | "complete" | "send-back") =>
  api<DoctorQueueTicket>(`/api/v1/queue/doctor/tickets/${id}/${action}/`, { method: "POST" });

/* --- waiting-hall boards (administrator) --- */

export type DisplayBoard = {
  id: number;
  name: string;
  department_name: string;
  code: string;
  is_active: boolean;
  board_path: string;
};

export const fetchBoards = () => api<DisplayBoard[]>("/api/v1/queue/boards/");
export const createBoard = (data: { name: string; department_code: string }) =>
  api<DisplayBoard>("/api/v1/queue/boards/", { method: "POST", body: JSON.stringify(data) });
export const updateBoard = (id: number, data: { name?: string; is_active?: boolean }) =>
  api<DisplayBoard>(`/api/v1/queue/boards/${id}/`, { method: "PATCH", body: JSON.stringify(data) });
export const renewBoardCode = (id: number) =>
  api<DisplayBoard>(`/api/v1/queue/boards/${id}/new-code/`, { method: "POST" });

/* --- public pages: no login, so plain fetch without the staff token --- */

export type BoardDoctor = {
  doctor_name: string;
  room: string;
  now_serving: { label: string; kind: "walk_in" | "appointment" } | null;
  next_walk_in: string[];
  walk_in_waiting: number;
  appointments_waiting: number;
};

export type BoardData = {
  board: string;
  facility: string;
  department: string;
  generated_at: string;
  refresh_seconds: number;
  doctors: BoardDoctor[];
};

export type TicketStatusData = {
  token: string;
  status: TicketStatus;
  status_text: string;
  doctor_name: string;
  department_name: string;
  room: string;
  session_date: string;
  session_time: string;
  approx_time: string;
  now_serving: string | null;
  people_ahead: number | null;
  estimated_wait_minutes: number | null;
  checked_at: string;
};

export class PublicQueueError extends Error {
  status: number;
  retryAfter: number;
  constructor(status: number, retryAfter = 0) {
    super(status === 404 ? "not_found" : status === 429 ? "rate_limited" : "unavailable");
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

async function publicGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    signal, credentials: "omit", cache: "no-store", referrerPolicy: "no-referrer",
  });
  if (!response.ok) throw new PublicQueueError(response.status, Number(response.headers.get("Retry-After")) || 0);
  return (await response.json()) as T;
}

export const fetchBoardData = (code: string, signal?: AbortSignal) => publicGet<BoardData>(`/api/v1/queue/board/${encodeURIComponent(code)}/`, signal);
export const fetchTicketStatus = (code: string, signal?: AbortSignal) => publicGet<TicketStatusData>(`/api/v1/queue/ticket/${encodeURIComponent(code)}/`, signal);

/* --- small helpers shared by the screens --- */

export function kathmanduToday(): string {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  const part = (type: string) => parts.find(item => item.type === type)?.value;
  return `${part("year")}-${part("month")}-${part("day")}`;
}

/** The link printed as a QR on the slip; it opens the public ticket page of this frontend. */
export function ticketStatusUrl(publicCode: string): string {
  return `${publicFrontendOrigin()}/t/${encodeURIComponent(publicCode)}`;
}

/** The link a waiting-hall TV opens. */
export function boardScreenUrl(code: string): string {
  return `${publicFrontendOrigin()}/board/${encodeURIComponent(code)}`;
}

function publicFrontendOrigin(): string {
  const configured = import.meta.env.VITE_PUBLIC_FRONTEND_URL;
  if (!configured) return window.location.origin;
  const url = new URL(configured);
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password ||
      url.pathname !== "/" || url.search || url.hash) {
    throw new Error("Public frontend URL must be an HTTP(S) origin.");
  }
  return url.origin;
}
