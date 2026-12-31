import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const view = await importTs("../src/features/microbiology/presentation.ts");
const { canOpenMicrobiology } = await importTs("../src/features/auth/access.ts");
const saved = {
  kind: "culture", stage: "preliminary", amendment_reason: "", growth: "growth", comment: "Synthetic",
  isolates: [{ organism_id: "o1", organism: "Synthetic organism", quantity: "Heavy", susceptibilities: [{ antibiotic_id: "a1", antibiotic: "Synthetic drug", result: "R" }] }],
};

test("a preliminary result is never described as final", () => {
  assert.equal(view.headline(saved), "Preliminary result: growth");
  assert.equal(view.headline({ ...saved, isolates: [] }), "Preliminary result: growth, organism not yet identified");
  assert.equal(view.headline({ ...saved, stage: "final", growth: "no_growth", isolates: [] }), "Final result: no growth");
  assert.equal(view.headline({ ...saved, stage: "final", amendment_reason: "x" }), "Amended final result: growth");
  assert.equal(view.headline({ kind: "histopathology", stage: "final", amendment_reason: "x" }), "Amended histopathology report");
});

test("the next step depends on the newest version", () => {
  const latest = (state, finding = saved, invalidated_by_id = null) => ({ state, finding, invalidated_by_id });
  assert.equal(view.nextStart(undefined), "Enter result");
  for (const state of ["working", "submitted", "verified"]) assert.equal(view.nextStart(latest(state)), null);
  assert.equal(view.nextStart(latest("returned")), "Correct the returned result");
  assert.equal(view.nextStart(latest("authorized")), "Enter the next reading");
  assert.equal(view.nextStart(latest("authorized", { ...saved, stage: "final" })), "Amend the final result");
  assert.equal(view.nextStart(latest("authorized", saved, "event")), "Enter result for the new specimen");
});

test("a follow-up starts from the earlier version and sends only tested antibiotics", () => {
  const draft = view.cultureDraft(saved, "update");
  assert.equal(draft.stage, "final");
  assert.deepEqual(draft.isolates[0].results, { a1: "R" });
  draft.isolates[0].results.a2 = "";
  assert.deepEqual(view.cultureBody(draft).isolates[0], { organism_id: "o1", quantity: "Heavy", susceptibilities: [{ antibiotic_id: "a1", result: "R" }] });
  assert.deepEqual(view.cultureBody({ ...draft, growth: "no_growth" }).isolates, []);
  assert.equal(view.cultureDraft({ ...saved, amendment_reason: "Earlier reason" }, "").amendment_reason, "");
});

test("retired entries stay only where they are already used", () => {
  const entries = [{ id: "1", is_active: true }, { id: "2", is_active: false }, { id: "3", is_active: false }];
  assert.deepEqual(view.choices(entries, ["3"]).map((entry) => entry.id), ["1", "3"]);
});

test("microbiology opens only with the module on and one of its permissions", () => {
  const user = (permission, on = true) => ({ permissions: [permission], modules: [{ code: "microbiology", is_enabled: on }] });
  for (const action of ["write", "approve", "configure", "antibiogram"]) assert.equal(canOpenMicrobiology(user(`microbiology.${action}`)), true);
  assert.equal(canOpenMicrobiology(user("microbiology.write", false)), false);
  assert.equal(canOpenMicrobiology(user("laboratory.worklist_read")), false);
});

test("the doctor's visit shows the whole finding and the laboratory review sends reviewers to it", async () => {
  const panel = await readFile(new URL("../src/features/emr/LaboratoryPanel.tsx", import.meta.url), "utf8");
  const review = await readFile(new URL("../src/features/laboratory/Review.tsx", import.meta.url), "utf8");
  assert.match(panel, /<FindingView finding=\{result\.specialist\}/);
  assert.match(review, /!detail\.specialty && row\.available_actions/);
});
