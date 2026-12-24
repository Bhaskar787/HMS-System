import { api } from "../../shared/api/client";

export type ModuleFlag = {
  code: string;
  name: string;
  domain: string;
  phase: string;
  always_on: boolean;
  is_enabled: boolean;
};

export type RoleRow = { role: string; permissions: string[] };
export type StaffChoice = {
  staff_code: string;
  full_name: string;
  designation: string;
  department_id: number | null;
  user_id: number;
};
export type DepartmentChoice = { id: number; code: string; name: string };
export type RoleAssignment = {
  id: number;
  staff_code: string;
  staff_name: string;
  username: string;
  role: string;
  facility_code: string;
  department_code: string | null;
  valid_from: string;
  valid_to: string | null;
  revoked_at: string | null;
};
export type RoleName = { name: string };
export type RolePermissionChange = {
  role: string;
  changed_by: string;
  scope: string;
  permissions_before: string[];
  permissions_after: string[];
  changed_at: string;
};
export type SecurityEvent = {
  id: number;
  facility: string;
  actor: string | null;
  action: string;
  resource_type: string;
  resource_id: string;
  result: string;
  remote_addr: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
};
export type FacilityRow = { id: number; code: string; name: string; group_code: string; is_active: boolean };
export type StaffAccount = {
  staff_code: string; username: string; email: string; full_name: string; designation: string; phone: string;
  department: string | null; department_name: string | null; status: string; is_active: boolean; must_change_password: boolean;
  roles: { name: string; department: string | null; status: "active" | "scheduled" | "expired" | "revoked" }[];
};
export type DoctorSetup = {
  staff_code: string; full_name: string; designation: string; department_code: string | null; department_name: string | null;
  practitioner_id: number | null; specialty: string; council: string; registration_no: string; valid_until: string | null;
  active_schedule_count: number; upcoming_slot_count: number;
  setup_state: "registration_required" | "registration_expired" | "schedule_required" | "slots_pending" | "ready";
};
export type ClinicalSchedule = {
  id: number; staff_code: string; practitioner_name: string; department_code: string; department_name: string;
  weekday: number; weekday_name: string; start_time: string; end_time: string; slot_minutes: number;
  valid_from: string; valid_to: string | null; is_active: boolean; upcoming_slot_count: number;
  next_slot_date: string | null; next_slot_time: string | null;
  session_type: "appointment" | "walk_in"; room: string;
  walk_in_cutoff_minutes: number | null; walk_in_capacity: number | null;
};

export const fetchModules = () => api<ModuleFlag[]>("/api/v1/modules/");
export const fetchMatrix = () => api<RoleRow[]>("/api/v1/rbac/matrix/");
export const fetchStaff = () => api<StaffChoice[]>("/api/v1/staff/");
export const fetchDepartments = () => api<DepartmentChoice[]>("/api/v1/departments/");
export const createDepartment = (data: { code: string; name: string; is_clinical: boolean }) => api<DepartmentChoice>("/api/v1/departments/create/", { method: "POST", body: JSON.stringify(data) });
const setupScopeQuery = (scope: "facility" | "self") => scope === "self" ? "?scope=self" : "";
export const fetchDoctorSetup = (scope: "facility" | "self" = "facility") => api<DoctorSetup[]>(`/api/v1/clinical-setup/practitioners/${setupScopeQuery(scope)}`);
export const registerPractitioner = (data: { staff_code?: string; council: string; registration_no: string; specialty: string; valid_until?: string | null }, scope: "facility" | "self" = "facility") => api<DoctorSetup>(`/api/v1/clinical-setup/practitioners/${setupScopeQuery(scope)}`, { method: "POST", body: JSON.stringify(data) });
export const fetchClinicalSchedules = (scope: "facility" | "self" = "facility") => api<ClinicalSchedule[]>(`/api/v1/clinical-setup/schedules/${setupScopeQuery(scope)}`);
export const createClinicalSchedule = (data: { staff_code?: string; department_code?: string; weekday: number; start_time: string; end_time: string; slot_minutes: number; valid_from: string; valid_to?: string | null; session_type?: "appointment" | "walk_in"; room?: string; walk_in_cutoff_minutes?: number }, scope: "facility" | "self" = "facility") => api<ClinicalSchedule & { slots_created: number; already_existed: boolean }>(`/api/v1/clinical-setup/schedules/${setupScopeQuery(scope)}`, { method: "POST", body: JSON.stringify(data) });export const fetchAssignments = () => api<RoleAssignment[]>("/api/v1/role-assignments/");
export const fetchRoles = () => api<RoleName[]>("/api/v1/roles/");
export const fetchPermissionCodes = () => api<string[]>("/api/v1/permissions/");
export const fetchRolePermissionChanges = () => api<RolePermissionChange[]>("/api/v1/role-permission-changes/");
export const fetchSecurityEvents = () => api<SecurityEvent[]>("/api/v1/security-events/");
export const fetchFacilities = () => api<FacilityRow[]>("/api/v1/facilities/");
export const createFacility = (data: Pick<FacilityRow, "code" | "name" | "group_code">) => api<FacilityRow>("/api/v1/facilities/", { method: "POST", body: JSON.stringify(data) });
export const fetchStaffAccounts = () => api<StaffAccount[]>("/api/v1/staff/accounts/");
export const createStaffAccount = (data: { staff_code: string; username: string; email: string; full_name: string; designation: string; phone?: string; department: string; role: string }) => api<{ staff_code: string; username: string; setup_token: string; expires_in: number }>("/api/v1/staff/accounts/", { method: "POST", body: JSON.stringify(data) });
export const resendStaffSetupLink = (staffCode: string) => api<{ staff_code: string; username: string; setup_token: string; expires_in: number }>(`/api/v1/staff/accounts/${encodeURIComponent(staffCode)}/setup-link/`, { method: "POST" });
export const createStaffPasswordResetLink = (staffCode: string) => api<{ staff_code: string; username: string; setup_token: string; expires_in: number }>(`/api/v1/staff/accounts/${encodeURIComponent(staffCode)}/password-reset-link/`, { method: "POST" });
export const setStaffAccountActive = (staffCode: string, is_active: boolean) => api<{ staff_code: string; is_active: boolean; status: string }>(`/api/v1/staff/accounts/${encodeURIComponent(staffCode)}/status/`, { method: "PATCH", body: JSON.stringify({ is_active }) });
export const updateStaffProfile = (staffCode: string, data: Partial<Pick<StaffAccount, "full_name" | "email" | "phone" | "designation">>) => api<Pick<StaffAccount, "staff_code" | "username" | "email" | "full_name" | "designation" | "phone" | "department" | "department_name" | "status" | "is_active">>(`/api/v1/staff/accounts/${encodeURIComponent(staffCode)}/`, { method: "PATCH", body: JSON.stringify(data) });
export const assignRole = (data: {
  staff_code: string;
  role: string;
  department?: string;
  valid_from?: string;
  valid_to?: string | null;
}) => api<RoleAssignment>("/api/v1/role-assignments/create/", { method: "POST", body: JSON.stringify(data) });
export const revokeRole = (id: number) => api<void>(`/api/v1/role-assignments/${id}/`, { method: "DELETE" });
export const saveRolePermissions = (role: string, permissions: string[]) =>
  api<RoleRow>(`/api/v1/roles/${encodeURIComponent(role)}/permissions/`, {
    method: "PUT",
    body: JSON.stringify({ permissions }),
  });
export const toggleModule = (code: string, is_enabled: boolean) =>
  api<ModuleFlag>(`/api/v1/modules/${code}/`, { method: "PATCH", body: JSON.stringify({ is_enabled }) });
