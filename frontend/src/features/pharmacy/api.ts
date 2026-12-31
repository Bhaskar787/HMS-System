import { api } from "../../shared/api/client";

const PHARMACY = "/api/v1/pharmacy/";
const NARCOTICS = "/api/v1/narcotics/";

function post<T>(path: string, body: unknown): Promise<T> {
  return api<T>(path, { method: "POST", body: JSON.stringify(body) });
}
function query(params: Record<string, string>): string {
  const filled = Object.entries(params).filter(([, value]) => value);
  return filled.length ? `?${new URLSearchParams(filled)}` : "";
}

export type SafetyCheck = { status: "recorded" | "none_known" | "not_recorded" | "configured" | "not_configured" | "partial"; message: string };
export type SafetyChecks = { allergies: SafetyCheck; interactions: SafetyCheck; paediatric_dose: SafetyCheck };
export type PatientSummary = { uhid: string; name: string; sex: string; age_years: number | null; dob_is_estimated: boolean };
export type PrescriptionState = "waiting" | "open" | "completed" | "closed" | "cancelled" | "expired";
export type PrescriptionSummary = {
  id: number; issued_at: string; state: PrescriptionState; patient: PatientSummary; prescriber: string;
  medicines: string[]; has_controlled: boolean;
};
export type PrescriptionLine = {
  id: number; drug_name: string; strength: string; form: string; dose: string; route: string; frequency: string;
  duration_days: number; instructions: string; controlled: boolean; prescribed: string; remaining: string;
  valid_until: string; expired: boolean;
};
export type DispensedLine = {
  id: string; prescription_item_id: number; item_name: string; issue_unit: string; is_narcotic: boolean; batch_no: string;
  expiry_date: string | null; quantity: string; pack_excess: string; returned: string; unit_price: string | null; charge_status: "pending" | "billed" | "cancelled";
  substitution_reason: string; batch_override_reason: string; controlled_mismatch_reason: string;
  returns: {
    number: string; quantity: string; is_resaleable: boolean; reason: string; created_at: string;
    credit_note_number?: string | null; credit_note_total?: string | null;
    refund_amount?: string | null; refund_status?: string | null;
  }[];
};
export type DispenseRecord = {
  id: string; number: string; store_code: string; created_at: string; dispensed_by: string; witness: string | null;
  overrides: { kind: string; message: string; reason: string }[]; lines: DispensedLine[];
};
export type AllergyRecord = { id: string; none_known: boolean; substance: string; reaction: string; severity: string; created_by: string | null; created_at: string };
export type PrescriptionDetail = PrescriptionSummary & {
  advice: string; cancel_reason: string; close_reason: string; prescriber_registration: string;
  allergies: AllergyRecord[]; checks: SafetyChecks; lines: PrescriptionLine[]; dispenses: DispenseRecord[];
};
export type PharmacyStore = { id: string; code: string; name: string };
export type CatalogueBatch = { batch_id: string; batch_no: string; expiry_date: string | null; mrp: string; qty_on_hand: string };
export type CatalogueItem = {
  id: string; sku: string; name: string; generic_name: string; issue_unit: string; is_narcotic: boolean;
  is_high_alert: boolean; is_lasa: boolean; batches: CatalogueBatch[];
};
export type DispenseLineInput = {
  prescription_item_id: number; item_id: string; quantity: string; prescribed_units_each: string; batch_id: string | null;
  dose_amount: string | null; is_substitution: boolean; substitution_reason?: string; batch_override_reason?: string; controlled_mismatch_reason?: string;
};
export type SafetyAlert = { key: string; kind: string; prescription_item_id: number; title: string; message: string };
export type CheckResult = {
  alerts: SafetyAlert[]; checks: SafetyChecks; needs_witness: boolean;
  lines: {
    prescription_item_id: number; short_by: string; needs_substitution_reason: boolean; needs_batch_reason: boolean;
    needs_mismatch_reason: boolean; notices: string[];
    allocation: { batch_id: string; batch_no: string; quantity: string; expiry_date: string | null; unit_price: string | null }[];
  }[];
};
export type WitnessCredentials = { username: string; password: string };
export type ExpiryAlert = {
  store_code: string; item_id: string; sku: string; item_name: string; issue_unit: string; batch_id: string; batch_no: string;
  expiry_date: string; qty_on_hand: string; days_left: number; bucket: "expired" | "30" | "60" | "90";
};
export type PatientAllergies = { patient: PatientSummary; check: SafetyCheck; allergies: AllergyRecord[] };
export type SafetyRules = {
  checks: Pick<SafetyChecks, "interactions" | "paediatric_dose">;
  groups: { id: string; group_name: string; substance: string }[];
  interactions: { id: string; substance_a: string; substance_b: string; message: string; source: string }[];
  dose_limits: { id: string; substance: string; under_age_years: number; unit: string; per_kg: boolean; max_single_dose: string | null; max_daily_dose: string | null; source: string }[];
};
export type RuleKind = "groups" | "interactions" | "dose-limits";
export type ControlledCount = {
  id: string; counted_on: string; created_at: string; book_balance: string; counted_quantity: string; difference: string;
  discrepancy_note: string; counted_by: string; witness: string;
};
export type ControlledBalance = {
  store_id: string; store_code: string; store_name: string; item_id: string; sku: string; item_name: string; issue_unit: string;
  balance: string; counted_today: boolean; last_count: ControlledCount | null;
};
export type RegisterPage = {
  entries: {
    id: string; sequence: number; created_at: string; entry_type: string; batch_no: string; quantity: string; qty_delta: string; balance_after: string;
    reference: string; reason: string; patient: string | null; prescriber: string; recorded_by: string | null; witness: string | null;
  }[];
  batches: { id: string; batch_no: string; qty_on_hand: string }[];
  counts: ControlledCount[];
};

