import assert from "node:assert/strict";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const form = await importTs("../src/features/pharmacy/dispenseForm.ts");
const { sidebarGroups } = await importTs("../src/app/workspaceAccess.ts");

const line = (id, extra = {}) => ({ id, drug_name: `Demo ${id}`, remaining: "15", ...extra });
const ready = (id) => ({ ...form.emptyDraft(line(id)), item_id: "item", quantity: "5", prescribed_units_each: "1" });
const result = (extra = {}, lineExtra = {}) => ({
  alerts: [], needs_witness: false, ...extra,
  lines: [{ prescription_item_id: 1, short_by: "0", needs_substitution_reason: false, needs_batch_reason: false, needs_mismatch_reason: false, ...lineExtra }],
});
const nobody = { username: "", password: "" };

test("finished lines start unticked and only ticked lines are sent", () => {
  const lines = [line(1), line(2, { remaining: "0" })];
  const drafts = { 1: ready(1), 2: form.emptyDraft(lines[1]) };
  assert.equal(drafts[2].include, false);
  const sent = form.toRequestLines(lines, drafts);
  assert.deepEqual(sent.map((row) => row.prescription_item_id), [1]);
  assert.equal(sent[0].batch_id, null);
  assert.equal(sent[0].dose_amount, null);
  assert.ok(!("include" in sent[0]));
});

test("suggested quantity stays within what is left, except for one sealed pack", () => {
  assert.equal(form.suggestedQuantity("15", "1", false), "15");
  assert.equal(form.suggestedQuantity("250", "100", false), "2");
  assert.equal(form.suggestedQuantity("60", "100", false), "1");
  assert.equal(form.suggestedQuantity("60", "100", true), "0");
  assert.equal(form.suggestedQuantity("60", "", false), "");
});

test("finished and expired lines are not offered for dispensing", () => {
  const lines = [line(1), line(2, { remaining: "0" }), line(3, { expired: true })];
  assert.deepEqual(form.dispensableLines(lines).map(({ id }) => id), [1]);
});

test("the check waits until every ticked medicine is matched", () => {
  assert.match(form.missingBeforeCheck([line(1)], { 1: { ...ready(1), include: false } }), /at least one/);
  assert.match(form.missingBeforeCheck([line(1)], { 1: { ...ready(1), item_id: "" } }), /stock item/);
  assert.match(form.missingBeforeCheck([line(1)], { 1: { ...ready(1), prescribed_units_each: "" } }), /covers/);
  assert.match(form.missingBeforeCheck([line(1)], { 1: { ...ready(1), quantity: "0" } }), /quantity/);
  assert.equal(form.missingBeforeCheck([line(1)], { 1: ready(1) }), null);
});

test("alerts, exceptions, short stock and the witness each block dispensing", () => {
  const drafts = { 1: ready(1) };
  const alert = { alerts: [{ key: "allergy:1" }] };
  assert.equal(form.missingBeforeDispense(result(), drafts, {}, nobody), null);
  assert.match(form.missingBeforeDispense(result(alert), drafts, { "allergy:1": " " }, nobody), /safety alert/);
  assert.equal(form.missingBeforeDispense(result(alert), drafts, { "allergy:1": "Checked" }, nobody), null);
  assert.match(form.missingBeforeDispense(result({ needs_witness: true }), drafts, {}, { username: "a", password: "" }), /witness/);
  assert.match(form.missingBeforeDispense(result({}, { short_by: "2" }), drafts, {}, nobody), /not enough/);
  for (const key of ["needs_substitution_reason", "needs_batch_reason", "needs_mismatch_reason"])
    assert.match(form.missingBeforeDispense(result({}, { [key]: true }), drafts, {}, nobody), /Give the reason/);
});

test("pharmacy and controlled drugs links need both the module and the permission", () => {
  const user = (permissions, modules) => ({ permissions, modules: modules.map((code) => ({ code, is_enabled: true })), roles: [], staff: null, facility: "A01" });
  const links = (account) => sidebarGroups(account).flatMap((group) => group.items.map(({ to }) => to));
  const grants = ["pharmacy.read", "narcotics.read"];
  assert.deepEqual(links(user(grants, ["pharmacy", "narcotics"])), ["/", "/pharmacy", "/narcotics"]);
  assert.deepEqual(links(user(grants, ["pharmacy"])), ["/", "/pharmacy"]);
  assert.deepEqual(links(user([], ["pharmacy", "narcotics"])), ["/"]);
});
