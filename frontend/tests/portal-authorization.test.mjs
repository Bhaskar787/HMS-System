import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/features/portal/portalPresentation.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
const { portalFailureMessage, patientPortalOptions } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

test("disabled registration preserves sign in and history access", () => {
  assert.deepEqual(patientPortalOptions({ portal_available: true, registration_available: false, booking_available: true }),
    { signIn: true, register: false, link: false, book: true });
});
test("disabled portal hides all actions", () => {
  assert.deepEqual(patientPortalOptions({ portal_available: false, registration_available: true, booking_available: true }),
    { signIn: false, register: false, link: false, book: false });
});
test("unavailable services return safe messages", () => {
  assert.match(portalFailureMessage(503), /temporarily unavailable/);
  assert.match(portalFailureMessage(500), /temporarily unavailable/);
  assert.doesNotMatch(portalFailureMessage(403), /facility|permission|token/i);
  assert.equal(portalFailureMessage(400), null);
});
