import { send, type AdmissionRow, type Note, type NoteInput } from "../ipd/api";

/* Ward nursing API (backend: apps/ipd, under /api/v1/nursing/). Needs the ipd and nursing modules. */

const ward = <T>(path: string, method?: string, body?: unknown) => send<T>(`nursing/${path}`, method, body);

export type WorklistRow = AdmissionRow & { doses_due: number; last_vitals_at: string | null };
export type WardOption = { id: string; code: string; name: string };
export type Worklist = { wards: WardOption[]; patients: WorklistRow[] };

export type FluidDirection = "in" | "out";
export type Fluid = {
  id: string; direction: FluidDirection; kind: string; volume_ml: number | null; at: string; note: string; corrects_id: string | null;
  corrected: boolean; recorded_by_name: string;
};
type Totals = { intake: number; output: number; balance: number };
export type FluidChart = { entries: Fluid[]; last_24_hours: Totals; whole_stay: Totals };
export type FluidInput = { direction: FluidDirection; kind: string; volume_ml: number | null; at?: string | null; note?: string; corrects_id?: string };

export type Schedule = "times" | "as_needed" | "once";
export type DoseOutcome = "given" | "held" | "refused" | "missed" | "error";
export type Order = {
  id: string; drug_name: string; strength: string; dose: string; route: string; schedule: Schedule; dose_times: string[]; instructions: string;
  is_high_alert: boolean; is_controlled: boolean; starts_at: string; ends_at: string | null; status: "active" | "stopped";
  prescriber_name: string; prescriber_council: string; prescriber_registration_no: string; stopped_at: string | null;
  stopped_by_name: string; stop_reason: string;
};
export type OrderInput = {
  item_id: string | null; drug_name: string; strength: string; dose: string; route: string; schedule: Schedule; dose_times: string[];
  instructions: string; is_high_alert: boolean; is_controlled: boolean; starts_at: string | null; ends_at: string | null;
};
export type Dose = {
  id: string; scheduled_for: string | null; outcome: DoseOutcome; acted_at: string; dose_given: string; reason: string;
  recorded_by_name: string; verified_by_name: string; corrects_id: string | null; corrected: boolean; created_at: string;
};
export type DoseInput = {
  outcome: DoseOutcome; seen_records: number; scheduled_for?: string | null; acted_at?: string | null; dose_given?: string; reason?: string;
  corrects_id?: string; second_nurse?: { username: string; password: string };
};
export type ChartRow = {
  order: Order; needs_second_nurse: boolean; records: Dose[]; record_count: number;
  slots: { scheduled_for: string; outcome: DoseOutcome | ""; is_due: boolean }[]; overdue: string[];
};
export type Chart = { date: string; now: string; orders: ChartRow[] };
export type DrugItem = { id: string; name: string; generic_name: string; is_high_alert: boolean; is_narcotic: boolean };

export type Handover = {
  id: string; ward_name: string; shift: string; summary: string; created_at: string; written_by_name: string; is_mine: boolean;
  items: { admission_id: string; patient_name: string; note: string }[]; hidden_count: number;
  acknowledgement: { note: string; created_at: string; recorded_by_name: string } | null;
};

const one = (id: string, path: string) => `admissions/${id}/${path}/`;
export const vitalsPath = (id: string) => `/api/v1/nursing/${one(id, "vitals")}`;
export const fetchWorklist = (wardId: string) => ward<Worklist>(`worklist/${wardId ? `?ward=${wardId}` : ""}`);
export const fetchNursingNotes = (id: string) => ward<Note[]>(one(id, "notes"));
export const addNursingNote = (id: string, body: NoteInput) => ward<Note>(one(id, "notes"), "POST", body);
export const fetchFluids = (id: string) => ward<FluidChart>(one(id, "fluids"));
export const addFluid = (id: string, body: FluidInput) => ward<FluidChart>(one(id, "fluids"), "POST", body);
export const fetchChart = (id: string, date: string) => ward<Chart>(`${one(id, "mar")}${date ? `?date=${date}` : ""}`);
export const addOrder = (id: string, body: OrderInput) => ward<Order>(one(id, "orders"), "POST", body);
export const stopOrder = (orderId: string, reason: string) => ward<Order>(`orders/${orderId}/stop/`, "POST", { reason });
export const recordDose = (orderId: string, body: DoseInput) => ward<Dose>(`orders/${orderId}/doses/`, "POST", body);
export const searchDrugs = (query: string) => ward<DrugItem[]>(`drug-items/?q=${encodeURIComponent(query)}`);
export const fetchHandovers = (wardId: string) => ward<Handover[]>(`handovers/${wardId ? `?ward=${wardId}` : ""}`);
export const writeHandover = (body: { ward_id: string; shift: string; summary: string; items: { admission_id: string; note: string }[] }) =>
  ward<Handover>("handovers/", "POST", body);
export const acknowledgeHandover = (id: string, note: string) => ward<Handover>(`handovers/${id}/acknowledge/`, "POST", { note });
