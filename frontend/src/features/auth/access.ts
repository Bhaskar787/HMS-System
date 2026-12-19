import type { Me } from "./api";

export function hasPermission(user: Me | null, permission: string): boolean {
  return Boolean(user?.permissions.includes(permission));
}

export function isModuleEnabled(user: Me | null, moduleCode: string): boolean {
  return Boolean(user?.modules.some((module) => module.code === moduleCode && module.is_enabled));
}

export function canAccessOwnPractitionerSetup(user: Me | null): boolean {
  return Boolean(
    user
    && user.staff
    && user.roles.some((role) => role.role === "Doctor" && role.facility === user.facility)
    && isModuleEnabled(user, "appointments")
    && hasPermission(user, "emr.write"),
  );
}
