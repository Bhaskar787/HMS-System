import type { Me } from "./api";

export function hasPermission(user: Me | null, permission: string): boolean {
  return Boolean(user?.permissions.includes(permission));
}

export function isModuleEnabled(user: Me | null, moduleCode: string): boolean {
  return Boolean(user?.modules.some((module) => module.code === moduleCode && module.is_enabled));
}

/** ER staff read the board, the front desk only registers arrivals, administrators only configure. */
export function canOpenEmergency(user: Me | null): boolean {
  return isModuleEnabled(user, "emergency")
    && ["read", "register", "configure"].some((action) => hasPermission(user, `emergency.${action}`));
}

/** Ward staff read, the front desk admits, administrators configure and may let a patient leave with an open bill. */
export function canOpenInpatients(user: Me | null): boolean {
  return isModuleEnabled(user, "ipd")
    && ["read", "admit", "gate_pass", "clear_settlement", "configure"].some((action) => hasPermission(user, `ipd.${action}`));
}

export function canOpenNursing(user: Me | null): boolean {
  return isModuleEnabled(user, "ipd") && isModuleEnabled(user, "nursing") && hasPermission(user, "nursing.read");
}

/** Theatre staff read and book, administrators configure and search implants for a recall. */
export function canOpenTheatre(user: Me | null): boolean {
  return isModuleEnabled(user, "ot") && ["read", "book", "recall", "configure"].some((action) => hasPermission(user, `ot.${action}`));
}

export function canOpenIcu(user: Me | null): boolean {
  return isModuleEnabled(user, "ipd") && isModuleEnabled(user, "icu") && ["read", "configure"].some((action) => hasPermission(user, `icu.${action}`));
}

/** The bench enters and reviews, administrators keep the lists, doctors read the counts. */
export function canOpenMicrobiology(user: Me | null): boolean {
  return isModuleEnabled(user, "microbiology")
    && ["write", "approve", "configure", "antibiogram"].some((action) => hasPermission(user, `microbiology.${action}`));
}

export function canOpenClaims(user: Me | null): boolean {
  return isModuleEnabled(user, "claims")
    && ["read", "write", "approve", "configure"].some((action) => hasPermission(user, `claims.${action}`));
}

export function canOpenFinance(user: Me | null): boolean {
  return isModuleEnabled(user, "finance")
    && ["read", "write", "configure", "close_period", "approve_payout"].some((action) => hasPermission(user, `finance.${action}`));
}

export function canOpenReports(user: Me | null): boolean {
  return isModuleEnabled(user, "reports")
    && ["read", "export", "configure"].some((action) => hasPermission(user, `reports.${action}`));
}

export function canOpenRadiology(user: Me | null): boolean {
  return isModuleEnabled(user, "radiology")
    && ["read", "order", "perform", "approve", "configure"].some((action) => hasPermission(user, `radiology.${action}`));
}

export function canOpenBloodBank(user: Me | null): boolean {
  return isModuleEnabled(user, "blood_bank")
    && ["read", "request", "write", "approve", "transfuse", "configure"].some((action) => hasPermission(user, `blood_bank.${action}`));
}

export function canOpenHr(user: Me | null): boolean {
  return isModuleEnabled(user, "hr")
    && ["read", "write", "approve", "configure", "roster", "attendance_ingest", "payroll_run", "payroll_approve"].some((action) => hasPermission(user, `hr.${action}`));
}

export const SUPPORT_MODULES = ["cssd", "dietary", "housekeeping", "ambulance", "biomedical", "mrd", "feedback"] as const;

export function canOpenSupport(user: Me | null): boolean {
  return SUPPORT_MODULES.some((moduleCode) => isModuleEnabled(user, moduleCode) && hasPermission(user, `${moduleCode}.read`));
}

export function canOpenOutbox(user: Me | null): boolean {
  return isModuleEnabled(user, "outbox") && hasPermission(user, "outbox.read");
}

export function canOpenEdge(user: Me | null): boolean {
  return isModuleEnabled(user, "edge") && hasPermission(user, "edge.read");
}

export function canOpenFhir(user: Me | null): boolean {
  return isModuleEnabled(user, "fhir") && hasPermission(user, "fhir.read");
}

export function canOpenAiPilots(user: Me | null): boolean {
  return isModuleEnabled(user, "ai_pilots") && hasPermission(user, "ai_pilots.read");
}

export function canOpenPlatform(user: Me | null): boolean {
  return canOpenOutbox(user) || canOpenEdge(user) || canOpenFhir(user) || canOpenAiPilots(user);
}

function isOwnFacilityDoctor(user: Me | null): boolean {
  return Boolean(
    user
    && user.staff
    && user.staff.facility === user.facility
    && user.roles.some((role) => role.role === "Doctor" && role.facility === user.facility)
    && isModuleEnabled(user, "appointments")
  );
}

