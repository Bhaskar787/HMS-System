import { api } from "../../shared/api/client";
import { ApiError } from "../../shared/api/session";

/* OPD and EMR API (backend: apps/emr, all under /api/v1/emr/). */

const BASE = "/api/v1/emr";

function post<T>(path: string, body: unknown, method = "POST"): Promise<T> {
  return api<T>(path, { method, body: JSON.stringify(body) });
}

/* --- encounter (visit folder) --- */

export type EncounterStatus = "open" | "in_consultation" | "completed" | "cancelled";

export const ENCOUNTER_STATUS_LABELS: Record<EncounterStatus, string> = {
  open: "Arrived",
  in_consultation: "In consultation",
  completed: "Completed",
  cancelled: "Cancelled",
};

export function encounterTone(status: EncounterStatus): "neutral" | "success" | "warning" | "info" {
  if (status === "completed") return "success";
  if (status === "cancelled") return "warning";
  return "info";
}

export type Encounter = {
  id: number;
  number: string;
  status: EncounterStatus;
  patient_id: string;
  patient_uhid: string;
  patient_name: string;
  practitioner_id: number;
  doctor_name: string;
  department_name: string;
  department_code: string;
  appointment_id: number | null;
  walk_in_ticket_id: number | null;
  source: "appointment" | "walk_in" | "emergency" | "inpatient" | "";
  is_my_visit: boolean;
  opened_at: string;
  consultation_started_at: string | null;
  closed_at: string | null;
};

export function fetchEncounter(id: number | string): Promise<Encounter> {
  return api<Encounter>(`${BASE}/encounters/${id}/`);
}

/** The encounter opened for a walk-in ticket or an appointment, or null if none yet. */
export async function findEncounter(source: { walkInTicket?: number; appointment?: number }): Promise<Encounter | null> {
  const query = source.walkInTicket ? `walk_in_ticket=${source.walkInTicket}` : `appointment=${source.appointment}`;
  const rows = await api<Encounter[]>(`${BASE}/encounters/?${query}`);
  return rows[0] ?? null;
}

/** Notes, diagnoses and prescriptions may still be written (prescriptions only before Complete). */
export function isActive(encounter: Encounter): boolean {
  return encounter.status === "open" || encounter.status === "in_consultation";
}

/* --- vitals --- */

export type Vitals = {
  id: number;
  taken_at: string;
  bp_systolic: number | null;
  bp_diastolic: number | null;
  pulse: number | null;
  respiratory_rate: number | null;
  temperature_c: string | null;
  spo2: number | null;
  weight_kg: string | null;
  height_cm: string | null;
  bmi: string | null;
  note: string;
  corrects_id: number | null;
  corrected: boolean;
  recorded_by_name: string;
};

export type VitalsInput = Partial<Record<
  "bp_systolic" | "bp_diastolic" | "pulse" | "respiratory_rate" | "temperature_c" | "spo2" | "weight_kg" | "height_cm",
  string>> & { note?: string; corrects?: number };

/** `path` is given where another module opens the same vitals to its own staff (emergency). */
export function fetchVitals(encounterId: number, path = `${BASE}/encounters/${encounterId}/vitals/`): Promise<Vitals[]> {
  return api<Vitals[]>(path);
}

export function recordVitals(encounterId: number, input: VitalsInput, path = `${BASE}/encounters/${encounterId}/vitals/`): Promise<Vitals> {
  const body: Record<string, string | number> = {};
  for (const [key, value] of Object.entries(input)) {
    if (value !== undefined && value !== "") body[key] = value;
  }
  return post<Vitals>(path, body);
}

/* --- doctor's note --- */

export const NOTE_SECTIONS = [
  { key: "chief_complaint", label: "Chief complaint", rows: 2, placeholder: "e.g. Fever and cough for 3 days" },
  { key: "history", label: "History", rows: 4, placeholder: "Onset, duration, past illness, allergies, medicines" },
  { key: "examination", label: "Examination", rows: 4, placeholder: "General and system examination findings" },
  { key: "assessment", label: "Assessment", rows: 2, placeholder: "Your clinical impression in words" },
  { key: "plan", label: "Plan", rows: 3, placeholder: "Treatment, tests, advice, follow-up" },
] as const;

export type NoteSection = (typeof NOTE_SECTIONS)[number]["key"];

export type Addendum = { id: number; text: string; author_name: string; created_at: string };

export type ClinicalNote = Record<NoteSection, string> & {
  id: number;
  status: "draft" | "signed";
  version: number;
  author_name: string;
  signed_at: string | null;
  signed_by_name: string;
  addenda: Addendum[];
  updated_at: string;
};

