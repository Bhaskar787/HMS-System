import { api } from "../../shared/api/client";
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
  permissions: string[];
  modules: ModuleFlag[];
};

export const fetchMe = () => api<Me>("/api/v1/auth/me/");
export const setupPassword = (token: string, password: string) => api<void>("/api/v1/auth/password/setup/", { method: "POST", body: JSON.stringify({ token, password }) });
export const changePassword = (current_password: string, new_password: string) => api<void>("/api/v1/auth/password/change/", { method: "POST", body: JSON.stringify({ current_password, new_password }) });
