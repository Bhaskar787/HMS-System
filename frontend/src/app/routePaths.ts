export const routes = {
  login: "/login",
  portal: "/portal",
  portalBooking: "/portal/book",
  portalAppointments: "/portal/appointments",
  walkIn: "/walk-in",
  myQueue: "/my-queue",
  visit: "/visits/:encounterId",
  boardScreen: "/board/:code",
  ticketStatus: "/t/:code",
  boards: "/administration/boards",
  home: "/",
  modules: "/administration/modules",
  matrix: "/administration/rbac",
  permissionHistory: "/administration/rbac/history",
  securityEvents: "/administration/rbac/security-events",
  staff: "/administration/assignments",
  staffCreate: "/administration/assignments/new",
  staffProfile: "/administration/assignments/:staffCode",
  doctors: "/administration/doctors",
  doctorSetupWorkflow: "/administration/doctors/:workflow",
  myClinicalSetup: "/my-clinical-setup",
  myClinicSessions: "/my-clinic-sessions",
  myClinicalSetupWorkflow: "/my-clinical-setup/:workflow",
  access: "/administration/access",
  patientAccess: "/patients/department-access",
  patientRegister: "/patients/register",
  patientDirectory: "/patients",
  patientSearch: "/patients/search",
  patientProfile: "/patients/:patientId",
  appointments: "/appointments",
  appointmentBook: "/appointments/book",
  stores: "/stores",
  changePassword: "/change-password",
  setupPassword: "/login/setup-password",
  legacySetupPassword: "/setup-password",
  facilities: "/system/facilities",
  unauthorized: "/unauthorized",
  notFound: "*",
} as const;

/** The staff page that sent someone to sign in, or home. Patient returns are plain strings and never match. */
export function staffReturnPath(state: unknown): string {
  const from = (state as { from?: { pathname?: string; search?: string; hash?: string } | string } | null)?.from;
  return typeof from === "object" && from?.pathname
    ? `${from.pathname}${from.search ?? ""}${from.hash ?? ""}` : routes.home;
}
