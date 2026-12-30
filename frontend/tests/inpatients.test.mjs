import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const ipd = await importTs("../src/features/ipd/presentation.ts");
const ward = await importTs("../src/features/nursing/presentation.ts");
const { canOpenInpatients, canOpenNursing } = await importTs("../src/features/auth/access.ts");
const user = (permission, ...modules) => ({ permissions: [permission], modules: modules.map((code) => ({ code, is_enabled: true })) });

test("inpatients opens for each role that has a job there, and only with the module on", () => {
  for (const action of ["read", "admit", "gate_pass", "clear_settlement", "configure"]) assert.equal(canOpenInpatients(user(`ipd.${action}`, "ipd")), true);
  assert.equal(canOpenInpatients(user("ipd.read")), false);
  assert.equal(canOpenInpatients(user("emr.read", "ipd")), false);
  assert.equal(canOpenInpatients(null), false);
});

test("nursing needs both modules", () => {
  assert.equal(canOpenNursing(user("nursing.read", "ipd", "nursing")), true);
  assert.equal(canOpenNursing(user("nursing.read", "nursing")), false);
  assert.equal(canOpenNursing(user("nursing.read", "ipd")), false);
  assert.equal(canOpenNursing(user("ipd.read", "ipd", "nursing")), false);
});

test("a patient is offered free beds and the bed held for them, never another's", () => {
  const bed = (id, status, patient_id = null, is_active = true) => ({ id, status, patient_id, is_active });
  const beds = [bed("a", "available"), bed("b", "reserved", "p1"), bed("c", "reserved", "p2"), bed("d", "occupied", "p1"), bed("e", "vacated"), bed("f", "blocked"), bed("g", "available", null, false)];
  assert.deepEqual(ipd.bedsFor(beds, "p1").map((row) => row.id), ["a", "b"]);
});

test("beds are grouped by ward and room even when names repeat", () => {
  const rows = [["w1", "r1"], ["w1", "r2"], ["w2", "r3"], ["w1", "r1"]].map(([ward_id, room_id]) => ({ ward_id, room_id, ward: "Ward", room: "1" }));
  assert.deepEqual(ipd.byRoom(rows).map((row) => row.rooms.map((room) => room.beds.length)), [[2, 1], [1]]);
});

test("only the treating doctor is offered discharge, referral and death", () => {
  assert.deepEqual(ipd.outcomeChoices(false), ["lama", "absconded"]);
  assert.equal(ipd.outcomeChoices(true).length, 5);
});

test("the checklist holds back an ordinary discharge only", () => {
  const list = [{ label: "Papers", is_required: true, done: false }, { label: "Survey", is_required: false, done: false }];
  assert.deepEqual(ipd.outcomeBlockers("discharge", list, false), ["Checklist: Papers", "The discharge summary is not signed"]);
  assert.deepEqual(ipd.outcomeBlockers("refer", list, true), []);
  for (const kind of ["lama", "death", "absconded"]) assert.deepEqual(ipd.outcomeBlockers(kind, list, false), []);
});

test("bed charging is described in words", () => {
  assert.equal(ipd.ruleText({ unit: "day_cutoff", cutoff_hour: 0, move_rule: "first" }),
    "Per day; a new day starts at 00:00. When a patient moves within a day, the class at its start is counted.");
  assert.equal(ipd.bedTimeText([{ bed_class: "General", quantity: 1 }, { bed_class: "Cabin", quantity: 3 }], "hour"), "General: 1 hour, Cabin: 3 hours");
});

test("typed dose times are read strictly", () => {
  assert.deepEqual(ward.parseTimes("8:00, 20:30"), ["08:00", "20:30"]);
  for (const text of ["", "8", "24:00", "08:60", "08:00 noon"]) assert.equal(ward.parseTimes(text), null);
});

test("a dose given or missed is closed; one held or refused may still be given", () => {
  assert.deepEqual(["", "held", "refused", "given", "missed"].map(ward.slotIsOpen), [true, true, true, false, false]);
  const order = (schedule, status = "active") => ({ schedule, status, dose_times: [] });
  const dose = (outcome, corrected = false) => ({ outcome, corrected });
  assert.equal(ward.canRecordUntimed({ order: order("once"), records: [dose("given")] }), false);
  assert.equal(ward.canRecordUntimed({ order: order("once"), records: [dose("given", true), dose("error")] }), true);
  assert.equal(ward.canRecordUntimed({ order: order("as_needed"), records: [dose("given")] }), true);
  assert.equal(ward.canRecordUntimed({ order: order("as_needed", "stopped"), records: [] }), false);
  assert.equal(ward.canRecordUntimed({ order: order("times"), records: [] }), false);
  assert.equal(ward.doseNeedsReason("given", null), false);
  assert.equal(ward.doseNeedsReason("given", dose("held")), true);
});

test("a second nurse's password is typed fresh and never stored", async () => {
  const panel = await readFile(new URL("../src/features/nursing/MedicinesPanel.tsx", import.meta.url), "utf8");
  assert.match(panel, /type="password" autoComplete="new-password"/);
  assert.match(panel, /set\(\{ password: "" \}\)/);
  assert.doesNotMatch(panel, /localStorage|sessionStorage/);
});

test("the gate pass is offered only after clearance", async () => {
  const panel = await readFile(new URL("../src/features/ipd/LeavingPanel.tsx", import.meta.url), "utf8");
  assert.match(panel, /row\.settlement\.is_clear && hasPermission\(user, "ipd\.gate_pass"\)/);
});
