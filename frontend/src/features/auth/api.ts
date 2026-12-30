import { api, publicApi } from "../../shared/api/client";
import type { ModuleFlag } from "../administration/api";

export { getFacility, isLoggedIn, login, logout, setFacility } from "../../shared/api/client";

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
  facility_name?: string | null;
  administration?: { department: string | null; delegatable_roles: string[] } | null;
  permissions: string[];
  facility_permissions?: string[];
  queue_permissions?: string[];
  facility_wide_scope?: boolean;
  operational_departments?: { code: string; name: string }[];
  modules: ModuleFlag[];
};

export const fetchMe = () => api<Me>("/api/v1/auth/me/");
export type StaffSetupSession = { access: string; refresh: string; facility: string };
export const setupPassword = (token: string, password: string) => publicApi<StaffSetupSession>(
  "/api/v1/auth/password/setup/", { method: "POST", body: JSON.stringify({ token, password, sign_in: true }) });
export const changePassword = (current_password: string, new_password: string) => api<void>("/api/v1/auth/password/change/", { method: "POST", body: JSON.stringify({ current_password, new_password }) });
