import type { Me } from "./api";

export function hasPermission(user: Me | null, permission: string): boolean {
  return Boolean(user?.permissions.includes(permission));
}

export function isModuleEnabled(user: Me | null, moduleCode: string): boolean {
  return Boolean(user?.modules.some((module) => module.code === moduleCode && module.is_enabled));
}

function isOwnFacilityDoctor(user: Me | null): boolean {
  return Boolean(
    user
    && user.staff
    && user.staff.facility === user.facility
    && user.roles.some((role) => role.role === "Doctor" && role.facility === user.facility
      && (!role.department || role.department === user.staff?.department))
    && isModuleEnabled(user, "appointments")
  );
}

export function canAccessOwnPractitionerSetup(user: Me | null): boolean {
  return isOwnFacilityDoctor(user) && hasPermission(user, "appointments.manage_own_setup");
}

export function canViewOwnClinicSessions(user: Me | null): boolean {
  return isOwnFacilityDoctor(user) && hasPermission(user, "appointments.read");
}
