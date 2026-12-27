import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/features/patients/patientLifecyclePresentation.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
const { portalActions, canRecordConsent, canWithdrawConsent } =
  await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

test("portal actions only include supported server-authorized transitions", () => {
  assert.deepEqual(portalActions(undefined), []);
  assert.deepEqual(portalActions(["restore", "delete"]), ["restore"]);
});
test("consent capture requires a supported type, attestation and no pending request", () => {
  assert.equal(canRecordConsent("portal_link", true, false), true);
  assert.equal(canRecordConsent("unknown", true, false), false);
  assert.equal(canRecordConsent("portal_link", false, false), false);
  assert.equal(canRecordConsent("portal_link", true, true), false);
});
test("withdrawn consent remains visible without another withdrawal action", () => {
  assert.equal(canWithdrawConsent(null), true);
  assert.equal(canWithdrawConsent("2026-12-23T00:00:00Z"), false);
});

test("staff portal paths are limited to authorized administration routes", async () => {
  const paths = await readFile(new URL("../src/shared/api/staffApiPaths.ts", import.meta.url), "utf8");
  const js = ts.transpileModule(paths, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
  const { isStaffApiPath } = await import(`data:text/javascript;base64,${Buffer.from(js).toString("base64")}`);
  assert.equal(isStaffApiPath("/api/v1/portal/accounts/12/lifecycle/suspend/"), true);
  assert.equal(isStaffApiPath("/api/v1/portal/consents/12/withdraw/"), true);
  assert.equal(isStaffApiPath("/api/v1/portal/login/"), false);
  assert.equal(isStaffApiPath("/api/v1/portal/appointments/"), false);
});
