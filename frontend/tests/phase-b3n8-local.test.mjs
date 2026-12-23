import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const src = new URL("../src/", import.meta.url);
async function loadAccess() {
  const source = await readFile(new URL("features/auth/access.ts", src), "utf8");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
  return import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));
}
test("facility lifecycle and patient access require a matching staff profile", async () => {
  const { canManagePatientAccess, canManageFacilityScheduleLifecycle } = await loadAccess();
  const user = { facility: "A01", staff: { facility: "A01" }, is_superuser: true,
    permissions: ["registration.read", "registration.write", "appointments.manage_schedule_lifecycle"],
    facility_permissions: ["appointments.manage_schedule_lifecycle"],
    modules: [{ code: "registration", is_enabled: true }, { code: "appointments", is_enabled: true }] };
  assert.equal(canManagePatientAccess(user), true);
  assert.equal(canManageFacilityScheduleLifecycle(user), true);
  for (const staff of [null, { facility: "B02" }]) {
    assert.equal(canManagePatientAccess({ ...user, staff }), false);
    assert.equal(canManageFacilityScheduleLifecycle({ ...user, staff }), false);
  }
  assert.equal(canManageFacilityScheduleLifecycle({ ...user, facility_permissions: [] }), false);
  assert.equal(canManageFacilityScheduleLifecycle({ ...user, modules: [] }), false);
});
test("slot actions use server eligibility and retain the same scope for confirmation", async () => {
  const dialog = await readFile(new URL("features/administration/components/ScheduleSlotDialog.tsx", src), "utf8");
  const api = await readFile(new URL("features/administration/api.ts", src), "utf8");
  const action = await readFile(new URL("features/administration/components/LifecycleActionDialog.tsx", src), "utf8");
  assert.match(dialog, /scheduleLifecycleMenu\("slot", row.lifecycle_actions\)/);
  assert.match(dialog, /fetchManagedSlots\(scheduleId, offset, facilityWide\)/);
  assert.match(dialog, /LifecycleActionDialog facilityWide=\{facilityWide\}/);
  assert.match(action, /previewLifecycle\(target, facilityWide\)/);
  assert.match(action, /applyLifecycle\(target, preview.confirmation, reason, password, facilityWide\)/);
  assert.match(api, /facilityWide \? facilityApi : api/);
});
test("access denial hides request controls and distinguishes service errors", async () => {
  const page = await readFile(new URL("features/patients/pages/PatientAccessPage.tsx", src), "utf8");
  assert.match(page, /loadResult.state === "denied"/);
  assert.match(page, /loadResult.state === "error"/);
  assert.ok(page.indexOf('loadResult.state === "denied"') < page.indexOf('{canRequest && <Card>'));
});
