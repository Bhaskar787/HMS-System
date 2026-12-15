const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8001";

const ACCESS = "hms.access";
const REFRESH = "hms.refresh";
const FACILITY = "hms.facility";

export type ModuleFlag = {
  code: string;
  name: string;
  domain: string;
  phase: string;
  always_on: boolean;
  is_enabled: boolean;
};

export type RoleRow = {
  role: string;
  permissions: string[];
};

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

export type Me = {
  id: number;
  username: string;
  email: string;
  is_staff: boolean;
  is_superuser: boolean;
  must_change_password: boolean;
  staff: {
    staff_code: string;
    full_name: string;
    designation: string;
    facility: string;
    department: string | null;
  } | null;
  roles: {
    role: string;
    facility: string;
    department: string | null;
    valid_from: string;
    valid_to: string | null;
  }[];
  facility: string | null;
  permissions: string[];
  modules: ModuleFlag[];
};

export function getFacility(): string {
  return sessionStorage.getItem(FACILITY) ?? "A01";
}

export function setFacility(code: string) {
  sessionStorage.setItem(FACILITY, code);
}

export function isLoggedIn(): boolean {
  return Boolean(sessionStorage.getItem(ACCESS));
}

export function logout() {
  const refresh = sessionStorage.getItem(REFRESH);
  sessionStorage.removeItem(ACCESS);
  sessionStorage.removeItem(REFRESH);
  if (refresh) {
    void fetch(`${API_URL}/api/v1/auth/logout/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh }),
    });
  }
}

async function parseError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.join(" ");
    if (body.detail?.detail) return String(body.detail.detail);
  } catch {
    /* ignore */
  }
  return `HTTP ${response.status}`;
}

async function refreshAccess(): Promise<boolean> {
  const refresh = sessionStorage.getItem(REFRESH);
  if (!refresh) return false;
  const response = await fetch(`${API_URL}/api/v1/auth/refresh/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh }),
  });
  if (!response.ok) {
    sessionStorage.removeItem(ACCESS);
    sessionStorage.removeItem(REFRESH);
    return false;
  }
  const data = (await response.json()) as { access: string; refresh?: string };
  sessionStorage.setItem(ACCESS, data.access);
  if (data.refresh) sessionStorage.setItem(REFRESH, data.refresh);
  return true;
}

export async function api<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers);
  const token = sessionStorage.getItem(ACCESS);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  headers.set("X-Facility-Code", getFacility());
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (response.status === 401 && retry && (await refreshAccess())) {
    return api<T>(path, init, false);
  }
  if (!response.ok) throw new Error(await parseError(response));
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export async function login(username: string, password: string, facility: string) {
  setFacility(facility);
  const response = await fetch(`${API_URL}/api/v1/auth/login/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) throw new Error(await parseError(response));
  const data = (await response.json()) as { access: string; refresh: string };
  sessionStorage.setItem(ACCESS, data.access);
  sessionStorage.setItem(REFRESH, data.refresh);
}

export const fetchMe = () => api<Me>("/api/v1/auth/me/");
export const fetchModules = () => api<ModuleFlag[]>("/api/v1/modules/");
export const fetchMatrix = () => api<RoleRow[]>("/api/v1/rbac/matrix/");
export const fetchStaff = () => api<StaffChoice[]>("/api/v1/staff/");
export const fetchDepartments = () => api<DepartmentChoice[]>("/api/v1/departments/");
export const fetchAssignments = () => api<RoleAssignment[]>("/api/v1/role-assignments/");
export const fetchRoles = () => api<RoleName[]>("/api/v1/roles/");
export const fetchPermissionCodes = () => api<string[]>("/api/v1/permissions/");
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
  api<ModuleFlag>(`/api/v1/modules/${code}/`, {
    method: "PATCH",
    body: JSON.stringify({ is_enabled }),
  });

export type PatientRegistrationPayload = {
  name: string;
  sex: "M" | "F" | "O";
  dob: string;
  contacts?: { kind: "mobile" | "email"; value: string; is_primary: boolean }[];
  addresses?: { kind: "permanent" | "temporary"; street: string }[];
  consents?: { kind: "treatment_and_data"; text_version: string }[];
};

export const registerPatient = (data: PatientRegistrationPayload) =>
  api<{ id: string; uhid: string; registered_facility: string }>("/api/v1/patients/", {
    method: "POST",
    body: JSON.stringify(data),
  });
