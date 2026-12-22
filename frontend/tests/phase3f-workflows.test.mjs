import assert from "node:assert/strict";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

test("staff transitions follow server no-show and treatment eligibility", async () => {
  const { appointmentActions } = await importTs("../src/features/scheduling/appointmentPresentation.ts");
  const actions = (status, can_mark_no_show = false, can_treat = false, write = true, treat = true) =>
    appointmentActions({ status, can_mark_no_show, can_treat, can_check_in: true }, write, treat);
  assert.equal(actions("held").reschedule, false);
  assert.equal(actions("held").cancel, true);
  assert.equal(actions("booked").noShow, false);
  assert.equal(actions("booked", true).noShow, true);
  assert.equal(actions("booked", true, false, false).noShow, false);
  assert.equal(actions("checked_in", true, true).noShow, false);
  assert.equal(actions("checked_in", false, true).start, true);
  assert.equal(actions("checked_in", false, false).start, false);
  assert.equal(actions("in_consultation", false, true).complete, true);
  for (const status of ["completed", "cancelled", "expired", "rescheduled", "no_show"]) {
    assert.ok(Object.values(actions(status, true, true)).every(value => !value));
  }
});

test("portal history and cancellation survive disabled booking while demo confirmation fails closed", async () => {
  const { portalAppointmentActions } = await importTs("../src/features/portal/portalPresentation.ts");
  const held = { status: "held", demo_confirmation_enabled: true };
  const historyOnly = { portal_available: true, online_confirmation_available: false };
  assert.deepEqual(portalAppointmentActions(held, historyOnly), { cancel: true, confirmDemo: false });
  assert.equal(portalAppointmentActions({ ...held, status: "booked" }, historyOnly).cancel, true);
  assert.equal(portalAppointmentActions(held, { ...historyOnly, online_confirmation_available: true }).confirmDemo, true);
  assert.equal(portalAppointmentActions({ ...held, demo_confirmation_enabled: false },
    { ...historyOnly, online_confirmation_available: true }).confirmDemo, false);
  assert.deepEqual(portalAppointmentActions(held, null), { cancel: false, confirmDemo: false });
});

test("disabled portal capabilities do not expose registration or booking", async () => {
  const { patientPortalOptions } = await importTs("../src/features/portal/portalPresentation.ts");
  assert.deepEqual(patientPortalOptions({ portal_available: false, registration_available: true, booking_available: true }),
    { signIn: false, register: false, link: false, book: false });
  assert.deepEqual(patientPortalOptions({ portal_available: true, registration_available: false, booking_available: false }),
    { signIn: true, register: false, link: false, book: false });
});

test("actual staff and patient clients reject the other audience's protected endpoints", async () => {
  globalThis.sessionStorage = { getItem: () => "test", removeItem() {}, setItem() {} };
  const { api } = await importTs("../src/shared/api/client.ts");
  const { portalApi } = await importTs("../src/features/portal/api.ts");
  let calls = 0;
  globalThis.fetch = async () => { calls++; return Response.json({}); };
  await assert.rejects(api("/api/v1/portal/me/"));
  await assert.rejects(api("/api/v1/staff/../portal/me/"));
  await assert.rejects(portalApi("../auth/me/"));
  assert.equal(calls, 0);
  await api("/api/v1/portal/recovery/12345678-1234-1234-1234-123456789abc/", { method: "POST" });
  assert.equal(calls, 1);
});
