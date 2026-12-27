import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/shared/components/lifecyclePresentation.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
const { matchesLifecycleFilter, canConfirmLifecycle, staffLifecycleMenu } =
  await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

test("staff menus only show actions returned by the server", () => {
  assert.deepEqual(staffLifecycleMenu(undefined), []);
  assert.deepEqual(staffLifecycleMenu(["reactivate", "delete"]), ["reactivate"]);
});
test("active and inactive filters preserve both states in all", () => {
  assert.equal(matchesLifecycleFilter(true, "all"), true);
  assert.equal(matchesLifecycleFilter(false, "all"), true);
  assert.equal(matchesLifecycleFilter(false, "active"), false);
  assert.equal(matchesLifecycleFilter(false, "inactive"), true);
});
test("confirmation requires reason, unblocked dependencies and reauthentication where needed", () => {
  const valid = { busy: false, blocked: false, validReason: true, requiresPassword: true,
    password: "test", permanent: false, confirmation: "", confirmationText: "DELETE" };
  assert.equal(canConfirmLifecycle(valid), true);
  for (const change of [{ busy: true }, { blocked: true }, { validReason: false }, { password: "" }])
    assert.equal(canConfirmLifecycle({ ...valid, ...change }), false);
  assert.equal(canConfirmLifecycle({ ...valid, permanent: true }), false);
});
