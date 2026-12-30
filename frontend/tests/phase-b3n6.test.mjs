import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const source = new URL("../src/", import.meta.url);
async function access() {
  const input = await readFile(new URL("features/auth/access.ts", source), "utf8");
  const js = ts.transpileModule(input, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  return import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));
}
function profile() {
  return { id: 1, facility: "A01", staff: { staff_code: "S1", facility: "A01", department: "MED" },
    roles: [], permissions: ["registration.read", "registration.write"], facility_permissions: [],
    modules: [{ code: "registration", is_enabled: true }] };
}
test("patient access requires a current module and scoped operation or facility authority", async () => {
  const { canManagePatientAccess } = await access();
  const user = profile();
  assert.equal(canManagePatientAccess(user), true);
  assert.equal(canManagePatientAccess({ ...user, modules: [] }), false);
  assert.equal(canManagePatientAccess({ ...user, permissions: ["registration.read"] }), false);
  const permissions = ["registration.read", "registration.grant_patient_access"];
  assert.equal(canManagePatientAccess({ ...user, permissions, facility_permissions: permissions }), true);
  assert.equal(canManagePatientAccess({ ...user, permissions, facility_permissions: permissions, facility: "B02" }), false);
  assert.equal(canManagePatientAccess({ ...user, permissions, facility_permissions: [] }), false);
  assert.equal(canManagePatientAccess(null), false);
});
test("authorization scope changes on account, facility, department, role and permission changes", async () => {
  const { authorizationScope } = await access();
  const user = profile();
  const original = authorizationScope(user);
  assert.equal(original, authorizationScope({ ...user, permissions: [...user.permissions].reverse() }));
  for (const changed of [
    { id: 2 }, { facility: "B02" }, { staff: { ...user.staff, department: "SUR" } },
    { permissions: [] }, { facility_permissions: ["registration.read"] },
    { modules: [{ code: "registration", is_enabled: false }] },
    { roles: [{ role: "Doctor", facility: "A01", department: "MED", valid_from: "2026-01-01", valid_to: null }] },
  ]) assert.notEqual(original, authorizationScope({ ...user, ...changed }));
  assert.equal(authorizationScope(null), "");
});
test("direct access routes and shared confirmation enforce review and scope controls", async () => {
  const router = await readFile(new URL("app/router.tsx", source), "utf8");
  const guards = await readFile(new URL("app/RouteGuards.tsx", source), "utf8");
  const dialog = await readFile(new URL("shared/components/LifecycleConfirmationDialog.tsx", source), "utf8");
  const layout = await readFile(new URL("app/AuthenticatedLayout.tsx", source), "utf8");
  assert.match(router, /element: <PatientAccessRoute \/>/);
  assert.match(guards, /canManagePatientAccess\(user\)/);
  assert.match(dialog, /failure\.status === 409/);
  assert.match(dialog, /reviewExpired/);
  assert.match(layout, /key=\{authorizationScope\(user\) \+ ":" \+ \(department \?\? ""\)\}/);
});
