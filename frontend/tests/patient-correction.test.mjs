import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";
const source = await readFile(new URL("../src/features/patients/patientCorrectionRules.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
const { correctionNeedsPassword } = await import(`data:text/javascript;base64,${Buffer.from(js).toString("base64")}`);
test("sensitive corrections require reauthentication", () => {
  for (const key of ["name", "name_local", "sex", "dob", "dob_is_estimated", "contact", "identifier"])
    assert.equal(correctionNeedsPassword({ [key]: "test" }), true);
});
test("routine corrections do not require password", () => {
  assert.equal(correctionNeedsPassword({ category: 1 }), false);
  assert.equal(correctionNeedsPassword({ address: {} }), false);
});
