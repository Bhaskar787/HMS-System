import { canOpenAiPilots, canOpenBloodBank, canOpenClaims, canOpenEdge, canOpenEmergency, canOpenFhir, canOpenFinance, canOpenHr, canOpenInpatients, canOpenMicrobiology, canOpenNursing, canOpenOutbox, canOpenPlatform, canOpenRadiology, canOpenReports, canOpenSupport, canOpenTheatre, canOpenIcu, canUseQueue, canAccessOwnPractitionerSetup, canViewOwnClinicSessions, canManagePatientAccess, hasPermission, isModuleEnabled, visibleLabSections } from "../features/auth/access";
import type { Me } from "../features/auth/api";
import { routes } from "./routePaths";

export type WorkspaceShortcut = {
  title: string;
  description: string;
  to: string;
  icon: "patients" | "search" | "calendar" | "settings" | "shield";
  label: string;
};

export type NavigationItem = {
  label: string;
  to: string;
  icon: "home" | "patients" | "search" | "calendar" | "shield" | "settings";
  end?: boolean;
};

export type NavigationGroup = { title: string; items: NavigationItem[] };

export function canAccessAdminFeatures(user: Me | null): boolean {
  return isModuleEnabled(user, "admin")
    && (hasPermission(user, "admin.read") || hasPermission(user, "admin.write"));
}

/** A doctor at this facility with the queue module on: has a walk-in queue of their own. */
function hasOwnWalkInQueue(user: Me): boolean {
  return Boolean(user.staff)
    && user.roles.some((role) => role.role === "Doctor" && role.facility === user.facility)
    && canUseQueue(user, "emr.write");
}

