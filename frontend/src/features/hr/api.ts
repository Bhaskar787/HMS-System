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

function patchJson<T>(path: string, body: unknown): Promise<T> {
  return api<T>(path, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export type HrStaffSummary = {
  id: number;
  staff_code: string;
  full_name: string;
  designation: string;
  department_id: number | null;
  status: string;
};

export type DepartmentOption = { id: number; code: string; name: string };

export type CredentialRecord = {
  id: string;
  staff_id: number;
  staff_code: string;
  staff_name: string;
  council: "NMC" | "NNC" | "NHPC" | "NPC" | "other";
  council_name: string;
  registration_number: string;
  issued_date: string;
  expiry_date: string | null;
  verification_status: "pending" | "verified" | "rejected" | "expired";
  verified_by_username: string | null;
  verified_at: string | null;
  notes: string;
};

export type CredentialAlertItem = {
  id: string;
  staff_id: number;
  staff_code: string;
  full_name: string;
  council: string;
  registration_number: string;
  expiry_date: string;
  verification_status: string;
};

export type CredentialExpiryAlerts = {
  expired: CredentialAlertItem[];
  days_30: CredentialAlertItem[];
  days_60: CredentialAlertItem[];
  days_90: CredentialAlertItem[];
};

export type ClinicalPrivilegeRecord = {
  id: string;
  staff_id: number;
  staff_code: string;
  staff_name: string;
  privilege_code: string;
  scope: string;
  granted_by_username: string;
  valid_from: string;
  valid_to: string | null;
  status: "active" | "revoked";
  revoked_at: string | null;
  revoke_reason: string;
};

export type ShiftTemplateRecord = {
  id: string;
  code: string;
  name: string;
  start_time: string;
  end_time: string;
  is_active: boolean;
};

export type DutyRosterRecord = {
  id: string;
  staff_id: number;
  staff_code: string;
  staff_name: string;
  department_id: number;
  department_code: string;
  department_name: string;
  shift_id: string;
  shift_code: string;
  shift_name: string;
  start_time: string;
  end_time: string;
  roster_date: string;
  on_call: boolean;
  status: "scheduled" | "cancelled";
  notes: string;
};

export type AttendanceLogRecord = {
  id: string;
  staff_id: number;
  staff_code: string;
  staff_name: string;
  biometric_id: string;
  punch_at: string;
  direction: "in" | "out";
  source_device: string;
  idempotency_key: string;
};

export type PayrollConfigRecord = {
  currency: string;
  ssf_base: "basic" | "gross";
  ssf_employee_percent: string;
  ssf_employer_percent: string;
  tax_brackets: { up_to: string | null; rate_percent: string }[];
  allowance_components: { code: string; name: string }[];
};

export type PayStructureRecord = {
  id: string;
  staff_id: number;
  staff_code: string;
  staff_name: string;
  effective_from: string;
  basic_salary: string;
  allowances: Record<string, string>;
  deductions: Record<string, string>;
  is_active: boolean;
};

export type PayslipRecord = {
  id: string;
  staff_id: number;
  staff_code: string;
  staff_name: string;
  basic_salary: string;
  allowances_breakdown: Record<string, string>;
  allowances_total: string;
  gross_pay: string;
  ssf_employee: string;
  ssf_employer: string;
  income_tax: string;
  other_deductions: string;
  total_deductions: string;
  net_pay: string;
};

export type PayRunRecord = {
  id: string;
  run_number: string;
  period_year: number;
  period_month: number;
  status: "draft" | "calculated" | "approved" | "finalised";
  total_gross: string;
  total_deductions: string;
  total_net: string;
  calculated_at: string | null;
  approved_at: string | null;
  finalised_at: string | null;
  payslips: PayslipRecord[];
};

export type StaffClearanceRecord = {
  id: string;
  staff_id: number;
  staff_code: string;
  staff_name: string;
  status: "in_progress" | "cleared";
  privileges_revoked: boolean;
  handover_completed: boolean;
  assets_returned: boolean;
  accounts_settled: boolean;
  notes: string;
  active_privilege_count: number;
  initiated_at: string;
  cleared_at: string | null;
};

export const fetchHrStaff = () => api<HrStaffSummary[]>("/api/v1/hr/staff/");
export const fetchHrDepartments = () => api<DepartmentOption[]>("/api/v1/departments/");
export const fetchCredentials = () => api<CredentialRecord[]>("/api/v1/hr/credentials/");
export const createCredential = (body: Record<string, unknown>) => postJson<CredentialRecord>("/api/v1/hr/credentials/", body);
export const verifyCredential = (id: string, verification_status: string, notes = "") =>
  postJson<CredentialRecord>(`/api/v1/hr/credentials/${encodeURIComponent(id)}/verify/`, { verification_status, notes });
export const fetchCredentialAlerts = () => api<CredentialExpiryAlerts>("/api/v1/hr/credentials/alerts/");

export const fetchPrivileges = () => api<ClinicalPrivilegeRecord[]>("/api/v1/hr/privileges/");
export const grantPrivilege = (body: Record<string, unknown>) => postJson<ClinicalPrivilegeRecord>("/api/v1/hr/privileges/", body);
export const revokePrivilege = (id: string, reason: string) =>
  postJson<ClinicalPrivilegeRecord>(`/api/v1/hr/privileges/${encodeURIComponent(id)}/revoke/`, { reason });

export const fetchShiftTemplates = () => api<ShiftTemplateRecord[]>("/api/v1/hr/shifts/");
export const createShiftTemplate = (body: Record<string, unknown>) => postJson<ShiftTemplateRecord>("/api/v1/hr/shifts/", body);
export const fetchDutyRosters = () => api<DutyRosterRecord[]>("/api/v1/hr/rosters/");
export const assignDutyRoster = (body: Record<string, unknown>) => postJson<DutyRosterRecord>("/api/v1/hr/rosters/", body);
export const cancelDutyRoster = (id: string) => postJson<DutyRosterRecord>(`/api/v1/hr/rosters/${encodeURIComponent(id)}/cancel/`);
export const fetchAttendanceLogs = () => api<AttendanceLogRecord[]>("/api/v1/hr/attendance/");
export const ingestAttendance = (body: Record<string, unknown>) => postJson<AttendanceLogRecord>("/api/v1/hr/attendance/", body);

export const fetchPayrollConfig = () => api<PayrollConfigRecord>("/api/v1/hr/payroll/config/");
export const savePayrollConfig = (body: PayrollConfigRecord) => putJson<PayrollConfigRecord>("/api/v1/hr/payroll/config/", body);
export const fetchPayStructures = () => api<PayStructureRecord[]>("/api/v1/hr/payroll/structures/");
export const savePayStructure = (body: Record<string, unknown>) => postJson<PayStructureRecord>("/api/v1/hr/payroll/structures/", body);
export const fetchPayRuns = () => api<PayRunRecord[]>("/api/v1/hr/payroll/runs/");
export const createPayRun = (body: { period_year: number; period_month: number }) => postJson<PayRunRecord>("/api/v1/hr/payroll/runs/", body);
export const calculatePayRun = (id: string) => postJson<PayRunRecord>(`/api/v1/hr/payroll/runs/${encodeURIComponent(id)}/calculate/`);
export const approvePayRun = (id: string) => postJson<PayRunRecord>(`/api/v1/hr/payroll/runs/${encodeURIComponent(id)}/approve/`);
export const finalisePayRun = (id: string) => postJson<PayRunRecord>(`/api/v1/hr/payroll/runs/${encodeURIComponent(id)}/finalise/`);

export const fetchClearances = () => api<StaffClearanceRecord[]>("/api/v1/hr/clearances/");
export const initiateClearance = (body: { staff_id: number; notes?: string }) => postJson<StaffClearanceRecord>("/api/v1/hr/clearances/", body);
export const updateClearance = (id: string, body: Partial<Pick<StaffClearanceRecord, "privileges_revoked" | "handover_completed" | "assets_returned" | "accounts_settled" | "notes">>) =>
  patchJson<StaffClearanceRecord>(`/api/v1/hr/clearances/${encodeURIComponent(id)}/`, body);
export const completeClearance = (id: string) => postJson<StaffClearanceRecord>(`/api/v1/hr/clearances/${encodeURIComponent(id)}/complete/`);
