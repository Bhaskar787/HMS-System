import type { Vitals, VitalsInput } from "../emr/api";
import { send, type AdmissionRow } from "../ipd/api";
import type { Fluid, FluidInput } from "../nursing/api";

/* Intensive care API (backend: apps/icu, all under /api/v1/icu/). Patients are ordinary admissions. */

const icu = <T>(path: string, method?: string, body?: unknown) => send<T>(`icu/${path}`, method, body);

export type UnitKind = "icu" | "hdu";
export type Unit = { id: string; ward_id: string; ward_name: string; kind: UnitKind; started_at: string };
export type Setup = { units: Unit[]; wards: { id: string; name: string }[] };

export type VentilatorField = "fio2" | "peep" | "tidal_volume" | "set_rate" | "pressure_support" | "peak_pressure";
export type GcsField = "gcs_eye" | "gcs_verbal" | "gcs_motor";
export type SofaPart = "respiration" | "coagulation" | "liver" | "cardiovascular" | "nervous_system" | "kidney";
type Row = { id: string; at: string; note: string; corrects_id: string | null; corrected: boolean; created_at: string; recorded_by_name: string };
export type Entry = Row & Record<VentilatorField | GcsField, number | null> & {
  vitals_id: number | null; ventilator_mode: string; verbal_not_testable: boolean; gcs_total: number | null;
};
export type Sofa = Row & Record<SofaPart, number | null> & { total: number | null };
export type IcuPatient = AdmissionRow & {
  unit_kind: UnitKind; in_unit_since: string; last_vitals_at: string | null; missing_hours: number;
  ventilation: Entry | null; gcs: Entry | null; sofa: Sofa | null;
};
export type Hour = { hour: string; in_unit: boolean; is_missing: boolean; vitals: Vitals[]; entries: Entry[]; intake: number; output: number };
export type Flowsheet = {
  admission: AdmissionRow; date: string; now: string; missing_in_stay: number; hours: Hour[]; fluids: Fluid[]; sofa: Sofa[];
  periods: { ward: string; kind: UnitKind; started_at: string; ended_at: string | null }[];
  day_total: { intake: number; output: number; balance: number };
};
export type EntryInput = Partial<Record<VentilatorField | GcsField, number | null>> & {
  at?: string | null; vitals?: VitalsInput | null; ventilator_mode?: string; verbal_not_testable?: boolean; note?: string; corrects_id?: string;
};
export type SofaInput = Partial<Record<SofaPart, number | null>> & { at?: string | null; note?: string; corrects_id?: string };

export const fetchSetup = () => icu<Setup>("setup/");
export const addUnit = (wardId: string, kind: UnitKind) => icu<Unit>("units/", "POST", { ward_id: wardId, kind });
export const changeUnit = (id: string, kind: UnitKind) => icu<Unit>(`units/${id}/`, "PATCH", { kind });
export const endUnit = (id: string) => icu(`units/${id}/`, "DELETE");
export const fetchPatients = () => icu<IcuPatient[]>("patients/");

const one = (id: string, path: string) => `admissions/${id}/${path}/`;
export const fetchFlowsheet = (id: string, date: string) => icu<Flowsheet>(`${one(id, "flowsheet")}${date ? `?date=${date}` : ""}`);
export const addEntry = (id: string, body: EntryInput) => icu<Entry>(one(id, "entries"), "POST", body);
export const addFluid = (id: string, body: FluidInput) => icu<Fluid>(one(id, "fluids"), "POST", body);
export const addSofa = (id: string, body: SofaInput) => icu<Sofa>(one(id, "sofa"), "POST", body);