export function dashboardShortcuts(user: Me | null): WorkspaceShortcut[] {
  if (!user) return [];
  const shortcuts: WorkspaceShortcut[] = [];
  const canReadRegistration = isModuleEnabled(user, "registration") && hasPermission(user, "registration.read");
  const canWriteRegistration = canReadRegistration && hasPermission(user, "registration.write");

  if (canWriteRegistration) shortcuts.push({ title: "Register a patient", description: "Create a patient record and receive a UHID.", to: routes.patientRegister, icon: "patients", label: "Patient access" });
  if (canReadRegistration) shortcuts.push({ title: "Patient directory", description: "Browse and filter registered patient records.", to: routes.patientDirectory, icon: "search", label: "Patient access" });
  if (isModuleEnabled(user, "appointments") && hasPermission(user, "appointments.read")) shortcuts.push({ title: "Appointments", description: "Review facility appointments and use the actions your access allows.", to: routes.appointments, icon: "calendar", label: "Scheduling" });
  if (canViewOwnClinicSessions(user)) shortcuts.push({ title: "My clinic sessions", description: "Review your weekly clinic hours and available slots.", to: routes.myClinicSessions, icon: "calendar", label: "Scheduling" });
  if (canUseQueue(user, "queue.read")) shortcuts.push({ title: "Walk-in tickets", description: "Issue walk-in tokens, check patients in and reprint tickets.", to: routes.walkIn, icon: "calendar", label: "Queue" });
  if (canUseQueue(user, "admin.write")) shortcuts.push({ title: "Waiting-hall boards", description: "Manage authorized department display boards.", to: routes.boards, icon: "settings", label: "Queue" });
  if (canOpenEmergency(user)) shortcuts.push({ title: "Emergency", description: "Register arrivals, triage and follow patients in the ER.", to: routes.emergency, icon: "patients", label: "Patient care" });
  if (canOpenInpatients(user)) shortcuts.push({ title: "Inpatients", description: "See the bed board, admit patients and follow them to discharge.", to: routes.inpatients, icon: "patients", label: "Patient care" });
  if (canOpenNursing(user)) shortcuts.push({ title: "Nursing", description: "Doses waiting, charts and shift handover for each ward.", to: routes.nursing, icon: "patients", label: "Patient care" });
  if (isModuleEnabled(user, "billing") && hasPermission(user, "billing.read")) shortcuts.push({ title: "Billing", description: "Bill patients, follow inpatient costs and correct invoices.", to: routes.billing, icon: "search", label: "Billing" });
  if (isModuleEnabled(user, "cashier") && hasPermission(user, "cashier.read")) shortcuts.push({ title: "Cashier", description: "Open your shift, take payments and deposits, and hand over the cash.", to: routes.cashier, icon: "settings", label: "Billing" });
  if (canOpenClaims(user)) shortcuts.push({ title: "Insurance claims", description: "HIB, SSF and corporate policies, pre-authorisations, claims and ageing.", to: routes.claims, icon: "shield", label: "Billing" });
  if (canOpenFinance(user)) shortcuts.push({ title: "Accounts & GL", description: "Journals, fiscal periods, bank reconciliation, statements and doctor payouts.", to: routes.finance, icon: "settings", label: "Finance" });
  if (canOpenReports(user)) shortcuts.push({ title: "Reports & HMIS", description: "Hospital census, collections, unbilled audit, diagnostics and DHIS2 exports.", to: routes.reports, icon: "calendar", label: "Governance" });
  if (canOpenTheatre(user)) shortcuts.push({ title: "Operating theatre", description: "Operation list, safety checklists, implants and recovery.", to: routes.theatre, icon: "patients", label: "Patient care" });
  if (canOpenIcu(user)) shortcuts.push({ title: "Intensive care", description: "Hourly charts, fluid balance and scores for ICU and HDU.", to: routes.icu, icon: "patients", label: "Patient care" });
  if (isModuleEnabled(user, "call_centre") && hasPermission(user, "call_centre.read")) shortcuts.push({ title: "Call centre", description: "Log calls, ring people back and book for callers.", to: routes.callCentre, icon: "calendar", label: "Patient access" });
  if (canOpenMicrobiology(user)) shortcuts.push({ title: "Microbiology & histopathology", description: "Cultures, tissue reports and antibiogram counts.", to: routes.microbiology, icon: "search", label: "Laboratory" });
  if (canOpenRadiology(user)) shortcuts.push({ title: "Radiology & imaging", description: "Imaging orders, modality worklist, dose logs, reports and PACS links.", to: routes.radiology, icon: "search", label: "Diagnostics" });
  if (canOpenBloodBank(user)) shortcuts.push({ title: "Blood bank", description: "Donor screening, TTI quarantine, crossmatch, issue and transfusion log.", to: routes.bloodBank, icon: "patients", label: "Diagnostics" });
  if (canOpenHr(user)) shortcuts.push({ title: "HR, rosters & payroll", description: "Council credentials, privileges, duty rosters, attendance and payroll.", to: routes.hr, icon: "shield", label: "Administration" });
  if (hasOwnWalkInQueue(user)) shortcuts.push({ title: "My walk-in queue", description: "Call your next walk-in patient, start and complete visits.", to: routes.myQueue, icon: "patients", label: "Queue" });

  if (isModuleEnabled(user, "admin") && hasPermission(user, "admin.write")) {
    shortcuts.push({ title: "Open staff directory", description: "Find staff and manage their facility role assignments.", to: routes.staff, icon: "shield", label: "Administration" });
    shortcuts.push({ title: "Doctor setup", description: "Complete practitioner registration and clinic schedules for this facility.", to: routes.doctors, icon: "calendar", label: "Clinical setup" });
  }
  if (canAccessOwnPractitionerSetup(user)) {
    shortcuts.push({ title: "My practitioner setup", description: "Maintain your own professional registration and clinic schedule.", to: routes.myClinicalSetup, icon: "calendar", label: "Clinical setup" });
  }
  if (isModuleEnabled(user, "pharmacy") && hasPermission(user, "pharmacy.write")) {
    shortcuts.push({ title: "Dispense medicines", description: "Find a prescription by UHID, check it and hand it over.", to: routes.pharmacy, icon: "search", label: "Pharmacy & supply" });
  }
  if (isModuleEnabled(user, "stores") && hasPermission(user, "stores.read")) {
    shortcuts.push({ title: "Stores & procurement", description: "Manage store stock batches, POs, GRNs, indents, and ledger.", to: routes.stores, icon: "settings", label: "Pharmacy & supply" });
  }
  if (canOpenSupport(user)) {
    shortcuts.push({ title: "Support services", description: "CSSD, dietary kitchen, housekeeping, ambulance, biomedical, MRD, and feedback.", to: routes.support, icon: "settings", label: "Support" });
  }

  if (isModuleEnabled(user, "admin") && hasPermission(user, "admin.read")) {
    shortcuts.push({ title: "Roles and permissions", description: "Review role grants and the access configured for this facility.", to: routes.matrix, icon: "shield", label: "Administration" });
  }
  if (canAccessAdminFeatures(user)) {
    shortcuts.push({ title: "Feature modules", description: "Review enabled modules and update them when your access allows.", to: routes.modules, icon: "settings", label: "Administration" });
  }
  if (canOpenOutbox(user)) {
    shortcuts.push({ title: "Outbox monitor", description: "Inspect transactional domain events, webhook subscriptions and dead-letter replays.", to: `${routes.platform}?tab=outbox`, icon: "settings", label: "Platform & AI" });
  }
  if (canOpenEdge(user)) {
    shortcuts.push({ title: "Edge & downtime sync", description: "Monitor edge nodes, render ZPL labels and reconcile offline back-entries.", to: `${routes.platform}?tab=edge`, icon: "settings", label: "Platform & AI" });
  }
  if (canOpenFhir(user)) {
    shortcuts.push({ title: "FHIR R4 explorer", description: "Inspect FHIR R4 CapabilityStatement and facility-scoped clinical bundles.", to: `${routes.platform}?tab=fhir`, icon: "search", label: "Platform & AI" });
  }
  if (canOpenAiPilots(user)) {
    shortcuts.push({ title: "Governed AI pilots", description: "Manage AI opt-in consent, run clinical/billing pilots and review draft outputs.", to: `${routes.platform}?tab=ai_pilots`, icon: "shield", label: "Platform & AI" });
  }
  if (user.is_superuser) shortcuts.push({ title: "Hospital facilities", description: "Manage facilities and choose the active system context.", to: routes.facilities, icon: "settings", label: "System" });
  return shortcuts;
}

