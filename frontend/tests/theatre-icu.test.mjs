import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const ot = await importTs("../src/features/theatre/presentation.ts");
const icu = await importTs("../src/features/icu/presentation.ts");
const { canOpenTheatre, canOpenIcu } = await importTs("../src/features/auth/access.ts");
const user = (permission, ...modules) => ({ permissions: [permission], modules: modules.map((code) => ({ code, is_enabled: true })) });

test("the theatre opens for each role with a job there, and only with the module on", () => {
  for (const action of ["read", "book", "recall", "configure"]) assert.equal(canOpenTheatre(user(`ot.${action}`, "ot")), true);
  assert.equal(canOpenTheatre(user("ot.read")), false);
  assert.equal(canOpenTheatre(user("ipd.read", "ot")), false);
  assert.equal(canOpenTheatre(null), false);
});

test("intensive care needs the inpatient module too", () => {
  assert.equal(canOpenIcu(user("icu.read", "ipd", "icu")), true);
  assert.equal(canOpenIcu(user("icu.configure", "ipd", "icu")), true);
  assert.equal(canOpenIcu(user("icu.read", "icu")), false);
  assert.equal(canOpenIcu(user("ipd.read", "ipd", "icu")), false);
});

test("only the next checklist is offered, in the fixed order", () => {
  const next = (status, pre_op_done = true) => ot.nextStage({ status, pre_op_done });
  assert.equal(next("booked", false), "pre_op");
  assert.deepEqual(["booked", "signed_in", "operating"].map((status) => next(status)), ["sign_in", "time_out", "sign_out"]);
  for (const status of ["postponed", "signed_out", "recovery", "completed", "cancelled"]) assert.equal(next(status), null);
});

test("a checklist cannot be confirmed with a gap, an unexplained line or a required no", () => {
  const lines = [{ id: "a", label: "Name band", is_required: true }, { id: "b", label: "Images", is_required: false }];
  const check = (a, b, stage = "sign_in", emergencyDoctor = false) => ot.checklistProblem(lines, { a, b }, stage, emergencyDoctor);
  const yes = { answer: "yes", note: "" }, no = { answer: "no", note: "Missing" };
  assert.equal(check(yes, yes), "");
  assert.equal(check(yes, undefined), "Answer every line.");
  assert.match(check(yes, { answer: "no", note: " " }), /note for: Images/);
  assert.equal(check(yes, no), "");
  assert.match(check(no, yes), /done first: Name band/);
  assert.equal(check(no, yes, "pre_op", true), "");
  assert.match(check(no, yes, "pre_op", false), /done first/);
  assert.match(check(no, yes, "time_out", true), /done first/); // the safety stages have no exception
});

test("the day list keeps people inside, overdue and postponed in sight", () => {
  const row = (id, status, starts_at) => ({ id, status, starts_at });
  const groups = ot.groupOperations([
    row("done", "completed", "2026-03-02T03:00:00Z"), row("today", "booked", "2026-03-02T05:00:00Z"), row("late", "booked", "2026-03-01T05:00:00Z"),
    row("inside", "recovery", "2026-03-01T20:00:00Z"), row("wait", "postponed", null), row("early", "booked", "2026-03-01T18:30:00Z"),
  ], "2026-03-02");
  assert.deepEqual(groups.map((group) => group.rows.map((item) => item.id)), [["inside"], ["today", "early"], ["late"], ["wait"], ["done"]]);
});

test("days move across a month end and follow Nepal time", () => {
  assert.equal(ot.shiftDay("2026-03-01", -1), "2026-02-28");
  assert.equal(ot.today(Date.parse("2026-03-01T18:14:00Z")), "2026-03-01");
  assert.equal(ot.today(Date.parse("2026-03-01T18:15:00Z")), "2026-03-02");
});

const entry = { ventilator_mode: "", fio2: null, peep: null, tidal_volume: null, set_rate: null, pressure_support: null, peak_pressure: null, gcs_eye: null, gcs_verbal: null, gcs_motor: null, gcs_total: null, verbal_not_testable: false };

test("a GCS always shows its parts, and no total when speech cannot be tested", () => {
  assert.equal(icu.gcsText(entry), "");
  assert.equal(icu.gcsText({ ...entry, gcs_eye: 3, gcs_verbal: 4, gcs_motor: 5, gcs_total: 12 }), "E3 V4 M5, total 12");
  assert.equal(icu.gcsText({ ...entry, gcs_eye: 3, gcs_motor: 5, verbal_not_testable: true }), "E3 V not testable M5, no total");
});

test("a SOFA score without all parts never looks like a low total", () => {
  const parts = { respiration: 1, coagulation: 0, liver: 0, cardiovascular: 0, nervous_system: 0, kidney: 0 };
  assert.equal(icu.sofaText({ ...parts, total: 1 }), "SOFA 1");
  assert.equal(icu.sofaText({ ...parts, kidney: null, total: null }), "SOFA not complete, 5 of 6 parts");
});

test("an hour without vitals is never left unexplained", () => {
  const hour = (changes) => ({ hour: "2026-03-01T10:15:00Z", in_unit: true, is_missing: false, vitals: [], entries: [], intake: 0, output: 0, ...changes });
  const state = (changes, now = "2026-03-01T15:00:00Z") => icu.hourState(hour(changes), now);
  assert.equal(state({ is_missing: true }), "missing");
  assert.equal(state({ is_missing: true, vitals: [{ corrected: true }] }), "missing");
  assert.equal(state({ vitals: [{ corrected: false }] }), "charted");
  assert.equal(state({ in_unit: false }), "outside");
  assert.equal(state({}), "partial");
  assert.equal(state({}, "2026-03-01T10:30:00Z"), "current");
  assert.equal(state({}, "2026-03-01T10:00:00Z"), "later");
});

test("correcting an entry starts from the vitals that count now", () => {
  const sheet = { hours: [{ vitals: [{ id: 1, corrects_id: null }, { id: 2, corrects_id: 1 }] }, { vitals: [{ id: 3, corrects_id: 2 }] }] };
  assert.equal(icu.currentVitals(sheet, 1).id, 3);
  assert.equal(icu.currentVitals(sheet, null), null);
});

test("the flowsheet is one table: DataTable already brings the table element", async () => {
  assert.doesNotMatch(await readFile(new URL("../src/features/icu/FlowsheetPage.tsx", import.meta.url), "utf8"), /<table/);
});
