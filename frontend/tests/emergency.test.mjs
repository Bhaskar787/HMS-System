import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const view = await importTs("../src/features/emergency/presentation.ts");
const { canOpenEmergency } = await importTs("../src/features/auth/access.ts");
const T0 = Date.parse("2026-12-30T06:00:00Z");
const at = (minutes) => new Date(T0 + minutes * 60_000).toISOString();

test("waiting time counts against the facility target and stops when a doctor takes the patient", () => {
  const visit = { arrived_at: at(0), seen_at: null, due_at: at(20) };
  assert.deepEqual(view.waitState(visit, T0 + 5 * 60_000), { waiting: "5 min", seen: false, breached: false, target: "15 min to target" });
  assert.deepEqual(view.waitState(visit, T0 + 90 * 60_000), { waiting: "1 h 30 min", seen: false, breached: true, target: "Over target by 1 h 10 min" });
  assert.deepEqual(view.waitState({ ...visit, seen_at: at(30) }, T0 + 90 * 60_000), { waiting: "30 min", seen: true, breached: false, target: "" });
  assert.equal(view.waitState({ ...visit, due_at: null }, T0 + 900 * 60_000).breached, false);
});

test("levels carry a name, and an untriaged patient is never shown as a level", () => {
  assert.equal(view.levelLabel(2), "Level 2 · Emergent");
  assert.equal(view.levelLabel(null), "Not triaged");
});

test("ages and typed times use the hospital's clock", () => {
  assert.equal(view.ageText("1990-01-01", false, T0), "36 years");
  assert.equal(view.ageText("2026-10-31", true, T0), "about 1 month");
  assert.equal(view.ageText(null, false, T0), "age unknown");
  assert.equal(view.estimatedBirthDate(40, T0), "1986-01-01");
  assert.equal(view.hospitalTimeToIso("2026-12-30T12:00"), "2026-12-30T06:15:00.000Z");
  assert.equal(view.isoToHospitalTime("2026-12-30T06:15:00Z"), "2026-12-30T12:00");
  assert.equal(view.hospitalTimeToIso(""), null);
});

test("emergency opens only with the module on and one of its permissions", () => {
  const user = (permission, on = true) => ({ permissions: [permission], modules: [{ code: "emergency", is_enabled: on }] });
  for (const action of ["read", "register", "configure"]) assert.equal(canOpenEmergency(user(`emergency.${action}`)), true);
  assert.equal(canOpenEmergency(user("emergency.read", false)), false);
  assert.equal(canOpenEmergency(user("registration.read")), false);
  assert.equal(canOpenEmergency(null), false);
});

test("the medico-legal panel needs its own permission and loads only on request", async () => {
  const page = await readFile(new URL("../src/features/emergency/EmergencyVisitPage.tsx", import.meta.url), "utf8");
  const panel = await readFile(new URL("../src/features/emergency/MedicoLegalPanel.tsx", import.meta.url), "utf8");
  assert.match(page, /hasPermission\(user, "emergency\.mlc_read"\) && <MedicoLegalPanel/);
  assert.doesNotMatch(panel, /useEffect/);
});
