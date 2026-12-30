import { api, facilityApi } from "../../shared/api/client";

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
  can_manage?: boolean; lifecycle_actions?: ("suspend" | "reactivate" | "depart")[]; staff_code: string; username: string; email: string; full_name: string; designation: string; phone: string;
  department: string | null; department_name: string | null; status: string; is_active: boolean; must_change_password: boolean;
  account_state?: string; delivery_status?: string | null; delivery_id?: string | null; delivery_purpose?: string | null;
  resend_available_at?: string | null;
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
  lifecycle_actions?: ("deactivate" | "restore")[];
  session_type: "appointment" | "walk_in"; room: string;
  walk_in_cutoff_minutes: number | null; walk_in_capacity: number | null;
};

export const fetchModules = () => api<ModuleFlag[]>("/api/v1/modules/");
export const fetchMatrix = () => api<RoleRow[]>("/api/v1/rbac/matrix/");
export const fetchStaff = () => api<StaffChoice[]>("/api/v1/staff/");
export const fetchDepartments = () => api<DepartmentChoice[]>("/api/v1/departments/");
export const fetchClinicalDepartments = (scope: "facility" | "self") =>
  api<DepartmentChoice[]>(`/api/v1/clinical-setup/departments/${setupScopeQuery(scope)}`);
export const createDepartment = (data: { code: string; name: string; is_clinical: boolean }) => api<DepartmentChoice>("/api/v1/departments/create/", { method: "POST", body: JSON.stringify(data) });
const setupScopeQuery = (scope: "facility" | "self") => scope === "self" ? "?scope=self" : "";
export const fetchDoctorSetup = (scope: "facility" | "self" = "facility") => api<DoctorSetup[]>(`/api/v1/clinical-setup/practitioners/${setupScopeQuery(scope)}`);
export const registerPractitioner = (data: { staff_code?: string; council: string; registration_no: string; specialty: string; valid_until?: string | null }, scope: "facility" | "self" = "facility") => api<DoctorSetup>(`/api/v1/clinical-setup/practitioners/${setupScopeQuery(scope)}`, { method: "POST", body: JSON.stringify(data) });
export const fetchClinicalSchedules = (scope: "facility" | "self" = "facility") => api<ClinicalSchedule[]>(`/api/v1/clinical-setup/schedules/${setupScopeQuery(scope)}`);
export const fetchMyClinicalSessions = () => api<ClinicalSchedule[]>("/api/v1/clinical-setup/my-sessions/");
export const createClinicalSchedule = (data: { staff_code?: string; department_code?: string; weekday: number; start_time: string; end_time: string; slot_minutes: number; valid_from: string; valid_to?: string | null; session_type?: "appointment" | "walk_in"; room?: string; walk_in_cutoff_minutes?: number }, scope: "facility" | "self" = "facility") => api<ClinicalSchedule & { slots_created: number; already_existed: boolean }>(`/api/v1/clinical-setup/schedules/${setupScopeQuery(scope)}`, { method: "POST", body: JSON.stringify(data) });
export const fetchAssignments = () => api<RoleAssignment[]>("/api/v1/role-assignments/");
export const fetchRoles = () => api<RoleName[]>("/api/v1/roles/");
export const fetchPermissionCodes = () => api<string[]>("/api/v1/permissions/");
export const fetchRolePermissionChanges = () => api<RolePermissionChange[]>("/api/v1/role-permission-changes/");
export const fetchSecurityEvents = () => api<SecurityEvent[]>("/api/v1/security-events/");
export const fetchFacilities = () => api<FacilityRow[]>("/api/v1/facilities/");
export const createFacility = (data: Pick<FacilityRow, "code" | "name" | "group_code">) => api<FacilityRow>("/api/v1/facilities/", { method: "POST", body: JSON.stringify(data) });
export const fetchStaffAccounts = () => api<StaffAccount[]>("/api/v1/staff/accounts/");
export type StaffDelivery = { staff_code: string; username: string; delivery_id: string; delivery_status: string };
export const createStaffAccount = (data: { staff_code: string; username: string; email: string; email_confirmed: boolean; full_name: string; designation: string; phone?: string; department: string; role: string }) => api<StaffDelivery>("/api/v1/staff/accounts/", { method: "POST", body: JSON.stringify(data) });
export const resendStaffSetupLink = (staffCode: string) => api<StaffDelivery>(`/api/v1/staff/accounts/${encodeURIComponent(staffCode)}/setup-link/`, { method: "POST", body: JSON.stringify({ email_confirmed: true }) });
export const createStaffPasswordResetLink = (staffCode: string) => api<StaffDelivery>(`/api/v1/staff/accounts/${encodeURIComponent(staffCode)}/password-reset-link/`, { method: "POST", body: JSON.stringify({ email_confirmed: true, identity_verified: true }) });
export const revokeStaffSessions = (staffCode: string) => api<void>(`/api/v1/staff/accounts/${encodeURIComponent(staffCode)}/revoke-sessions/`, { method: "POST" });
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

export type LifecycleTarget = {
  kind: "facility" | "department" | "staff" | "schedule" | "slot";
  id: string | number;
  action: "deactivate" | "restore" | "suspend" | "reactivate" | "depart" | "block" | "unblock";
  label: string;
};
export type LifecyclePreview = { dependencies: string[]; blockers: string[]; confirmation: string | null;
  practitioner?: string; department?: string; current_state?: string; proposed_state?: string };
function lifecyclePath(target: LifecycleTarget) {
  const id = encodeURIComponent(String(target.id));
  const root = target.kind === "facility" ? `facilities/${id}` :
    target.kind === "department" ? `departments/${id}` :
    target.kind === "schedule" ? `scheduling/schedules/${id}` :
    target.kind === "slot" ? `scheduling/slots/${id}` : `staff/accounts/${id}`;
  return `/api/v1/${root}/lifecycle/${target.action}/`;
}
export const previewLifecycle = (target: LifecycleTarget, facilityWide = false) =>
  (facilityWide ? facilityApi : api)<LifecyclePreview>(lifecyclePath(target));
export const applyLifecycle = (target: LifecycleTarget, confirmation: string, reason: string, password: string, facilityWide = false) =>
  (facilityWide ? facilityApi : api)<{ id: number; state: string }>(lifecyclePath(target), { method: "POST",
    body: JSON.stringify({ confirmation, reason, password, confirmed: true }) });
export const fetchLifecycleDepartments = () =>
  api<{ id: number; code: string; name: string; is_active: boolean }[]>("/api/v1/departments/?include_inactive=true");

export type ManagedSlot = { id: number; schedule_id: number; practitioner_name: string; start_at: string;
  end_at: string; is_blocked: boolean; available: boolean; lifecycle_actions: ("block" | "unblock")[] };
export const fetchManagedSlots = (schedule: number, offset = 0, facilityWide = false) =>
  (facilityWide ? facilityApi : api)<{ count: number; results: ManagedSlot[] }>(`/api/v1/scheduling/schedules/${schedule}/slots/?offset=${offset}`);
