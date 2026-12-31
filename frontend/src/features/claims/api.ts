import { api } from "../../shared/api/client";

const claims = <T>(path: string, method = "GET", body?: unknown) =>
  api<T>(`/api/v1/claims/${path}`, {
    method,
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });

export type ClaimsPayerOption = { id: string; code: string; name: string; kind: string; is_active: boolean };
export type InsuranceScheme = {
  id: string;
  payer_id: string;
  payer_name: string;
  code: string;
  name: string;
  scheme_type: "hib" | "ssf" | "corporate" | "other";
  annual_cap: string | null;
  copay_percent: string;
  waiting_period_days: number;
  requires_preauth: boolean;
  required_documents: string[];
  is_active: boolean;
};

export type EligibilityCheck = {
  id: string;
  checked_at: string;
  status: "eligible" | "ineligible" | "pending_verification";
  source: "manual" | "simulated_check";
  available_balance: string | null;
  notes: string;
  checked_by_name: string;
};

export type PatientPolicy = {
  id: string;
  patient_id: string;
  patient_name: string;
  patient_uhid: string;
  scheme_id: string;
  scheme_name: string;
  scheme_code: string;
  payer_name: string;
  policy_number: string;
  member_id: string;
  valid_from: string;
  valid_to: string;
  annual_limit_override: string | null;
  is_active: boolean;
  notes: string;
  cap_summary: { effective_cap: string | null; utilized_amount: string; remaining_cap: string | null };
  latest_eligibility: EligibilityCheck | null;
};

export type PreAuthorisation = {
  id: string;
  number: string;
  fiscal_year: string;
  patient_id: string;
  patient_name: string;
  patient_uhid: string;
  policy_id: string;
  policy_number: string;
  scheme_name: string;
  requested_amount: string;
  approved_amount: string | null;
  diagnosis_summary: string;
  procedure_summary: string;
  justification: string;
  status: "requested" | "approved" | "rejected" | "expired";
  reference_number: string;
  valid_until: string | null;
  decision_note: string;
  decided_at: string | null;
  created_at: string;
};

export type EligibleInvoice = {
  id: string;
  number: string;
  patient_id: string;
  patient_name: string;
  patient_uhid: string;
  total: string;
  credited: string;
  balance: string;
  finalised_at: string;
};

export type InsuranceClaim = {
  id: string;
  number: string;
  fiscal_year: string;
  patient_id: string;
  patient_name: string;
  patient_uhid: string;
  policy_id: string;
  policy_number: string;
  scheme_name: string;
  payer_id: string;
  payer_name: string;
  required_documents: string[];
  pre_authorisation_id: string | null;
  status: "draft" | "submitted" | "approved" | "partially_approved" | "rejected" | "appealed" | "settled";
  version: number;
  gross_amount: string;
  copay_amount: string;
  claimed_amount: string;
  approved_amount: string;
  disallowed_amount: string;
  remitted_amount: string;
  submitted_at: string | null;
  adjudicated_at: string | null;
  payer_reference: string;
  adjudication_note: string;
  created_at: string;
  lines: { id: string; invoice_id: string; invoice_number: string; description: string; gross_amount: string; copay_amount: string; claimed_amount: string }[];
  documents: { id: string; document_type: string; title: string; reference: string; notes: string; created_at: string }[];
  events: { id: string; event_type: string; note: string; amount: string | null; actor_name: string; created_at: string }[];
};

export type RemittanceAdvice = {
  id: string;
  advice_number: string;
  payer_id: string;
  payer_name: string;
  reference_number: string;
  received_date: string;
  gross_settled: string;
  disallowed_amount: string;
  tds_withheld: string;
  net_received: string;
  notes: string;
  allocations: {
    id: string;
    claim_id: string;
    claim_number: string;
    invoice_number: string;
    settled_amount: string;
    disallowed_amount: string;
    tds_withheld: string;
    net_amount: string;
    receipt_number: string;
  }[];
};

export type PayerAgeing = {
  as_of: string;
  totals: { "0_30": string; "31_60": string; "61_90": string; "90_plus": string; total: string };
  payers: {
    payer_id: string;
    payer_code: string;
    payer_name: string;
    payer_kind: string;
    claim_count: number;
    "0_30": string;
    "31_60": string;
    "61_90": string;
    "90_plus": string;
    total: string;
  }[];
};

export const fetchPayerOptions = () => claims<ClaimsPayerOption[]>("payers/");
export const fetchSchemes = () => claims<InsuranceScheme[]>("schemes/");
export const createScheme = (body: Record<string, unknown>) => claims<InsuranceScheme>("schemes/", "POST", body);

export const fetchPolicies = (patientId = "") => claims<PatientPolicy[]>(patientId ? `policies/?patient_id=${patientId}` : "policies/");
export const enrollPolicy = (body: Record<string, unknown>) => claims<PatientPolicy>("policies/", "POST", body);
export const runEligibilityCheck = (policyId: string, body: Record<string, unknown>) =>
  claims<EligibilityCheck>(`policies/${policyId}/eligibility/`, "POST", body);

export const fetchPreAuths = () => claims<PreAuthorisation[]>("preauths/");
export const requestPreAuth = (body: Record<string, unknown>) => claims<PreAuthorisation>("preauths/", "POST", body);
export const decidePreAuth = (id: string, body: Record<string, unknown>) =>
  claims<PreAuthorisation>(`preauths/${id}/decision/`, "POST", body);

export const fetchEligibleInvoices = (patientId = "") =>
  claims<EligibleInvoice[]>(patientId ? `eligible-invoices/?patient_id=${patientId}` : "eligible-invoices/");

export const fetchClaims = () => claims<InsuranceClaim[]>("claims/");
export const createClaim = (body: Record<string, unknown>) => claims<InsuranceClaim>("claims/", "POST", body);
export const addClaimDocument = (claimId: string, body: Record<string, unknown>) =>
  claims<unknown>(`claims/${claimId}/documents/`, "POST", body);
export const submitClaim = (claimId: string, note = "") =>
  claims<InsuranceClaim>(`claims/${claimId}/submit/`, "POST", { note });
export const adjudicateClaim = (claimId: string, body: Record<string, unknown>) =>
  claims<InsuranceClaim>(`claims/${claimId}/adjudicate/`, "POST", body);
export const appealClaim = (claimId: string, note: string) =>
  claims<InsuranceClaim>(`claims/${claimId}/appeal/`, "POST", { note });

export const fetchRemittances = () => claims<RemittanceAdvice[]>("remittances/");
export const recordRemittance = (body: Record<string, unknown>) => claims<RemittanceAdvice>("remittances/", "POST", body);
export const fetchAgeing = () => claims<PayerAgeing>("ageing/");