export function canAccessOwnPractitionerSetup(user: Me | null): boolean {
  return isOwnFacilityDoctor(user) && hasPermission(user, "appointments.manage_own_setup");
}

export function canViewOwnClinicSessions(user: Me | null): boolean {
  return isOwnFacilityDoctor(user) && hasPermission(user, "appointments.read");
}

export function hasFacilityPermission(user: Me | null, permission: string): boolean {
  return Boolean(user?.staff && user.staff.facility === user.facility && user.facility_permissions?.includes(permission));
}

export function canUseQueue(user: Me | null, permission: string): boolean {
  return hasStaffInFacility(user) && isModuleEnabled(user, "queue") &&
    Boolean(user?.queue_permissions?.includes(permission));
}

export function hasStaffInFacility(user: Me | null): boolean {
  return Boolean(user?.facility && user.staff?.facility === user.facility);
}

/** Select an assigned department only when no facility-wide role is active. */
export function defaultStaffDepartment(user: Me | null): string | null {
  if (!user?.facility || user.staff?.facility !== user.facility) return null;
  if (user.roles.some(role => role.facility === user.facility && !role.department)) return null;
  return user.roles.find(role => role.facility === user.facility && role.department)?.department ?? null;
}

/** Offer the department menu only when there is more than one scope to pick from. */
export function hasDepartmentChoice(user: Me | null): boolean {
  return (user?.operational_departments?.length ?? 0) + (user?.facility_wide_scope ? 1 : 0) > 1;
}

export function canManageFacilityScheduleLifecycle(user: Me | null): boolean {
  return isModuleEnabled(user, "appointments") &&
    hasFacilityPermission(user, "appointments.manage_schedule_lifecycle");
}

export function canManagePatientAccess(user: Me | null): boolean {
  return hasStaffInFacility(user) && isModuleEnabled(user, "registration") && (
    (hasPermission(user, "registration.read") && hasPermission(user, "registration.write")) ||
    (hasFacilityPermission(user, "registration.read") &&
      (hasFacilityPermission(user, "registration.grant_patient_access") ||
       hasFacilityPermission(user, "registration.revoke_patient_access")))
  );
}

/** Changes to authorization invalidate data loaded under the previous scope. */
export function authorizationScope(user: Me | null): string {
  if (!user) return "";
  return JSON.stringify([
    user.id, user.facility, user.staff?.staff_code, user.staff?.facility, user.staff?.department,
    user.is_superuser, user.must_change_password, user.permissions.slice().sort(),
    (user.facility_permissions ?? []).slice().sort(), (user.queue_permissions ?? []).slice().sort(),
    user.modules.map(m => [m.code, m.is_enabled]).sort(),
    user.roles.map(r => [r.role, r.facility, r.department, r.valid_from, r.valid_to]).sort(),
    user.administration?.department, (user.administration?.delegatable_roles ?? []).slice().sort(),
  ]);
}

export const labSections = [
  { key: "catalogue", title: "Catalogue", grants: ["catalog_read"] },
  { key: "orders", title: "Orders", grants: ["clinical_read", "worklist_read"] },
  { key: "collection", title: "Collection", grants: ["collect"] },
  { key: "receiving", title: "Receiving", grants: ["specimen_disposition"] },
  { key: "worklist", title: "Result worklist", grants: ["worklist_read"] },
  { key: "review", title: "Result review", grants: ["result_verify", "result_authorize"] },
  { key: "analyzer", title: "Analyzer inbox", grants: ["worklist_read"] },
  { key: "devices", title: "Analyzer devices", grants: [] },
  { key: "critical", title: "Critical communication", grants: ["critical_notify", "critical_ack"] },
  { key: "reports", title: "Reports", grants: ["report_internal_read", "report_prepare", "report_history"] },
] as const;

export function labGrant(user: Me | null, grant: string, facilityWide = false) {
  return hasStaffInFacility(user) && isModuleEnabled(user, "laboratory") &&
    Boolean((facilityWide ? user?.facility_permissions : user?.permissions)?.includes("laboratory." + grant));
}

export function analyzerGrant(user: Me | null, grant: "configure" | "approve_profile" | "review") {
  return hasStaffInFacility(user) && isModuleEnabled(user, "laboratory") &&
    isModuleEnabled(user, "analyzers") && hasPermission(user, "analyzers." + grant);
}

export function visibleLabSections(user: Me | null) {
  return labSections.filter(section => {
    if (section.key === "devices") return analyzerGrant(user, "configure") || analyzerGrant(user, "approve_profile");
    return section.grants.some(grant => labGrant(user, grant)) &&
      (section.key !== "analyzer" || analyzerGrant(user, "review"));
  });
}
