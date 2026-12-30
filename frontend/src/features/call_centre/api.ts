import { api } from "../../shared/api/client";
import type { Page } from "../../shared/api/pagination";
import type { EVENTS, Outcome, PURPOSES, RELATIONS } from "./presentation";

/* Call centre API (backend: apps/call_centre). Free slots come from the scheduling API. */

const BASE = "/api/v1/call-centre";

function send<T>(path: string, method: string, body?: unknown): Promise<T> {
  return api<T>(`${BASE}/${path}`, { method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
}

export type Person = { id: number; name: string };
export type LinkedPatient = { id: string; uhid: string; name: string };
export type FoundPatient = LinkedPatient & { phone_ending: string };
export type Enquiry = {
  id: string; number: string; status: "open" | "closed"; caller_name: string; caller_phone: string;
  relation: keyof typeof RELATIONS; purpose: keyof typeof PURPOSES; notes: string; patient: LinkedPatient | null;
  assigned_to: Person | null; follow_up_on: string | null; outcome: Outcome | ""; closed_at: string | null; version: number;
  appointment: { id: number; doctor: string; department: string; start_at: string; status: string } | null;
  created_at: string; logged_by: string;
};
export type EnquiryDetail = Enquiry & {
  events: { id: string; kind: keyof typeof EVENTS; note: string; assigned_to: string; follow_up_on: string | null; outcome: Outcome | ""; created_at: string; by: string }[];
};
export type NextStep = { outcome: Outcome | ""; follow_up_on: string | null };
export type NewCall = NextStep & {
  caller_name: string; caller_phone: string; relation: string; purpose: string; notes: string; patient_id: string | null; assigned_to_id: number | null;
};
export type DoctorDay = {
  practitioner_id: number; doctor: string; specialty: string; department_id: number; department: string;
  sessions: { start: string; end: string; walk_in: boolean; room: string }[]; free_slots: number; next_free_at: string | null; is_away: boolean;
};

export const fetchEnquiries = (filters: { status?: string; due?: string; mine?: boolean; search?: string; page: number }) => {
  const query = new URLSearchParams({ page: String(filters.page) });
  for (const key of ["status", "due", "search"] as const) if (filters[key]) query.set(key, filters[key]);
  if (filters.mine) query.set("mine", "true");
  return send<Page<Enquiry> & { hidden_count: number }>(`enquiries/?${query}`, "GET");
};
export const fetchEnquiry = (id: string) => send<EnquiryDetail>(`enquiries/${id}/`, "GET");
export const logCall = (body: NewCall) => send<EnquiryDetail>("enquiries/", "POST", body);
const act = (row: Enquiry, action: string, body: object) =>
  send<EnquiryDetail>(`enquiries/${row.id}/${action}/`, "POST", { expected_version: row.version, ...body });
export const recordCall = (row: Enquiry, body: NextStep & { reached: boolean; note: string }) => act(row, "calls", body);
export const assignCall = (row: Enquiry, userId: number | null) => act(row, "assign", { assigned_to_id: userId });
export const linkPatient = (row: Enquiry, patientId: string) => act(row, "patient", { patient_id: patientId });
export const bookFromCall = (row: Enquiry, slotId: number) => act(row, "booking", { slot_id: slotId });
export const fetchCallTakers = () => send<Person[]>("staff/", "GET");
export const findPatients = (query: string) => send<FoundPatient[]>(`patients/?${new URLSearchParams({ q: query })}`, "GET");
export const fetchDoctorDay = (date: string) => send<DoctorDay[]>(`availability/?${new URLSearchParams({ date })}`, "GET");
