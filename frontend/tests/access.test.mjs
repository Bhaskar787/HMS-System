import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const accessSource = new URL("../src/features/auth/access.ts", import.meta.url);
async function loadAccess() {
  const source = await readFile(accessSource, "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
}

test("access checks use backend permission codes and enabled module flags", async () => {
  const { hasPermission, isModuleEnabled, canAccessOwnPractitionerSetup, canViewOwnClinicSessions } = await loadAccess();
  const user = { permissions: ["registration.read"], modules: [{ code: "registration", is_enabled: true }, { code: "scheduling", is_enabled: false }] };
  assert.equal(hasPermission(user, "registration.read"), true);
  assert.equal(hasPermission(user, "registration.write"), false);
  assert.equal(isModuleEnabled(user, "registration"), true);
  assert.equal(isModuleEnabled(user, "scheduling"), false);
  assert.equal(hasPermission(null, "registration.read"), false);
  assert.equal(isModuleEnabled(null, "registration"), false);

  const doctor = {
    staff: { staff_code: "DOC-1", facility: "A01" }, facility: "A01",
    roles: [{ role: "Doctor", facility: "A01" }],
    permissions: ["appointments.manage_own_setup"],
    modules: [{ code: "appointments", is_enabled: true }],
  };
  assert.equal(canAccessOwnPractitionerSetup(doctor), true);
  assert.equal(canAccessOwnPractitionerSetup({ ...doctor, permissions: ["emr.write"] }), false);
  assert.equal(canAccessOwnPractitionerSetup({ ...doctor, modules: [{ code: "appointments", is_enabled: false }] }), false);
  assert.equal(canAccessOwnPractitionerSetup({ ...doctor, roles: [{ role: "Nurse", facility: "A01" }] }), false);
  assert.equal(canAccessOwnPractitionerSetup({ ...doctor, roles: [{ role: "Doctor", facility: "B02" }] }), false);
  assert.equal(canAccessOwnPractitionerSetup(null), false);
  const viewer = { ...doctor, permissions: ["appointments.read"] };
  assert.equal(canViewOwnClinicSessions(viewer), true);
  assert.equal(canAccessOwnPractitionerSetup(viewer), false);
  assert.equal(canViewOwnClinicSessions({ ...viewer, roles: [{ role: "Doctor", facility: "A01", department: "OTHER" }] }), true);
  assert.equal(canViewOwnClinicSessions({ ...viewer, modules: [] }), false);
});

test("queue controls require explicit staff grants in the selected facility", async () => {
  const { canUseQueue } = await loadAccess();
  const account = {
    facility: "A01", staff: { facility: "A01" }, is_superuser: true,
    permissions: ["queue.write"], modules: [{ code: "queue", is_enabled: true }],
    queue_permissions: [],
  };
  assert.equal(canUseQueue(account, "queue.write"), false);
  assert.equal(canUseQueue({ ...account, queue_permissions: ["queue.write"] }, "queue.write"), true);
  assert.equal(canUseQueue({ ...account, staff: { facility: "B02" }, queue_permissions: ["queue.write"] }, "queue.write"), false);
  assert.equal(canUseQueue({ ...account, modules: [], queue_permissions: ["queue.write"] }, "queue.write"), false);
});

test("home department does not narrow a facility-wide assignment", async () => {
  const { defaultStaffDepartment } = await loadAccess();
  const user = { facility: "A01", staff: { facility: "A01", department: "MED" },
    roles: [{ facility: "A01", department: null }] };
  assert.equal(defaultStaffDepartment(user), null);
  assert.equal(defaultStaffDepartment({ ...user, roles: [{ facility: "A01", department: "MED" }] }), "MED");
  assert.equal(defaultStaffDepartment({ ...user, roles: [{ facility: "B02", department: null }] }), null);
  assert.equal(defaultStaffDepartment({ ...user, roles: [{ facility: "A01", department: "SURG" }] }), "SURG");
  assert.equal(defaultStaffDepartment(null), null);
});
