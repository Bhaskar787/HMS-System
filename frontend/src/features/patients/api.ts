import { api } from "../../shared/api/client";

export type PatientRegistrationPayload = {
  name: string;
  name_local?: string;
  sex: "M" | "F" | "O" | "U";
  dob: string;
  dob_is_estimated?: boolean;
  category?: number | null;
  contacts?: { kind: "mobile" | "email" | "landline"; value: string; belongs_to?: "self" | "guardian" | "other"; is_primary: boolean }[];
  addresses?: { kind: "permanent" | "temporary"; province?: number | null; district?: number | null; local_level?: number | null; ward_no?: number | null; street?: string; is_current?: boolean }[];
  relationships?: { name: string; phone?: string; relation: string; is_guardian?: boolean; is_emergency_contact?: boolean; related_uhid?: string }[];
  identifiers?: { kind: string; value: string; issuer?: string }[];
  consents?: { kind: "treatment_and_data"; text_version: string }[];
};

export type PatientSearchResult = {
  id: string;
  uhid: string;
  name: string;
  name_local: string;
  sex: "M" | "F" | "O" | "U";
  dob: string | null;
  status: string;
};

export type PatientSearchResponse = { count: number; next: string | null; previous: string | null; page: number; page_size: number; results: PatientSearchResult[] };
export type PatientDirectoryPatient = PatientSearchResult & {
  registered_at: string;
  primary_contact: string | null;
};
export type PatientDirectoryResponse = Omit<PatientSearchResponse, "results"> & { results: PatientDirectoryPatient[] };
export type PatientDirectoryFilters = {
  search?: string;
  uhid?: string;
  gender?: PatientSearchResult["sex"];
  date_from?: string;
  date_to?: string;
  ordering?: "name" | "-name" | "uhid" | "-uhid" | "registration_date" | "-registration_date" | "date_of_birth" | "-date_of_birth";
  page?: number;
  page_size?: number;
};
export type RegistrationOptions = {
  categories: { id: number; code: string; name: string }[];
  provinces: { id: number; name: string; name_local: string }[];
  districts: { id: number; name: string; name_local: string; province_id: number }[];
  local_levels: { id: number; name: string; name_local: string; kind: string; district_id: number }[];
};
export type PatientDetail = PatientSearchResult & {
  registered_facility: string; dob_is_estimated: boolean; category: string | null; category_id: number | null;
  contacts: { id: number; kind: string; value: string; belongs_to: string; is_primary: boolean; is_verified: boolean; is_current: boolean }[];
  identifiers: { id: number; kind: string; issuer: string; value_last4: string; is_active: boolean }[];
  addresses: { kind: string; province_id: number | null; district_id: number | null; local_level_id: number | null; ward_no: number | null; street: string; is_current: boolean }[];
  relationships: { name: string; phone: string; relation: string; is_guardian: boolean; is_emergency_contact: boolean; related_uhid: string | null }[];
};

export const registerPatient = (data: PatientRegistrationPayload) =>
  api<{ id: string; uhid: string; registered_facility: string }>("/api/v1/patients/", {
    method: "POST",
    body: JSON.stringify(data),
  });

export const searchPatients = (query: string, page = 1, pageSize = 20) =>
  api<PatientSearchResponse>(`/api/v1/patients/search/?q=${encodeURIComponent(query)}&page=${page}&page_size=${pageSize}`);

export function buildPatientDirectoryQuery(filters: PatientDirectoryFilters = {}): string {
  const params = new URLSearchParams();
  for (const key of ["search", "uhid", "gender", "date_from", "date_to", "ordering", "page", "page_size"] as const) {
    const value = filters[key];
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return params.toString();
}

export const fetchPatientDirectory = (filters: PatientDirectoryFilters = {}) => {
  const query = buildPatientDirectoryQuery(filters);
  return api<PatientDirectoryResponse>(`/api/v1/patients/${query ? `?${query}` : ""}`);
};

export const fetchPatientRegistrationOptions = () => api<RegistrationOptions>("/api/v1/patients/registration-options/");
export const fetchPatient = (id: string) => api<PatientDetail>(`/api/v1/patients/${encodeURIComponent(id)}/`);
export const updatePatient = (id: string, data: Partial<Pick<PatientRegistrationPayload, "name" | "name_local" | "sex" | "dob_is_estimated" | "category">> & { dob?: string | null }) =>
  api<PatientDetail>(`/api/v1/patients/${encodeURIComponent(id)}/`, { method: "PATCH", body: JSON.stringify(data) });

export type CorrectionChanges = Record<string, unknown>;
export type CorrectionPreview = { patient_uhid: string; values: Record<string, { previous: unknown; proposed: unknown }>; confirmation: string | null; blockers: string[]; dependencies: string[] };
export type CorrectionHistory = { version: number; fields: string[]; changes: Record<string, unknown>; reason: string; actor: string; created_at: string; outcome: string };
export const previewCorrection = (id: string, changes: CorrectionChanges, reason: string) =>
  api<CorrectionPreview>(`/api/v1/patients/${encodeURIComponent(id)}/correction-preview/`, { method: "POST", body: JSON.stringify({ changes, reason }) });
export const applyCorrection = (id: string, changes: CorrectionChanges, reason: string, confirmation?: string, password?: string) =>
  api<PatientDetail>(`/api/v1/patients/${encodeURIComponent(id)}/`, { method: "PATCH", body: JSON.stringify({ changes, reason, confirmation, password }) });
export const fetchCorrectionHistory = (id: string) =>
  api<CorrectionHistory[]>(`/api/v1/patients/${encodeURIComponent(id)}/corrections/`);
