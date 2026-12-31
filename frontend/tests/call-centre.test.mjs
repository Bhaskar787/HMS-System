import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const view = await importTs("../src/features/call_centre/presentation.ts");
const { sidebarGroups } = await importTs("../src/app/workspaceAccess.ts");

test("call-back days use the hospital's calendar", () => {
  assert.equal(view.hospitalDay(new Date("2026-12-30T19:00:00Z")), "2026-12-31");
  assert.deepEqual(view.dueState("2026-12-29", "2026-12-30"), { text: "Overdue since 29 Dec 2026", late: true });
  assert.deepEqual(view.dueState("2026-12-30", "2026-12-30"), { text: "Call back today", late: false });
  assert.deepEqual(view.dueState(null, "2026-12-30"), { text: "", late: false });
});

test("an unanswered call can only be tried again or closed as not reached", () => {
  assert.deepEqual(view.closingOutcomes(false), ["not_reached"]);
  assert.equal(view.closingOutcomes(true).includes("not_reached"), false);
  assert.equal(view.closingOutcomes(true).includes("booked"), false);
});

test("a session reads as plain words", () => {
  assert.equal(view.sessionText({ start: "09:00:00", end: "12:00:00", walk_in: true, room: "Room 3" }), "09:00 to 12:00, walk-in tokens, Room 3");
});

test("the menu shows the call centre only with its module and permission", () => {
  const user = (permissions, on) => ({ permissions, facility_permissions: [], roles: [], facility: "A", staff: null, modules: [{ code: "call_centre", is_enabled: on }] });
  const shown = (person) => sidebarGroups(person).some((group) => group.items.some((item) => item.to === "/call-centre"));
  assert.equal(shown(user(["call_centre.read"], true)), true);
  assert.equal(shown(user(["call_centre.read"], false)), false);
  assert.equal(shown(user([], true)), false);
});

test("booking from a call goes through the enquiry, not a second booking path", async () => {
  const panel = await readFile(new URL("../src/features/call_centre/EnquiryPanel.tsx", import.meta.url), "utf8");
  assert.match(panel, /bookFromCall/);
  assert.doesNotMatch(panel, /bookAppointment/);
});
