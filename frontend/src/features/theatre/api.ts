import { send, type Place } from "../ipd/api";
import type { VisitRow } from "../emergency/api";

/* Operating theatre API (backend: apps/ot, all under /api/v1/ot/). */

const ot = <T>(path: string, method?: string, body?: unknown) => send<T>(`ot/${path}`, method, body);

export type Stage = "pre_op" | "sign_in" | "time_out" | "sign_out";
export type OperationStatus = "booked" | "postponed" | "signed_in" | "operating" | "signed_out" | "recovery" | "completed" | "cancelled";
export type Urgency = "elective" | "emergency";
export type Side = "left" | "right" | "both" | "none";
export type Anaesthesia = "general" | "regional" | "sedation" | "local";
type Recorded = { recorded_by_name: string; created_at: string };

export type SetupRow = { id: string; code: string; name: string; is_active: boolean };
export type ChecklistLine = { id: string; stage: Stage; label: string; is_required: boolean; is_active: boolean; position: number };
export type Setup = {
  charge_rule: { block_minutes: number; created_at: string } | null; theatres: SetupRow[]; procedures: SetupRow[]; checklist: ChecklistLine[];
  missing: string[]; departments: { id: number; code: string; name: string }[]; doctors: { id: number; name: string; specialty: string }[];
};
export type SetupKind = "theatres" | "procedures" | "checklist-lines";

export type OperationRow = {
  id: string; number: string; status: OperationStatus; urgency: Urgency; patient: VisitRow["patient"]; procedure: string; side: Side;
  department_name: string; theatre_id: string; theatre: string; surgeon_id: number; surgeon_name: string; anaesthetist_id: number | null;
  anaesthetist_name: string; anaesthesia: Anaesthesia; starts_at: string | null; ends_at: string | null; bed: Place | null;
};
export type Consent = Recorded & {
  id: string; kind: "given" | "emergency" | "refused"; given_by: string; relation: string; witness: string; explained_by_name: string;
  covers_anaesthesia: boolean; note: string;
};
export type Answer = "yes" | "no" | "na";
export type ChecklistRecord = Recorded & {
  id: string; stage: Stage; booking_version: number; at: string; note: string;
  answers: { id: string; label: string; is_required: boolean; answer: Answer; note: string }[];
};
export type EntryKind = "assessment" | "readings" | "drug" | "fluid" | "event";
export type Reading = "bp_systolic" | "bp_diastolic" | "pulse" | "respiratory_rate" | "spo2" | "etco2";
export type Entry = Recorded & Record<Reading, number | null> & {
  id: string; record: "anaesthesia" | "recovery"; kind: EntryKind; at: string; text: string; dose: string; corrects_id: string | null; corrected: boolean;
};
export type EntryInput = Partial<Record<Reading, number>> & { kind: EntryKind; at?: string | null; text?: string; dose?: string; corrects_id?: string };
export type Implant = Recorded & {
  id: string; name: string; manufacturer: string; batch_no: string; serial_no: string; expiry_date: string | null; body_site: string;
  quantity: number; note: string; from_stores: boolean; corrects_id: string | null; corrected: boolean;
};
export type ImplantInput = {
  batch_id?: string | null; name?: string; manufacturer?: string; batch_no?: string; serial_no?: string; expiry_date?: string | null;
  body_site: string; quantity: number; note?: string; corrects_id?: string;
};
export type Destination = "ward" | "icu" | "emergency" | "home" | "died";
export type OperationDetail = OperationRow & {
  details: string; booking_version: number; admission_id: string | null; entered_at: string | null; left_at: string | null; closed_at: string | null;
  cancel_reason: string; is_surgeon: boolean; pre_op_done: boolean; consent_problem: string; note_status: "none" | "draft" | "signed";
  booking_history: (Recorded & {
    id: string; theatre: string; surgeon_name: string; anaesthetist_name: string; anaesthesia: Anaesthesia; starts_at: string | null; ends_at: string | null; reason: string;
  })[];
  consents: Consent[]; checklists: ChecklistRecord[]; entries: Entry[]; implants: Implant[];
  return_record: { destination: Destination; at: string; condition: string; handed_to: string; recorded_by_name: string } | null;
};
export type BookBody = {
  patient_id: string; department_id: number; procedure_id: string; side: Side; details: string; urgency: Urgency; anaesthesia: Anaesthesia;
  theatre_id: string; surgeon_id: number; anaesthetist_id: number | null; starts_at: string; ends_at: string;
};
export type BookingChange = Partial<Pick<BookBody, "theatre_id" | "surgeon_id" | "anaesthetist_id" | "anaesthesia" | "starts_at" | "ends_at">> & { reason: string };

