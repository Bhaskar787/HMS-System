import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/shared/components/lifecyclePresentation.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
const { scheduleLifecycleMenu, matchesLifecycleFilter, canConfirmLifecycle } =
  await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

test("schedule and slot menus only display server-authorized actions", () => {
  assert.deepEqual(scheduleLifecycleMenu("schedule", undefined), []);
  assert.deepEqual(scheduleLifecycleMenu("schedule", ["restore", "block", "delete"]), ["restore"]);
  assert.deepEqual(scheduleLifecycleMenu("slot", ["block", "unblock", "restore"]), ["block", "unblock"]);
});
test("schedule filters include the requested state", () => {
  assert.equal(matchesLifecycleFilter(true, "active"), true);
  assert.equal(matchesLifecycleFilter(false, "inactive"), true);
  assert.equal(matchesLifecycleFilter(false, "active"), false);
});
test("blocked, missing reason and busy confirmations cannot submit", () => {
  const input = { busy: false, blocked: false, validReason: true, requiresPassword: false,
    password: "", permanent: false, confirmation: "", confirmationText: "" };
  assert.equal(canConfirmLifecycle(input), true);
  for (const change of [{ busy: true }, { blocked: true }, { validReason: false }])
    assert.equal(canConfirmLifecycle({ ...input, ...change }), false);
});

test("lifecycle requests use scoped endpoints and propagate stale conflicts without retry", async () => {
  const source = (await readFile(new URL("../src/features/administration/api.ts", import.meta.url), "utf8"))
    .replace('import { api, facilityApi } from "../../shared/api/client";',
      'const facilityApi = path => Promise.resolve("facility:" + path); const api = (path, init) => { if (init?.method === "POST") return Promise.reject(new Error(path + " stale")); return Promise.resolve(path); };');
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
  const { previewLifecycle, applyLifecycle, fetchManagedSlots } =
    await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
  const target = { kind: "slot", id: 7, action: "block", label: "Synthetic slot" };
  assert.equal(await previewLifecycle(target), "/api/v1/scheduling/slots/7/lifecycle/block/");
  assert.equal(await fetchManagedSlots(4, 50), "/api/v1/scheduling/schedules/4/slots/?offset=50");
  assert.equal(await fetchManagedSlots(4, 50, true), "facility:/api/v1/scheduling/schedules/4/slots/?offset=50");
  assert.equal(await previewLifecycle(target, true), "facility:/api/v1/scheduling/slots/7/lifecycle/block/");
  await assert.rejects(applyLifecycle(target, "receipt", "availability_change", ""), /stale/);
});
