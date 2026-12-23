import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";
const source = await readFile(new URL("../src/features/patients/mergePresentation.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
const { canReviewDuplicates, beginSubmission } = await import(`data:text/javascript;base64,${Buffer.from(js).toString("base64")}`);
test("duplicate review requires a dedicated permission", () => {
  assert.equal(canReviewDuplicates(["registration.read", "registration.write"]), false);
  for (const p of ["review_duplicates", "merge_patient", "read_merge_history"])
    assert.equal(canReviewDuplicates([`registration.${p}`]), true);
});
test("double submissions are rejected synchronously", () => {
  const gate = { current: false };
  assert.equal(beginSubmission(gate), true);
  assert.equal(beginSubmission(gate), false);
  gate.current = false;
  assert.equal(beginSubmission(gate), true);
});
