import { api } from "../../shared/api/client";

function postJson<T>(path: string, body?: unknown): Promise<T> {
  return api<T>(path, {
    method: "POST",
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
}

function putJson<T>(path: string, body: unknown): Promise<T> {
  return api<T>(path, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export type BloodBankSettingsRecord = {
  min_haemoglobin_g_dl: string | null;
  min_weight_kg: string | null;
  min_donation_interval_days: number | null;
  crossmatch_validity_hours: number | null;
};

export type DonorScreeningRecord = {
  id: string;
  donor_id: string;
  screened_at: string;
  haemoglobin_g_dl: string;
  bp_systolic: number;
  bp_diastolic: number;
  weight_kg: string;
  questionnaire_passed: boolean;
  passed: boolean;
  deferred_reason: string;
  defer_until: string | null;
  screened_by_username: string;
};

export type BloodDonorRecord = {
  id: string;
  donor_code: string;
  full_name: string;
  phone: string;
  abo_group: "A" | "B" | "AB" | "O";
  rh_factor: "pos" | "neg";
  date_of_birth: string | null;
  age_years: number | null;
  deferral_status: "eligible" | "temporary" | "permanent";
  deferred_until: string | null;
  deferral_reason: string;
  last_donation_date: string | null;
  latest_screening: DonorScreeningRecord | null;
};

export type BloodComponentRecord = {
  id: string;
  donation_id: string;
  unit_number: string;
  tti_status: "pending" | "cleared" | "reactive";
  component_code: string;
  component_type: "whole_blood" | "prbc" | "ffp" | "platelets" | "cryo";
  abo_group: "A" | "B" | "AB" | "O";
  rh_factor: "pos" | "neg";
  volume_ml: number;
  expires_at: string;
  status: "quarantined" | "available" | "reserved" | "issued" | "transfused" | "discarded";
  discard_reason: string;
  discarded_at: string | null;
};

export type BloodDonationRecord = {
  id: string;
  unit_number: string;
  donor_id: string;
  donor_code: string;
  donor_name: string;
  screening_id: string;
  collection_date: string;
  volume_ml: number;
  abo_group: "A" | "B" | "AB" | "O";
  rh_factor: "pos" | "neg";
  hiv_status: string;
  hbv_status: string;
  hcv_status: string;
  syphilis_status: string;
  malaria_status: string;
  tti_status: "pending" | "cleared" | "reactive";
  tti_screened_at: string | null;
  components: BloodComponentRecord[];
};

export type CrossMatchRecord = {
  id: string;
  blood_request_id: string;
  component_id: string;
  component_code: string;
  major_compatible: boolean;
  minor_compatible: boolean;
  compatibility_result: "compatible" | "incompatible";
  tested_by_username: string;
  tested_at: string;
  expires_at: string;
  is_active: boolean;
};

export type TransfusionReactionRecord = {
  id: string;
  severity: "mild" | "moderate" | "severe" | "life_threatening";
  reaction_type: string;
  symptoms: string;
  action_taken: string;
  occurred_at: string;
  reported_by_username: string;
};

export type TransfusionRecord = {
  id: string;
  issue_id: string;
  started_at: string;
  ended_at: string | null;
  pre_vitals: Record<string, unknown>;
  during_vitals: Record<string, unknown>;
  post_vitals: Record<string, unknown>;
  status: "in_progress" | "completed" | "stopped_reaction";
  reactions: TransfusionReactionRecord[];
};

export type BloodIssueRecord = {
  id: string;
  issue_number: string;
  blood_request_id: string;
  component_id: string;
  component_code: string;
  component_type: string;
  crossmatch_id: string;
  issued_by_username: string;
  issued_to: string;
  issued_at: string;
  transfusion: TransfusionRecord | null;
};

export type BloodRequestRecord = {
  id: string;
  request_number: string;
  patient_id: string;
  patient_uhid: string;
  patient_name: string;
  component_type: "whole_blood" | "prbc" | "ffp" | "platelets" | "cryo";
  units_requested: number;
  units_issued: number;
  urgency: "routine" | "urgent" | "emergency";
  patient_abo: "A" | "B" | "AB" | "O";
  patient_rh: "pos" | "neg";
  indication: string;
  status: "pending" | "crossmatched" | "partially_issued" | "issued" | "cancelled";
  cancel_reason: string;
  created_at: string;
  crossmatches: CrossMatchRecord[];
  issues: BloodIssueRecord[];
};

export type ExpiryAlertItem = {
  id: string;
  component_code: string;
  component_type: string;
  abo_group: string;
  rh_factor: string;
  status: string;
  expires_at: string;
};

export type ExpiryAlerts = {
  expired: ExpiryAlertItem[];
  days_7: ExpiryAlertItem[];
  days_14: ExpiryAlertItem[];
  days_30: ExpiryAlertItem[];
};

export const fetchBbSettings = () => api<BloodBankSettingsRecord>("/api/v1/blood-bank/settings/");
export const saveBbSettings = (body: BloodBankSettingsRecord) => putJson<BloodBankSettingsRecord>("/api/v1/blood-bank/settings/", body);
export const fetchDonors = () => api<BloodDonorRecord[]>("/api/v1/blood-bank/donors/");
export const createDonor = (body: Record<string, unknown>) => postJson<BloodDonorRecord>("/api/v1/blood-bank/donors/", body);
export const recordDonorScreening = (donorId: string, body: Record<string, unknown>) =>
  postJson<DonorScreeningRecord>(`/api/v1/blood-bank/donors/${encodeURIComponent(donorId)}/screenings/`, body);
export const fetchDonations = () => api<BloodDonationRecord[]>("/api/v1/blood-bank/donations/");
export const collectDonation = (body: Record<string, unknown>) => postJson<BloodDonationRecord>("/api/v1/blood-bank/donations/", body);
export const recordTti = (donationId: string, body: Record<string, unknown>) =>
  postJson<BloodDonationRecord>(`/api/v1/blood-bank/donations/${encodeURIComponent(donationId)}/tti/`, body);
export const fetchComponents = (statusFilter = "") =>
  api<BloodComponentRecord[]>(`/api/v1/blood-bank/components/${statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : ""}`);
export const releaseComponent = (componentId: string) =>
  postJson<BloodComponentRecord>(`/api/v1/blood-bank/components/${encodeURIComponent(componentId)}/release/`);
export const discardComponent = (componentId: string, reason: string) =>
  postJson<BloodComponentRecord>(`/api/v1/blood-bank/components/${encodeURIComponent(componentId)}/discard/`, { reason });
export const fetchExpiryAlerts = () => api<ExpiryAlerts>("/api/v1/blood-bank/expiry-alerts/");
export const fetchBloodRequests = () => api<BloodRequestRecord[]>("/api/v1/blood-bank/requests/");
export const createBloodRequest = (body: Record<string, unknown>) => postJson<BloodRequestRecord>("/api/v1/blood-bank/requests/", body);
export const cancelBloodRequest = (requestId: string, reason: string) =>
  postJson<BloodRequestRecord>(`/api/v1/blood-bank/requests/${encodeURIComponent(requestId)}/cancel/`, { reason });
export const performCrossmatch = (requestId: string, body: Record<string, unknown>) =>
  postJson<CrossMatchRecord>(`/api/v1/blood-bank/requests/${encodeURIComponent(requestId)}/crossmatch/`, body);
export const issueBloodUnit = (requestId: string, body: Record<string, unknown>) =>
  postJson<BloodIssueRecord>(`/api/v1/blood-bank/requests/${encodeURIComponent(requestId)}/issue/`, body);
export const startTransfusion = (issueId: string, body: Record<string, unknown>) =>
  postJson<TransfusionRecord>(`/api/v1/blood-bank/issues/${encodeURIComponent(issueId)}/transfusion/start/`, body);
export const completeTransfusion = (transfusionId: string, body: Record<string, unknown>) =>
  postJson<TransfusionRecord>(`/api/v1/blood-bank/transfusions/${encodeURIComponent(transfusionId)}/complete/`, body);
export const reportReaction = (transfusionId: string, body: Record<string, unknown>) =>
  postJson<TransfusionReactionRecord>(`/api/v1/blood-bank/transfusions/${encodeURIComponent(transfusionId)}/reactions/`, body);