export type HomeAction = { label: string; to: string };

/** The few things this person most likely came to do, most important first. The menu holds the rest. */
export function homeActions(user: Me | null): HomeAction[] {
  if (!user) return [];
  const can = (module: string, permission: string) => isModuleEnabled(user, module) && hasPermission(user, permission);
  const lab = visibleLabSections(user).length > 0 && { label: "Laboratory", to: "/laboratory" };
  const doctor = user.roles.some((role) => role.role === "Doctor" && role.facility === user.facility);
  const all: (HomeAction | false)[] = [
    hasOwnWalkInQueue(user) && { label: "Call next walk-in", to: routes.myQueue },
    can("admin", "admin.write") && { label: "Staff directory", to: routes.staff },
    can("admin", "admin.write") && { label: "Doctor setup", to: routes.doctors },
    can("registration", "registration.read") && can("registration", "registration.write") && { label: "Register patient", to: routes.patientRegister },
    can("appointments", "appointments.read") && can("appointments", "appointments.write") && { label: "Book appointment", to: routes.appointmentBook },
    canUseQueue(user, "queue.write") && { label: "Walk-in ticket", to: routes.walkIn },
    !doctor && lab,
    can("cashier", "cashier.write") && can("billing", "billing.read") && { label: "Bill a patient", to: routes.billing },
    can("cashier", "cashier.write") && { label: "Cashier shift", to: routes.cashier },
    canOpenClaims(user) && { label: "Insurance claims", to: routes.claims },
    canOpenFinance(user) && { label: "Accounts & GL", to: routes.finance },
    canOpenReports(user) && { label: "Reports & HMIS", to: routes.reports },
    can("registration", "registration.read") && { label: "Find patient", to: routes.patientDirectory },
    can("stores", "stores.read") && { label: "Stores & stock", to: routes.stores },
    doctor && lab,
    user.is_superuser && { label: "Hospital facilities", to: routes.facilities },
  ];
  return all.filter((item): item is HomeAction => Boolean(item)).slice(0, 4);
}