export type NoteField = "performed" | "findings" | "technique" | "specimens" | "blood_loss" | "complications" | "plan";
export type NoteSections = Record<NoteField, string>;
export type OperationNote = {
  version: number; signed_at: string | null; signed_by_name: string; can_write: boolean; sections: NoteSections | null;
  addenda: (Recorded & { id: string; text: string })[];
};
export type ImplantBatch = { id: string; name: string; batch_no: string; serial_no: string; expiry_date: string | null };
export type Recall = {
  hidden_count: number;
  implants: (Pick<Implant, "id" | "name" | "manufacturer" | "batch_no" | "serial_no" | "expiry_date" | "body_site" | "quantity"> & {
    operation_id: string; operation_number: string; operated_at: string; surgeon_name: string; patient: VisitRow["patient"];
  })[];
};

export const fetchSetup = () => ot<Setup>("setup/");
export const saveChargeRule = (blockMinutes: number) => ot<Setup>("setup/", "PUT", { block_minutes: blockMinutes });
export const addSetup = (kind: SetupKind, body: Record<string, unknown>) => ot(`${kind}/`, "POST", body);
export const changeSetup = (kind: SetupKind, id: string, body: Record<string, unknown>) => ot(`${kind}/${id}/`, "PATCH", body);

export const fetchOperations = (date: string, search = "") =>
  ot<OperationRow[]>(`operations/?${new URLSearchParams(search ? { search } : { date })}`);
export const bookOperation = (body: BookBody) => ot<OperationRow>("operations/", "POST", body);

const one = (id: string, path = "") => `operations/${id}/${path}`;
const act = (path: string) => (id: string, body: Record<string, unknown> = {}) => ot<OperationDetail>(one(id, path), "POST", body);
export const fetchOperation = (id: string) => ot<OperationDetail>(one(id));
export const changeBooking = (id: string, body: BookingChange) => ot<OperationDetail>(one(id, "booking/"), "POST", body);
export const cancelOperation = act("cancel/");
export const takeOver = act("team/");
export const recordConsent = act("consents/");
export const confirmStage = act("checklists/");
export const leaveTheatre = act("leave-theatre/");
export const returnPatient = act("return/");
export const addEntry = (id: string, record: Entry["record"], body: EntryInput) => ot<OperationDetail>(one(id, `${record}/`), "POST", body);
export const recordImplant = (id: string, body: ImplantInput) => ot<OperationDetail>(one(id, "implants/"), "POST", body);
export const fetchNote = (id: string) => ot<OperationNote>(one(id, "note/"));
export const saveNote = (id: string, version: number, sections: NoteSections) => ot<OperationNote>(one(id, "note/"), "PUT", { version, ...sections });
export const signNote = (id: string, version: number) => ot<OperationNote>(one(id, "note/sign/"), "POST", { version });
export const addNoteAddendum = (id: string, text: string) => ot<OperationNote>(one(id, "note/addenda/"), "POST", { text });
export const searchBatches = (query: string) => ot<ImplantBatch[]>(`implant-batches/?q=${encodeURIComponent(query)}`);
export const searchRecall = (query: string) => ot<Recall>(`recall/?q=${encodeURIComponent(query)}`);
