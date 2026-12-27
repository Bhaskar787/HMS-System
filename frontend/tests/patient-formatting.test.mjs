import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

test("patient dates and gender labels are readable", async () => {
  const source = await readFile(new URL("../src/features/patients/patientFormatting.ts", import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  const { patientDate, patientSexLabel } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
  assert.equal(patientDate(null), "Not recorded");
  assert.equal(patientDate("2004-01-23"), "23 Jan 2004");
  assert.equal(patientDate("2026-12-19T12:00:00Z"), "19 Dec 2026");
  assert.equal(patientSexLabel("M"), "Male");
  assert.equal(patientSexLabel("U"), "Unknown");
});