export function sidebarGroups(user: Me | null): NavigationGroup[] {
  if (!user) return [];
  const care: NavigationItem[] = [];
  const canReadRegistration = isModuleEnabled(user, "registration") && hasPermission(user, "registration.read");
  if (canReadRegistration && hasPermission(user, "registration.write")) care.push({ label: "Register patient", to: routes.patientRegister, icon: "patients" });
  if (canManagePatientAccess(user))
    care.push({ label: "Department access", to: routes.patientAccess, icon: "shield" });
  if (canReadRegistration) care.push({ label: "Patients", to: routes.patientDirectory, icon: "search", end: true });
  if (isModuleEnabled(user, "appointments") && hasPermission(user, "appointments.read")) care.push({ label: "Appointments", to: routes.appointments, icon: "calendar" });
  // A doctor calls patients from their own queue; tickets are printed at the front desk.
  if (hasOwnWalkInQueue(user)) care.unshift({ label: "My walk-in queue", to: routes.myQueue, icon: "patients" });
  if (canUseQueue(user, "queue.read") && (canUseQueue(user, "queue.write") || !hasOwnWalkInQueue(user)))
    care.push({ label: "Walk-in tickets", to: routes.walkIn, icon: "calendar" });
  if (isModuleEnabled(user, "call_centre") && hasPermission(user, "call_centre.read")) care.push({ label: "Call centre", to: routes.callCentre, icon: "calendar" });
  if (canOpenEmergency(user)) care.push({ label: "Emergency", to: routes.emergency, icon: "patients" });
  if (canOpenInpatients(user)) care.push({ label: "Inpatients", to: routes.inpatients, icon: "patients" });
  if (canOpenNursing(user)) care.push({ label: "Nursing", to: routes.nursing, icon: "patients" });
  if (canOpenTheatre(user)) care.push({ label: "Operating theatre", to: routes.theatre, icon: "patients" });
  if (canOpenIcu(user)) care.push({ label: "Intensive care", to: routes.icu, icon: "patients" });
  const own: NavigationItem[] = [];
  if (canViewOwnClinicSessions(user)) own.push({ label: "My clinic hours", to: routes.myClinicSessions, icon: "calendar" });
  if (canAccessOwnPractitionerSetup(user)) own.push({ label: "My practitioner setup", to: routes.myClinicalSetup, icon: "settings" });

  const administration: NavigationItem[] = [];
  if (canAccessAdminFeatures(user)) {
    administration.push({ label: "Feature modules", to: routes.modules, icon: "settings" });
    if (hasPermission(user, "admin.read")) administration.push({ label: "Roles & permissions", to: routes.matrix, icon: "shield" });
    if (hasPermission(user, "admin.write")) {
      administration.push({ label: "Staff directory", to: routes.staff, icon: "patients" });
      administration.push({ label: "Doctor setup", to: routes.doctors, icon: "calendar" });
      if (canUseQueue(user, "admin.write")) administration.push({ label: "Waiting-hall boards", to: routes.boards, icon: "settings" });
    }
  }


  const labs = visibleLabSections(user);
  const laboratory: NavigationItem[] = labs.length ? [{ label: "Laboratory", to: "/laboratory", icon: "settings", end: true }] : [];
  if (canOpenMicrobiology(user)) laboratory.push({ label: "Microbiology & tissue", to: routes.microbiology, icon: "search" });
  if (canOpenRadiology(user)) laboratory.push({ label: "Radiology & PACS", to: routes.radiology, icon: "search" });
  if (canOpenBloodBank(user)) laboratory.push({ label: "Blood bank", to: routes.bloodBank, icon: "patients" });
  if (canOpenHr(user)) administration.push({ label: "HR, rosters & payroll", to: routes.hr, icon: "shield" });
  const supply: NavigationItem[] = [];
  if (isModuleEnabled(user, "pharmacy") && hasPermission(user, "pharmacy.read")) supply.push({ label: "Pharmacy", to: routes.pharmacy, icon: "patients" });
  if (isModuleEnabled(user, "narcotics") && hasPermission(user, "narcotics.read")) supply.push({ label: "Controlled drugs", to: routes.narcotics, icon: "shield" });
  if (isModuleEnabled(user, "stores") && hasPermission(user, "stores.read")) {
    supply.push({ label: "Stores & stock", to: routes.stores, icon: "settings" });
  }
  const money: NavigationItem[] = [];
  if (isModuleEnabled(user, "billing") && hasPermission(user, "billing.read")) money.push({ label: "Billing", to: routes.billing, icon: "search" });
  if (isModuleEnabled(user, "cashier") && hasPermission(user, "cashier.read")) money.push({ label: "Cashier", to: routes.cashier, icon: "settings" });
  if (canOpenClaims(user)) money.push({ label: "Insurance claims", to: routes.claims, icon: "shield" });
  if (canOpenFinance(user)) money.push({ label: "Accounts & GL", to: routes.finance, icon: "settings" });
  const governance: NavigationItem[] = [];
  if (canOpenReports(user)) governance.push({ label: "Reports & HMIS", to: routes.reports, icon: "calendar" });
  const support: NavigationItem[] = canOpenSupport(user) ? [{ label: "Support services", to: routes.support, icon: "settings" }] : [];
  const groups: NavigationGroup[] = [
    { title: "", items: [
      { label: "Home", to: routes.home, icon: "home", end: true },
      ...(user.is_superuser ? [{ label: "My access", to: routes.access, icon: "shield" as const }] : []),
    ] },
    ...(care.length ? [{ title: "Patient care", items: care }] : []),
    ...(money.length ? [{ title: "Billing", items: money }] : []),
    ...(supply.length ? [{ title: "Pharmacy & supply", items: supply }] : []),
    ...(laboratory.length ? [{ title: "Laboratory", items: laboratory }] : []),
    ...(governance.length ? [{ title: "Reports", items: governance }] : []),
    ...(support.length ? [{ title: "Support", items: support }] : []),
    ...(own.length ? [{ title: "My setup", items: own }] : []),
    ...(administration.length ? [{ title: "Administration", items: administration }] : []),
    ...(canOpenPlatform(user) ? [{ title: "Platform & AI", items: [{ label: "Platform workspace", to: routes.platform, icon: "settings" as const }] }] : []),
    ...(user.is_superuser ? [{ title: "System", items: [{ label: "Hospital facilities", to: routes.facilities, icon: "settings" as const }] }] : []),
  ];
  return groups;
}