export const fetchPharmacyStores = () => api<PharmacyStore[]>(`${PHARMACY}stores/`);
export const fetchPrescriptions = (params: { uhid: string; state: string; days: string }) =>
  api<PrescriptionSummary[]>(`${PHARMACY}prescriptions/${query(params)}`);
export const fetchPrescription = (id: number) => api<PrescriptionDetail>(`${PHARMACY}prescriptions/${id}/`);
export const searchCatalogue = (store_id: string, q: string) => api<CatalogueItem[]>(`${PHARMACY}catalogue/${query({ store_id, q })}`);
export const checkDispense = (id: number, body: { store_id: string; lines: DispenseLineInput[] }) =>
  post<CheckResult>(`${PHARMACY}prescriptions/${id}/check/`, body);
export const dispense = (id: number, body: {
  store_id: string; request_id: string; lines: DispenseLineInput[]; overrides: { key: string; reason: string }[]; witness: WitnessCredentials | null;
}) => post<PrescriptionDetail>(`${PHARMACY}prescriptions/${id}/dispense/`, body);
export const closePrescription = (id: number, reason: string) => post<PrescriptionDetail>(`${PHARMACY}prescriptions/${id}/close/`, { reason });
export const returnLine = (lineId: string, body: {
  request_id: string; quantity: string; is_resaleable: boolean; dispense_again: boolean; reason: string; witness: WitnessCredentials | null;
}) => post<PrescriptionDetail>(`${PHARMACY}dispense-lines/${lineId}/returns/`, body);
export const fetchExpiryAlerts = () => api<ExpiryAlert[]>(`${PHARMACY}expiry-alerts/`);
export const fetchAllergies = (uhid: string) => api<PatientAllergies>(`${PHARMACY}allergies/${query({ uhid })}`);
export const recordAllergy = (body: { uhid: string; none_known: boolean; substance?: string; reaction?: string; severity?: string }) =>
  post<PatientAllergies>(`${PHARMACY}allergies/`, body);
export const retireAllergy = (id: string, reason: string) => post<PatientAllergies>(`${PHARMACY}allergies/${id}/retire/`, { reason });
export const fetchSafetyRules = () => api<SafetyRules>(`${PHARMACY}safety-rules/`);
export const addSafetyRule = (kind: RuleKind, body: Record<string, unknown>) => post<unknown>(`${PHARMACY}safety-rules/${kind}/`, body);
export const retireSafetyRule = (kind: RuleKind, id: string, reason: string) => post<void>(`${PHARMACY}safety-rules/${kind}/${id}/retire/`, { reason });

export const fetchControlledBalances = () => api<ControlledBalance[]>(`${NARCOTICS}balances/`);
export const fetchRegister = (store_id: string, item_id: string) => api<RegisterPage>(`${NARCOTICS}register/${query({ store_id, item_id })}`);
export const recordCount = (body: { store_id: string; item_id: string; counted_quantity: string; note: string; witness: WitnessCredentials }) =>
  post<ControlledCount>(`${NARCOTICS}counts/`, body);
export const adjustControlled = (body: { store_id: string; item_id: string; batch_id: string; qty_delta: string; reason: string; witness: WitnessCredentials }) =>
  post<{ id: string }>(`${NARCOTICS}adjustments/`, body);
