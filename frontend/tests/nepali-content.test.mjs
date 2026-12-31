import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { collectKeys, readLocale } from "../i18n/keys.mjs";
import { translateSource } from "../i18n/transform.mjs";

const build = (code, file = "/app/src/page.tsx") => translateSource(code, file) ?? code;
const placeholders = (text) => (text.match(/\{\w+\}/g) ?? []).sort();
const nepali = readLocale("ne-content.json");

test("nearly all page text has Nepali", () => {
  const keys = [...collectKeys().keys()], missing = keys.filter((key) => !(key in nepali));
  assert.ok(keys.length > 4000, `only ${keys.length} pieces of text found`);
  // New English text shows in English until it is translated, so a few missing lines must not block other work.
  assert.ok(missing.length <= keys.length * 0.05, `${missing.length} without Nepali; run npm run i18n:check`);
});

test("Nepali text keeps every value of the English, and digits 0-9", () => {
  for (const [english, text] of Object.entries(nepali)) {
    assert.ok(text.trim(), `empty: ${english}`);
    assert.deepEqual(placeholders(text), placeholders(english), english);
    assert.doesNotMatch(text, /[०-९]/, english);
  }
});

test("page text is translated but patient data is not", () => {
  const out = build(`export function P({ patient }) { return <p title="Full name">Seen by {patient.doctor} today <b>{patient.name}</b></p>; }`);
  assert.match(out, /title=\{__t\("Full name"\)\}/);
  assert.match(out, /__n\("Seen by \{doctor\} today \{b\}", \[patient\.doctor, <b>\{patient\.name\}<\/b>\]/);
});

test("values that are compared, stored or sent to the server stay in English", () => {
  const out = build(`import { cancel } from "./api";
    export function P({ user }) { const [ward] = useState("Ward / OT");
      const send = () => run(() => cancel(1, "Cancelled from the desk"), "Request cancelled.");
      return user.role === "Doctor" ? <select><option>Whole blood</option></select> : <a className="Link quiet" onClick={send}>{ward}</a>; }`);
  assert.match(out, /useState\("Ward \/ OT"\)/);
  assert.match(out, /cancel\(1, "Cancelled from the desk"\), __t\("Request cancelled\."\)/);
  assert.match(out, /user\.role === "Doctor"/);
  assert.match(out, /<option value=\{"Whole blood"\}>\{__t\("Whole blood"\)\}/);
  assert.match(out, /className="Link quiet"/);
});

test("tables built once follow a later change of language", () => {
  const out = build(`export const STATES = { open: "Still open" }; export const TABS = [["open", "Open requests"]];`, "/app/src/x.ts");
  assert.match(out, /get open\(\) \{ return __t\("Still open"\); \}/);
  assert.match(out, /__l\(\["open", "Open requests"\], \[1\]\)/);
});

test("a crossmatch result is never filled in for the technician", async () => {
  const page = await readFile(new URL("../src/features/blood_bank/BloodBankPage.tsx", import.meta.url), "utf8");
  assert.match(page, /NO_RESULT = \{ major: "", minor: "" \}/);
  assert.doesNotMatch(page, /(major|minor)_compatible: true/);
  for (const side of ["major", "minor"]) assert.match(page, new RegExp(`<select required value=\\{cmForm\\.${side}\\}`));
  // Choosing another request or another unit clears the previous result.
  assert.match(page, /request_id: e\.target\.value, component_id: "", \.\.\.NO_RESULT/);
  assert.match(page, /component_id: e\.target\.value, \.\.\.NO_RESULT/);
});

test("donor screening and infection tests start empty and must be chosen", async () => {
  const page = await readFile(new URL("../src/features/blood_bank/BloodBankPage.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(page, /(hiv|hbv|hcv|syphilis|malaria)_status: "[a-z]+"|passed: true|haemoglobin_g_dl: "\d|weight_kg: "\d|bp_\w+: "\d/);
  assert.match(page, /<select required value=\{ttiForm\[field\]\}/);
  for (const field of ["questionnaire", "outcome"]) assert.match(page, new RegExp(`<select required value=\\{screenForm\\.${field}\\}`));
  // Another donor or unit never inherits the previous one's results.
  assert.match(page, /donor_id: e\.target\.value, \.\.\.NO_SCREENING/);
  assert.match(page, /donation_id: e\.target\.value, \.\.\.NO_MARKERS/);
});
