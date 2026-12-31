import { api } from "../../shared/api/client";
import type { VisitRow } from "../emergency/api";

/* Inpatient API (backend: apps/ipd, all under /api/v1/ipd/). Ward nursing is in ../nursing/api.ts. */

export function send<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  return api<T>(`/api/v1/${path}`, { method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
}
const ipd = <T>(path: string, method?: string, body?: unknown) => send<T>(`ipd/${path}`, method, body);

export type BedStatus = "available" | "reserved" | "occupied" | "vacated" | "blocked";
export type ChargeUnit = "day_cutoff" | "day_24h" | "hour";
export type AdmissionStatus = "admitted" | "discharged" | "cancelled";
export type Outcome = "discharge" | "lama" | "refer" | "death" | "absconded";
type Recorded = { recorded_by_name: string };

export type ChargeRule = { unit: ChargeUnit; cutoff_hour: number | null; move_rule: "first" | "last" };
export type Room = { id: string; ward_id: string; code: string; name: string };
export type Ward = { id: string; code: string; name: string; rooms: Room[] };
export type BedClass = { id: string; code: string; name: string; is_active: boolean };
export type ChecklistItem = { id: string; label: string; is_required: boolean; is_active: boolean; position: number };
export type Setup = {
  charge_rule: (ChargeRule & { created_at: string }) | null; bed_classes: BedClass[]; wards: Ward[]; checklist: ChecklistItem[];
};
export type PlaceKind = "wards" | "rooms" | "bed-classes" | "beds" | "checklist-items";

export type Place = { id: string; code: string; room: string; ward_id: string; ward: string };
export type BoardBed = Place & {
  room_id: string; bed_class_id: string; bed_class: string; status: BedStatus; status_since: string; blocked_reason: string;
  is_active: boolean; admission_id: string | null; admission_number: string; patient_id: string | null; patient_name: string;
  reservation_note: string;
};
export type BedEvent = Recorded & { id: string; from_status: BedStatus; to_status: BedStatus; reason: string; at: string };

export type AdmissionRow = {
  id: string; encounter_id: number; number: string; status: AdmissionStatus; patient: VisitRow["patient"];
  source: "emergency" | "opd" | "direct"; admitted_at: string; closed_at: string | null; department_name: string;
  doctor_id: number; doctor_name: string; bed: Place; bed_since: string; bed_class: string;
};
export type Clearance = Recorded & { reason: string; created_at: string };
export type GatePass = Recorded & { number: string; released_to: string; created_at: string };
export type AdmissionDetail = AdmissionRow & {
  diagnosis: string; cancel_reason: string; is_my_patient: boolean; bed_time_unit: ChargeUnit;
  bed_time: { bed_class: string; quantity: number }[];
  bed_history: { id: string; ward: string; room: string; bed: string; bed_class: string; started_at: string; ended_at: string | null; reason: string }[];
  doctor_history: { id: string; doctor_name: string; reason: string; at: string }[];
  discharge: (Recorded & {
    kind: Outcome; at: string; note: string; referred_to: string; risks_explained: boolean; signed_by_name: string;
    signed_by_relation: string; died_at: string | null; last_seen_at: string | null;
  }) | null;
  clearance: Clearance | null; gate_pass: GatePass | null; summary_status: "none" | "draft" | "signed";
};
/** Whether the bill lets the patient go: paid, on approved credit, or by a recorded exception. */
export type Settlement = { basis: "paid" | "credit" | "exception" | ""; is_clear: boolean; unbilled: number; due: string; credit: string };
export type LeavingRow = AdmissionRow & {
  outcome: Outcome; clearance: Clearance | null; settlement: Settlement;
  charges: { id: string; description: string; quantity: string; unit_price: string | null; occurred_at: string }[];
};

export type WaitingRequest = {
  id: string; patient_id: string; patient_name: string; patient_uhid: string; visit_number: string; department_id: number;
  department_name: string; requested_by_id: number; requested_by_name: string; requested_at: string; reason: string;
};
export type AdmitOptions = {
  ready: boolean; departments: { id: number; code: string; name: string }[]; doctors: { id: number; name: string; specialty: string }[];
  admission_request: WaitingRequest | null;
  opd_visits: { id: number; number: string; opened_at: string; department_id: number; department_name: string; practitioner_id: number; doctor_name: string }[];
};
export type ParticularsFields = {
  attendant_name: string; attendant_relation: string; attendant_phone: string; consent_treatment: boolean;
  consent_share_information: boolean; consent_estimate: boolean; consent_by: string; estimate_amount: string | null; estimate_note: string;
};
export type Particulars = Recorded & ParticularsFields & { id: string; created_at: string };
export type AdmitBody = {
  patient_id: string; bed_id: string; department_id: number; doctor_id: number; diagnosis: string;
  admission_request_id?: string; opd_encounter_id?: number; particulars?: ParticularsFields;
};
export type Admitted = { id: string; number: string; patient_name: string; status: AdmissionStatus; admitted_at: string };

export type Note = Recorded & { id: string; noted_at: string; text: string; plan: string; corrects_id: string | null; corrected: boolean; created_at: string };
export type NoteInput = { text: string; plan?: string; noted_at?: string | null; corrects_id?: string | null };
export type ChecklistRow = Recorded & { item_id: string; label: string; is_required: boolean; done: boolean; note: string; recorded_at: string | null };
export type SummaryField = "diagnosis" | "presentation" | "course" | "treatment" | "condition" | "medicines" | "advice" | "follow_up";
export type SummarySections = Record<SummaryField, string>;
export type Summary = {
  version: number; signed_at: string | null; signed_by_name: string; can_write: boolean; sections: SummarySections | null;
  assembled: SummarySections | null; addenda: (Recorded & { id: string; text: string; created_at: string })[];
};

export const fetchSetup = () => ipd<Setup>("setup/");
export const saveChargeRule = (rule: ChargeRule) => ipd<Setup>("setup/", "PUT", rule);
export const addPlace = (kind: PlaceKind, body: Record<string, unknown>) => ipd(`${kind}/`, "POST", body);
export const changePlace = (kind: PlaceKind, id: string, body: Record<string, unknown>) => ipd(`${kind}/${id}/`, "PATCH", body);

export const fetchBoard = () => ipd<BoardBed[]>("board/");
export const changeBed = (id: string, action: "block" | "unblock" | "cleaned", reason = "") =>
  ipd(`beds/${id}/state/`, "POST", { action, reason });
export const reserveBed = (id: string, patientId: string, note: string) => ipd(`beds/${id}/reservation/`, "POST", { patient_id: patientId, note });
export const releaseBed = (id: string) => ipd(`beds/${id}/reservation/`, "DELETE");
export const fetchBedHistory = (id: string) => ipd<BedEvent[]>(`beds/${id}/history/`);

export const fetchWaiting = () => ipd<WaitingRequest[]>("admission-requests/");
export const fetchAdmitOptions = (patientId: string) => ipd<AdmitOptions>(`patients/${patientId}/admit-options/`);
export const fetchAdmissions = (status: AdmissionStatus | "", search = "") =>
  ipd<AdmissionRow[]>(`admissions/?${new URLSearchParams({ ...(status ? { status } : {}), ...(search ? { search } : {}) })}`);
export const admitPatient = (body: AdmitBody) => ipd<Admitted>("admissions/", "POST", body);
export const fetchLeaving = () => ipd<LeavingRow[]>("leaving/");

const one = (id: string, path = "") => `admissions/${id}/${path}`;
export const fetchAdmission = (id: string) => ipd<AdmissionDetail>(one(id));
export const fetchParticulars = (id: string) => ipd<Particulars[]>(one(id, "particulars/"));
export const saveParticulars = (id: string, body: ParticularsFields) => ipd<Particulars>(one(id, "particulars/"), "POST", body);
export const cancelAdmission = (id: string, reason: string) => ipd<Admitted>(one(id, "cancel/"), "POST", { reason });
export const transferPatient = (id: string, bedId: string, reason: string) =>
  ipd<AdmissionDetail>(one(id, "transfer/"), "POST", { bed_id: bedId, reason });
export const takeOver = (id: string, reason: string) => ipd<AdmissionDetail>(one(id, "doctor/"), "POST", { reason });
export const fetchRounds = (id: string) => ipd<Note[]>(one(id, "rounds/"));
export const addRound = (id: string, body: NoteInput) => ipd<Note>(one(id, "rounds/"), "POST", body);
export const fetchChecklist = (id: string) => ipd<ChecklistRow[]>(one(id, "checklist/"));
export const tickChecklist = (id: string, itemId: string, done: boolean, note = "") =>
  ipd<ChecklistRow[]>(one(id, "checklist/"), "POST", { item_id: itemId, done, note });
export const fetchSummary = (id: string) => ipd<Summary>(one(id, "summary/"));
export const saveSummary = (id: string, version: number, sections: SummarySections) =>
  ipd<Summary>(one(id, "summary/"), "PUT", { version, ...sections });
export const signSummary = (id: string, version: number) => ipd<Summary>(one(id, "summary/sign/"), "POST", { version });
export const addSummaryNote = (id: string, text: string) => ipd<Summary>(one(id, "summary/addenda/"), "POST", { text });
export const dischargePatient = (id: string, body: Record<string, unknown>) => ipd<AdmissionDetail>(one(id, "discharge/"), "POST", body);
export const clearSettlement = (id: string, reason: string) => ipd<Clearance>(one(id, "clearance/"), "POST", { reason });
export const issueGatePass = (id: string, releasedTo: string) => ipd<GatePass>(one(id, "gate-pass/"), "POST", { released_to: releasedTo });
