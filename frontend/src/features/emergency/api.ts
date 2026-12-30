import { api } from "../../shared/api/client";

/* Emergency API (backend: apps/emergency, all under /api/v1/emergency/). */

const BASE = "/api/v1/emergency";

function send<T>(path: string, method: string, body?: unknown): Promise<T> {
  return api<T>(`${BASE}/${path}`, { method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
}

export type Sex = "M" | "F" | "O" | "U";
export type ArrivalMode = "walk_in" | "ambulance" | "police" | "referred" | "other";
export type Outcome = "discharge" | "admit" | "refer" | "lama" | "death";

export type VisitRow = {
  id: string; encounter_id: number; number: string; status: "open" | "closed" | "cancelled";
  patient: { id: string; uhid: string; name: string; sex: Sex; dob: string | null; dob_is_estimated: boolean; status: string };
  is_unknown: boolean; complaint: string; arrival_mode: ArrivalMode;
  arrived_at: string; seen_at: string | null; closed_at: string | null;
  level: number | null; target_minutes: number | null; due_at: string | null; waiting_seconds: number; breached: boolean;
  doctor_id: number | null; doctor_name: string;
  bed: { id: string; code: string; since: string } | null;
};
export type Board = {
  now: string; visits: VisitRow[]; hidden_count: number; counts: Record<string, number>; untriaged: number; breached: number;
};
export type AdmissionRequest = {
  id: string; visit_id: string; visit_number: string; patient_name: string; patient_uhid: string; department_name: string;
  reason: string; status: "pending" | "accepted" | "cancelled"; requested_by_name: string; requested_at: string;
  accepted_at: string | null; admission_number: string;
  cancelled_at: string | null; cancel_reason: string;
};
export type VisitDetail = VisitRow & {
  brought_by: string; identifying_marks: string; is_my_patient: boolean; cancel_reason: string;
  triage_history: { id: string; level: number; note: string; assessed_at: string; recorded_by_name: string }[];
  doctor_history: { id: string; doctor_name: string; reason: string; assigned_at: string }[];
  disposition: {
    kind: Outcome; decided_at: string; summary: string; follow_up: string; referred_to: string; risks_explained: boolean;
    signed_by_name: string; signed_by_relation: string; died_at: string | null; brought_dead: boolean; recorded_by_name: string;
  } | null;
  admission_request: AdmissionRequest | null;
};

export type Department = { id: number; code: string; name: string };
export type TargetField = `target_minutes_${1 | 2 | 3 | 4 | 5}`;
export type EmergencySettings = Record<TargetField, number | null> & {
  configured: boolean; department: Department | null; departments: Department[];
};
export type Bed = {
  id: string; code: string; name: string; is_active: boolean; occupied: boolean; since: string | null;
  visit_id: string | null; visit_number: string; patient_name: string;
};

export type Registration = {
  complaint: string; arrival_mode: ArrivalMode; brought_by: string; identifying_marks: string;
  patient_id?: string;
  new_patient?: { name: string; sex: Sex; dob: string; dob_is_estimated: boolean; phone: string };
  unknown?: { sex: Sex; estimated_age: number | null };
};
export type Registered = { id: string; number: string; patient_uhid: string; patient_name: string; arrived_at: string };

export type CaseFields = {
  incident_type: string; incident_at: string | null; incident_place: string; description: string; injuries: string;
  brought_by: string; police_informed_at: string | null; police_station: string; police_officer: string; police_reference: string;
};
export type MedicoLegalCase = {
  number: string; version: number; locked_at: string | null; locked_by_name: string;
  versions: (CaseFields & { version: number; created_at: string; recorded_by_name: string })[];
  addenda: { id: string; text: string; created_at: string; recorded_by_name: string }[];
};
type CaseEnvelope = { case: MedicoLegalCase | null };

export const vitalsPath = (visitId: string) => `${BASE}/visits/${visitId}/vitals/`;

export const fetchBoard = () => send<Board>("board/", "GET");
export const fetchSettings = () => send<EmergencySettings>("settings/", "GET");
export const saveSettings = (body: Record<TargetField, number | null> & { department_id: number }) =>
  send<EmergencySettings>("settings/", "PUT", body);
export const fetchBeds = () => send<Bed[]>("beds/", "GET");
export const createBed = (body: { code: string; name: string }) => send<Bed>("beds/", "POST", body);
export const updateBed = (id: string, body: { is_active: boolean }) => send<Bed>(`beds/${id}/`, "PATCH", body);

export const fetchClosedVisits = (search = "") =>
  send<VisitRow[]>(`visits/?status=closed${search ? `&search=${encodeURIComponent(search)}` : ""}`, "GET");
export const fetchVisit = (id: string) => send<VisitDetail>(`visits/${id}/`, "GET");
export const registerVisit = (body: Registration) => send<Registered>("visits/", "POST", body);
export const triageVisit = (id: string, body: { level: number; note: string }) =>
  send<VisitDetail>(`visits/${id}/triage/`, "POST", body);
export const takePatient = (id: string, reason: string) => send<VisitDetail>(`visits/${id}/doctor/`, "POST", { reason });
export const assignBed = (id: string, bedId: string) => send<VisitDetail>(`visits/${id}/bed/`, "POST", { bed_id: bedId });
export const releaseBed = (id: string) => send<VisitDetail>(`visits/${id}/bed/`, "DELETE");
export const closeVisit = (id: string, body: Record<string, unknown>) =>
  send<VisitDetail>(`visits/${id}/disposition/`, "POST", body);
/** Undo a visit registered by mistake; refused once any care is recorded. */
export const cancelVisit = (id: string, reason: string) => send<{ number: string }>(`visits/${id}/cancel/`, "POST", { reason });

export const fetchAdmissionRequests = () => send<AdmissionRequest[]>("admission-requests/", "GET");
export const cancelAdmissionRequest = (id: string, reason: string) =>
  send<AdmissionRequest>(`admission-requests/${id}/cancel/`, "POST", { reason });

export const fetchCase = (visitId: string) => send<CaseEnvelope>(`visits/${visitId}/mlc/`, "GET");
export const saveCase = (visitId: string, version: number, fields: CaseFields) =>
  send<CaseEnvelope>(`visits/${visitId}/mlc/`, "PUT", { version, ...fields });
export const lockCase = (visitId: string, version: number) =>
  send<CaseEnvelope>(`visits/${visitId}/mlc/lock/`, "POST", { version });
export const addCaseAddendum = (visitId: string, text: string) =>
  send<CaseEnvelope>(`visits/${visitId}/mlc/addenda/`, "POST", { text });
