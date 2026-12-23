import { api } from "../../shared/api/client";

export type AccessRequest = { id: string; patient_id: string; department_id: number; purpose: string; requested_expires_at: string; expires_at: string; status: string; requester_id: number; created_at: string; decided_by_id: number | null; decided_at: string | null; decision_reason: string };
export type AccessGrant = { id: string; patient_id: string; department_id: number; purpose: string; issued_at: string; expires_at: string; closure: string; closed_at: string | null; issued_by_id: number; closed_by_id: number | null; closure_reason: string };
export type DepartmentChoice = { id: number; code: string; name: string };
export type AccessPreview = { dependencies: string[]; blockers: string[]; confirmation: string | null };
export type AccessInput = { patient: string; department: number; purpose: string; expires_at: string };
const base = "/api/v1/patient-access";
const post = <T>(path: string, data: object) => api<T>(base + path, { method: "POST", body: JSON.stringify(data) });
export type AccessPage<T> = { results: T[]; count: number; next: string | null; previous: string | null };
export const accessRequests = (page = 1) => api<AccessPage<AccessRequest>>(base + "/requests/?page=" + page);
export const accessGrants = (page = 1) => api<AccessPage<AccessGrant>>(base + "/grants/?page=" + page);
export const accessDepartments = () => api<DepartmentChoice[]>(base + "/departments/");
export const previewAccess = (path: string, data: object) => post<AccessPreview>(path, data);
export const applyAccess = (path: string, data: object) => post<unknown>(path, data);

export const purposes = [
  { value: "care_coordination", label: "Care coordination" },
  { value: "registration_referral", label: "Registration referral" },
  { value: "continuing_care", label: "Continuing care" },
];
export const decisions = [
  { value: "appropriate_access", label: "Appropriate access" },
  { value: "insufficient_basis", label: "Insufficient basis" },
  { value: "incorrect_department", label: "Incorrect department" },
  { value: "security_concern", label: "Security concern" },
];
export const revocations = [
  { value: "care_complete", label: "Care complete" },
  { value: "incorrect_access", label: "Incorrect access" },
  { value: "security_concern", label: "Security concern" },
  { value: "department_change", label: "Department change" },
];
