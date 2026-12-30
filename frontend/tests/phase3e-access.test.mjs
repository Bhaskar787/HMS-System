import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const frontendRoot = new URL("../src/", import.meta.url);
const accessUrl = new URL("features/auth/access.ts", frontendRoot);
const workspaceUrl = new URL("app/workspaceAccess.ts", frontendRoot);
const facilityContextUrl = new URL("features/auth/facilityContext.ts", frontendRoot);

async function compile(source, replacements = []) {
  let text = await readFile(source, "utf8");
  for (const [from, to] of replacements) text = text.replace(from, to);
  const compiled = ts.transpileModule(text, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
}

async function loadAccess() {
  return compile(accessUrl);
}

async function loadWorkspaceAccess() {
  const access = await loadAccess();
  globalThis.__phase3eAccess = access;
  return compile(workspaceUrl, [
    ['import { canOpenEmergency, canOpenInpatients, canOpenNursing, canOpenTheatre, canOpenIcu, canUseQueue, canAccessOwnPractitionerSetup, canViewOwnClinicSessions, canManagePatientAccess, hasPermission, isModuleEnabled, visibleLabSections } from "../features/auth/access";', "const { canOpenEmergency, canOpenInpatients, canOpenNursing, canOpenTheatre, canOpenIcu, canUseQueue, canAccessOwnPractitionerSetup, canViewOwnClinicSessions, canManagePatientAccess, hasPermission, isModuleEnabled, visibleLabSections } = globalThis.__phase3eAccess;"],
    ['import { routes } from "./routePaths";', `const routes = ${JSON.stringify({
      home: "/", patientAccess: "/patients/department-access", patientRegister: "/patients/register", patientDirectory: "/patients", patientSearch: "/patients/search", appointments: "/appointments",
      staff: "/administration/assignments", doctors: "/administration/doctors", myClinicalSetup: "/my-clinical-setup", myClinicSessions: "/my-clinic-sessions",
      matrix: "/administration/rbac", modules: "/administration/modules", facilities: "/system/facilities", access: "/administration/access",
    })};`],
  ]);
}

function user({ permissions = [], modules = [], staff = null, roles = [], facility = null, is_superuser = false } = {}) {
  return { username: "staff1", permissions, modules: modules.map((code) => ({ code, is_enabled: true })), staff, roles, facility, is_superuser };
}

test("limited registration and appointment access only shows routes users can open", async () => {
  const { dashboardShortcuts, sidebarGroups } = await loadWorkspaceAccess();
  const deskUser = user({ permissions: ["registration.read", "registration.write", "appointments.write"], modules: ["registration", "appointments"],
    facility: "A01", staff: { facility: "A01", department: "MED" } });
  const cards = dashboardShortcuts(deskUser);
  assert.deepEqual(cards.map(({ to }) => to), ["/patients/register", "/patients"]);
  const nav = sidebarGroups(deskUser).flatMap((group) => group.items.map(({ to }) => to));
  assert.deepEqual(nav, ["/", "/patients/register", "/patients/department-access", "/patients"]);

  const readOnlyAppointments = user({ permissions: ["appointments.read"], modules: ["appointments"] });
  assert.deepEqual(dashboardShortcuts(readOnlyAppointments).map(({ to }) => to), ["/appointments"]);
  assert.deepEqual(sidebarGroups(readOnlyAppointments).flatMap((group) => group.items.map(({ to }) => to)), ["/", "/appointments"]);
});

test("disabled modules hide their cards and sidebar links even when grants remain", async () => {
  const { dashboardShortcuts, sidebarGroups } = await loadWorkspaceAccess();
  const account = user({ permissions: ["registration.read", "registration.write", "appointments.read"], modules: ["admin"] });
  assert.deepEqual(dashboardShortcuts(account).map(({ to }) => to), []);
  assert.deepEqual(sidebarGroups(account).flatMap((group) => group.items.map(({ to }) => to)), ["/"]);
});

test("My access is available only to system superusers", async () => {
  const { sidebarGroups } = await loadWorkspaceAccess();
  const staffAdmin = user({ permissions: ["admin.read", "admin.write"], modules: ["admin"] });
  const root = { ...staffAdmin, is_superuser: true };
  const links = (account) => sidebarGroups(account).flatMap((group) => group.items.map(({ to }) => to));
  assert.ok(!links(staffAdmin).includes("/administration/access"));
  assert.ok(links(root).includes("/administration/access"));
  const router = await readFile(new URL("../src/app/router.tsx", import.meta.url), "utf8");
  assert.match(router, /path: routes\.access, element: <AdministrationPage/);
});

test("admin links distinguish read from write and do not imply permission inheritance", async () => {
  const { dashboardShortcuts, sidebarGroups } = await loadWorkspaceAccess();
  const writeOnly = user({ permissions: ["admin.write"], modules: ["admin"] });
  const writeCards = dashboardShortcuts(writeOnly).map(({ to }) => to);
  assert.deepEqual(writeCards, ["/administration/assignments", "/administration/doctors", "/administration/modules"]);
  const writeNav = sidebarGroups(writeOnly).flatMap((group) => group.items.map(({ to }) => to));
  assert.ok(writeNav.includes("/administration/assignments"));
  assert.ok(writeNav.includes("/administration/modules"));
  assert.ok(!writeNav.includes("/administration/rbac"));

  const readOnly = user({ permissions: ["admin.read"], modules: ["admin"] });
  const readLinks = dashboardShortcuts(readOnly).map(({ to }) => to);
  assert.deepEqual(readLinks, ["/administration/rbac", "/administration/modules"]);
  assert.ok(!sidebarGroups(readOnly).flatMap((group) => group.items).some(({ to }) => to === "/administration/assignments"));
});

test("home offers each role a few tasks it may really do", async () => {
  const { homeActions } = await loadWorkspaceAccess();
  const labels = (account) => homeActions(account).map(({ label }) => label);
  assert.deepEqual(labels(null), []);
  assert.deepEqual(labels(user({ permissions: ["registration.read", "registration.write", "appointments.read", "appointments.write"],
    modules: ["registration", "appointments"] })), ["Register patient", "Book appointment", "Find patient"]);
  assert.deepEqual(labels(user({ permissions: ["registration.read", "registration.write"], modules: ["appointments"] })), [], "module off");
  assert.deepEqual(labels(user({ permissions: ["appointments.read"], modules: ["appointments"] })), [], "looking is not a task");
  const busy = user({ permissions: ["registration.read", "registration.write", "appointments.read", "appointments.write",
    "admin.write", "stores.read"], modules: ["registration", "appointments", "admin", "stores"] });
  assert.equal(homeActions(busy).length, 4);
});

test("clinical setup and system facility links use the available server context", async () => {
  const { dashboardShortcuts, sidebarGroups } = await loadWorkspaceAccess();
  const doctor = user({
    staff: { staff_code: "DOC-1", facility: "A01" }, facility: "A01", roles: [{ role: "Doctor", facility: "A01" }],
    permissions: ["appointments.manage_own_setup"], modules: ["appointments"],
  });
  assert.ok(dashboardShortcuts(doctor).some(({ to }) => to === "/my-clinical-setup"));
  assert.ok(sidebarGroups(doctor).flatMap((group) => group.items).some(({ to }) => to === "/my-clinical-setup"));
  const viewer = { ...doctor, permissions: ["appointments.read"] };
  const viewerLinks = sidebarGroups(viewer).flatMap((group) => group.items.map(({ to }) => to));
  assert.ok(viewerLinks.includes("/my-clinic-sessions"));
  assert.ok(!viewerLinks.includes("/my-clinical-setup"));

  const root = user({ is_superuser: true });
  assert.deepEqual(dashboardShortcuts(root).map(({ to }) => to), ["/system/facilities"]);
  assert.ok(sidebarGroups(root).flatMap((group) => group.items).some(({ to }) => to === "/system/facilities"));
});

test("facility context switch refreshes permissions and rolls back an invalid selection", async () => {
  const { switchFacilityContext } = await compile(facilityContextUrl);
  const root = { is_superuser: true, facility: "A01", permissions: ["admin.write"] };
  const selected = { facility: "B02", permissions: ["appointments.read"], modules: [{ code: "appointments", is_enabled: true }] };
  const calls = [];
  const deps = {
    requestedFacility: " b02 ", currentFacility: "A01", currentUser: root,
    fetchProfile: async () => selected,
    persistFacility: (value) => calls.push(["persist", value]),
    setFacility: (value) => calls.push(["facility", value]),
    setUser: (value) => calls.push(["user", value]),
    setStatus: (value) => calls.push(["status", value]),
  };
  await switchFacilityContext(deps);
  assert.ok(calls.some(([type, value]) => type === "user" && value === selected));
  assert.ok(calls.some(([type, value]) => type === "persist" && value === "B02"));

  const failedCalls = [];
  await assert.rejects(switchFacilityContext({
    ...deps,
    requestedFacility: "C03",
    fetchProfile: async () => { throw new Error("Facility access denied"); },
    persistFacility: (value) => failedCalls.push(["persist", value]),
    setFacility: (value) => failedCalls.push(["facility", value]),
    setUser: (value) => failedCalls.push(["user", value]),
    setStatus: (value) => failedCalls.push(["status", value]),
  }), /Facility access denied/);
  assert.ok(failedCalls.some(([type, value]) => type === "persist" && value === "A01"));
  assert.ok(failedCalls.some(([type, value]) => type === "user" && value === root));

  const mismatchedCalls = [];
  await assert.rejects(switchFacilityContext({
    ...deps,
    requestedFacility: "C03",
    fetchProfile: async () => ({ facility: "A01", permissions: ["admin.write"] }),
    persistFacility: (value) => mismatchedCalls.push(["persist", value]),
    setFacility: (value) => mismatchedCalls.push(["facility", value]),
    setUser: (value) => mismatchedCalls.push(["user", value]),
    setStatus: (value) => mismatchedCalls.push(["status", value]),
  }), /did not authorize/);
  assert.ok(mismatchedCalls.some(([type, value]) => type === "persist" && value === "A01"));
});

test("non-superusers cannot switch context and protected routes wait for auth", async () => {
  const { switchFacilityContext } = await compile(facilityContextUrl);
  await assert.rejects(switchFacilityContext({
    requestedFacility: "B02", currentFacility: "A01", currentUser: { is_superuser: false },
    fetchProfile: async () => { throw new Error("must not fetch"); }, persistFacility() {}, setFacility() {}, setUser() {}, setStatus() {},
  }), /Only a system administrator/);

  const guards = await readFile(new URL("app/RouteGuards.tsx", frontendRoot), "utf8");
  const router = await readFile(new URL("app/router.tsx", frontendRoot), "utf8");
  const authProvider = await readFile(new URL("features/auth/AuthProvider.tsx", frontendRoot), "utf8");
  assert.match(guards, /status === "loading"/);
  assert.match(guards, /Navigate to=\{routes\.login\}/);
  assert.match(guards, /routes\.unauthorized/);
  assert.match(authProvider, /profile\.facility\?\.toUpperCase\(\) !== selectedFacility\.toUpperCase\(\)/);
  assert.match(authProvider, /facilitySwitchInFlight/);
  assert.match(router, /path: routes\.notFound, element: <NotFoundPage \/>/);
  assert.match(router, /PermissionRoute permission="registration\.read"/);
  assert.match(router, /PermissionRoute permission="registration\.write"/);
  assert.match(router, /PermissionRoute permission="admin\.read"/);
  assert.match(router, /PermissionRoute permission="admin\.write"/);
});

test("action buttons use exact backend permissions for patient and appointment workflows", async () => {
  const patientProfile = await readFile(new URL("features/patients/pages/PatientProfilePage.tsx", frontendRoot), "utf8");
  const appointments = await readFile(new URL("features/scheduling/AppointmentManagementPage.tsx", frontendRoot), "utf8");
  const administration = await readFile(new URL("features/administration/pages/AdministrationPage.tsx", frontendRoot), "utf8");
  const adminHook = await readFile(new URL("features/administration/useAdministration.ts", frontendRoot), "utf8");
  assert.match(patientProfile, /hasPermission\(user, "registration\.write"\)/);
  assert.match(appointments, /hasPermission\(user, "appointments\.write"\)/);
  assert.match(appointments, /hasPermission\(user, "emr\.write"\)/);
  assert.match(administration, /hasPermission\(user, "admin\.write"\)/);
  assert.match(administration, /hasPermission\(user, "admin\.read"\)/);
  assert.match(adminHook, /await onAccessChanged\?\.\(\)/);
});

test("global role editing and delegation controls follow server authority", async () => {
  const page = await readFile(new URL("features/administration/pages/AdministrationPage.tsx", frontendRoot), "utf8");
  const staff = await readFile(new URL("features/administration/components/StaffAccountManagement.tsx", frontendRoot), "utf8");
  assert.match(page, /<RBACMatrix admin=\{admin\} canAdmin=\{user\.is_superuser\}/);
  assert.match(page, /RBACWorkspaceTabs user=\{user\}/);
  assert.match(staff, /administration\?\.delegatable_roles/);
  assert.match(staff, /allowedRoles\.includes\(item\.name\)/);
  assert.match(staff, /currentStaff\.can_manage/);
});

test("department-scoped grants do not expose facility access management", async () => {
  const { hasFacilityPermission } = await loadAccess();
  const scoped = user({ permissions: ["registration.grant_patient_access"], modules: ["registration"],
    staff: { facility: "B31" }, facility: "B31" });
  assert.equal(hasFacilityPermission(scoped, "registration.grant_patient_access"), false);
  assert.equal(hasFacilityPermission({ ...scoped, facility_permissions: ["registration.grant_patient_access"] },
    "registration.grant_patient_access"), true);
  assert.equal(hasFacilityPermission({ ...scoped, facility: "B32", facility_permissions: ["registration.grant_patient_access"] },
    "registration.grant_patient_access"), false);
});

test("laboratory navigation requires active facility staff, module and scoped grants", async () => {
  const { visibleLabSections, labGrant } = await loadAccess();
  const profile = {
    facility: "A01", staff: { facility: "A01" }, modules: [{ code: "laboratory", is_enabled: true }],
    permissions: ["laboratory.collect"], facility_permissions: [],
  };
  assert.deepEqual(visibleLabSections(profile).map(section => section.key), ["collection"]);
  assert.equal(labGrant(profile, "collect", true), false);
  assert.deepEqual(visibleLabSections({ ...profile, permissions: [], is_superuser: true }), []);
  assert.deepEqual(visibleLabSections({ ...profile, staff: { facility: "Z01" } }), []);
  assert.deepEqual(visibleLabSections({ ...profile, modules: [{ code: "laboratory", is_enabled: false }] }), []);
});