/** The visit's note, or null when none has been written yet. */
export async function fetchNote(encounterId: number): Promise<ClinicalNote | null> {
  try {
    return await api<ClinicalNote>(`${BASE}/encounters/${encounterId}/note/`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export function saveNote(encounterId: number, sections: Partial<Record<NoteSection, string>>, version?: number): Promise<ClinicalNote> {
  return post<ClinicalNote>(`${BASE}/encounters/${encounterId}/note/`, version ? { ...sections, version } : sections, "PUT");
}

export function signNote(encounterId: number, version: number): Promise<ClinicalNote> {
  return post<ClinicalNote>(`${BASE}/encounters/${encounterId}/note/sign/`, { version });
}

export function addAddendum(encounterId: number, text: string): Promise<Addendum> {
  return post<Addendum>(`${BASE}/encounters/${encounterId}/note/addenda/`, { text });
}

/* --- diagnoses --- */

export type DiagnosisCode = { id: number; system: string; code: string; title: string; source: "demo" | "import" };

export type Diagnosis = {
  id: number;
  code_value: string;
  code_title: string;
  text: string;
  is_primary: boolean;
  status: "active" | "removed";
  author_name: string;
  removed_reason: string;
};

export function searchDiagnosisCodes(query: string): Promise<DiagnosisCode[]> {
  return api<DiagnosisCode[]>(`${BASE}/diagnosis-codes/?q=${encodeURIComponent(query)}`);
}

export function fetchDiagnoses(encounterId: number): Promise<Diagnosis[]> {
  return api<Diagnosis[]>(`${BASE}/encounters/${encounterId}/diagnoses/`);
}

export function addDiagnosis(encounterId: number, input: { code_id?: number; text?: string; is_primary: boolean }): Promise<Diagnosis> {
  return post<Diagnosis>(`${BASE}/encounters/${encounterId}/diagnoses/`, input);
}

export function removeDiagnosis(encounterId: number, diagnosisId: number, reason: string): Promise<Diagnosis> {
  return post<Diagnosis>(`${BASE}/encounters/${encounterId}/diagnoses/${diagnosisId}/remove/`, { reason });
}

/* --- prescriptions --- */

export const FREQUENCY_OPTIONS = [
  { value: "OD", label: "OD · once a day", perDay: 1 },
  { value: "BD", label: "BD · twice a day", perDay: 2 },
  { value: "TDS", label: "TDS · three times a day", perDay: 3 },
  { value: "QID", label: "QID · four times a day", perDay: 4 },
  { value: "HS", label: "HS · at bedtime", perDay: 1 },
  { value: "SOS", label: "SOS · when needed", perDay: 0 },
  { value: "STAT", label: "STAT · once, now", perDay: 0 },
] as const;

export const FORM_OPTIONS = [
  ["tablet", "Tablet"], ["capsule", "Capsule"], ["syrup", "Syrup"], ["injection", "Injection"],
  ["drops", "Drops"], ["ointment", "Ointment"], ["inhaler", "Inhaler"], ["other", "Other"],
] as const;

export const ROUTE_OPTIONS = [
  ["oral", "By mouth"], ["iv", "IV"], ["im", "IM"], ["sc", "SC"], ["topical", "On the skin"],
  ["inhaled", "Inhaled"], ["eye", "Eye"], ["ear", "Ear"], ["nasal", "Nose"], ["rectal", "Rectal"], ["other", "Other"],
] as const;

export type Frequency = (typeof FREQUENCY_OPTIONS)[number]["value"];

export type PrescriptionLine = {
  drug_name: string;
  strength: string;
  form: string;
  dose: string;
  route: string;
  frequency: Frequency;
  duration_days: number;
  quantity: number;
  instructions: string;
  controlled: boolean;
};

export type Prescription = {
  id: number;
  status: "issued" | "cancelled";
  issued_at: string;
  prescriber_name: string;
  prescriber_council: string;
  prescriber_registration_no: string;
  advice: string;
  items: (PrescriptionLine & { line_no: number; frequency_label: string })[];
  cancelled_at: string | null;
  cancel_reason: string;
};

/** Suggested quantity when the dose starts with a number (e.g. "1 tablet" TDS 5 days = 15). */
export function suggestQuantity(dose: string, frequency: Frequency, days: number): number | null {
  const perDose = Number.parseFloat(dose);
  const perDay = FREQUENCY_OPTIONS.find((option) => option.value === frequency)?.perDay ?? 0;
  if (!Number.isFinite(perDose) || perDose <= 0 || perDay === 0 || days <= 0) return null;
  return Math.ceil(perDose * perDay * days);
}

export function fetchPrescriptions(encounterId: number): Promise<Prescription[]> {
  return api<Prescription[]>(`${BASE}/encounters/${encounterId}/prescriptions/`);
}

export function issuePrescription(encounterId: number, items: PrescriptionLine[], advice: string): Promise<Prescription> {
  return post<Prescription>(`${BASE}/encounters/${encounterId}/prescriptions/`, { items, advice });
}

export function cancelPrescription(encounterId: number, prescriptionId: number, reason: string): Promise<Prescription> {
  return post<Prescription>(`${BASE}/encounters/${encounterId}/prescriptions/${prescriptionId}/cancel/`, { reason });
}

/* --- past visits --- */

export type HistoryVisit = {
  id: number;
  number: string;
  status: EncounterStatus;
  opened_at: string;
  doctor_name: string;
  department_name: string;
  department_code: string;
  chief_complaint: string;
  note_status: "none" | "draft" | "signed";
  diagnoses: { code: string; title: string; text: string; is_primary: boolean }[];
  latest_vitals: { bp_systolic: number | null; bp_diastolic: number | null; pulse: number | null;
    temperature_c: string | null; spo2: number | null; weight_kg: string | null } | null;
  medicines: { drug_name: string; strength: string; dose: string; frequency: string; duration_days: number }[];
};

export function fetchHistory(patientId: string, before?: number): Promise<HistoryVisit[]> {
  return api<HistoryVisit[]>(`${BASE}/encounters/history/?patient=${patientId}&limit=10${before ? `&before=${before}` : ""}`);
}

export function errorText(reason: unknown, fallback: string): string {
  return reason instanceof Error && reason.message ? reason.message : fallback;
}