/** Pages each role opens most, in order. Anyone else gets the first pages of the default list they can open. */
const PHONE_TABS: Record<string, string[]> = {
  "Doctor": [routes.myQueue, routes.appointments, routes.patientDirectory],
  "Nurse": [routes.nursing, routes.inpatients, routes.emergency],
  "Front office": [routes.walkIn, routes.appointments, routes.patientDirectory],
  "Cashier / billing": [routes.cashier, routes.billing],
  "Insurance officer": [routes.claims, routes.billing],
  "Accounts manager": [routes.finance, routes.reports, routes.billing],
  "Lab technologist": ["/laboratory", routes.microbiology, routes.bloodBank],
  "Pathologist": ["/laboratory", routes.microbiology, routes.bloodBank],
  "Radiologist": [routes.radiology],
  "Pharmacist": [routes.pharmacy, routes.narcotics, routes.stores],
  "Storekeeper / purchase": [routes.stores],
};
const PHONE_DEFAULT = [routes.patientDirectory, routes.appointments, routes.emergency, routes.inpatients];
const PHONE_LABELS: Record<string, string> = {
  [routes.myQueue]: "My queue", [routes.walkIn]: "Walk-in", [routes.appointments]: "Bookings", [routes.narcotics]: "Controlled",
  [routes.stores]: "Stores", [routes.finance]: "Accounts", [routes.reports]: "Reports", [routes.claims]: "Claims",
  [routes.microbiology]: "Microbiology", [routes.radiology]: "Radiology", "/laboratory": "Laboratory",
};

/** Home and up to three pages for the bar at the bottom of phone screens. Only pages already in this person's menu. */
export function phoneTabs(user: Me | null): NavigationItem[] {
  const menu = sidebarGroups(user).flatMap((group) => group.items);
  // Someone with many roles, such as an administrator, has no single daily page: use the default list.
  const roles = [...new Set(user?.roles.map((role) => role.role) ?? [])];
  const wanted = [...(roles.length <= 2 ? roles.flatMap((role) => PHONE_TABS[role] ?? []) : []), ...PHONE_DEFAULT];
  const chosen = [...new Set(wanted)].flatMap((to) => menu.filter((item) => item.to === to)).slice(0, 3);
  return [...menu.filter((item) => item.to === routes.home), ...chosen].map((item) => ({ ...item, label: PHONE_LABELS[item.to] ?? item.label }));
}

/** Everything this person can open, for the Ctrl+K palette: described shortcuts first, then the rest of the menu. */
export function commandItems(user: Me | null): Pick<WorkspaceShortcut, "title" | "description" | "to" | "label">[] {
  const described = dashboardShortcuts(user);
  const known = new Set(described.map((item) => item.to));
  const menu = sidebarGroups(user).flatMap((group) => group.items
    .filter((item) => !known.has(item.to))
    .map((item) => ({ title: item.label, description: "", to: item.to, label: group.title || "Workspace" })));
  return [...described, ...menu];
}
