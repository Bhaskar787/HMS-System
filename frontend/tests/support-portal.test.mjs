import assert from "node:assert/strict";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const supportView = await importTs("../src/features/support/presentation.ts");
const portalView = await importTs("../src/features/portal/portalPresentation.ts");
const access = await importTs("../src/features/auth/access.ts");
const { sidebarGroups } = await importTs("../src/app/workspaceAccess.ts");

function makeUser(permissions, enabledModules) {
  return {
    permissions,
    facility_permissions: [],
    roles: [],
    facility: "H01",
    staff: { staff_code: "S1", full_name: "Staff", facility: "H01", department: null },
    modules: enabledModules.map((code) => ({ code, is_enabled: true })),
  };
}

test("support workspace sections and sidebar gating follow module switches and permissions", () => {
  const nurse = makeUser(["dietary.read", "dietary.write", "cssd.read"], ["dietary", "cssd"]);
  assert.deepEqual(
    supportView.visibleSupportSections(nurse).map((s) => s.key),
    ["cssd", "dietary"],
  );
  assert.equal(supportView.canWriteSupportSection(nurse, "dietary"), true);
  assert.equal(supportView.canWriteSupportSection(nurse, "cssd"), false);
  assert.equal(access.canOpenSupport(nurse), true);

  const hasSupportLink = (u) =>
    sidebarGroups(u).some((g) => g.items.some((item) => item.to === "/support"));
  assert.equal(hasSupportLink(nurse), true);
  assert.equal(hasSupportLink(makeUser(["cssd.read"], [])), false);
  assert.equal(hasSupportLink(makeUser([], ["cssd", "dietary"])), false);
});

test("housekeeping status transitions and badge tones follow workflow order", () => {
  assert.equal(supportView.nextHousekeepingStatus("pending"), "in_progress");
  assert.equal(supportView.nextHousekeepingStatus("in_progress"), "completed");
  assert.equal(supportView.nextHousekeepingStatus("completed"), "verified");
  assert.equal(supportView.nextHousekeepingStatus("verified"), null);
  assert.equal(supportView.badgeToneForStatus("sterile"), "success");
  assert.equal(supportView.badgeToneForStatus("failed"), "warning");
  assert.equal(supportView.badgeToneForStatus("issued"), "info");
});

test("portal P3 capabilities gate queue, payments, share links, and tele-consultation join", () => {
  const fullCaps = {
    portal_available: true,
    online_confirmation_available: true,
    queue_available: true,
    billing_available: true,
    deposits_available: false,
  };
  assert.deepEqual(portalView.portalP3Sections(fullCaps), {
    queue: true,
    payments: true,
    shareLinks: true,
  });

  const disabledCaps = {
    portal_available: false,
    online_confirmation_available: false,
    queue_available: true,
    billing_available: true,
    deposits_available: true,
  };
  assert.deepEqual(portalView.portalP3Sections(disabledCaps), {
    queue: false,
    payments: false,
    shareLinks: false,
  });

  assert.equal(portalView.isInvoicePayable("250.00", true), true);
  assert.equal(portalView.isInvoicePayable("0.00", true), false);
  assert.equal(portalView.isInvoicePayable("250.00", false), false);

  const openAppt = {
    status: "booked",
    demo_confirmation_enabled: false,
    teleconsult_status: "live",
    teleconsult_can_join: true,
  };
  assert.equal(portalView.canJoinTeleconsult(openAppt, fullCaps), true);

  const closedAppt = { ...openAppt, teleconsult_can_join: false };
  assert.equal(portalView.canJoinTeleconsult(closedAppt, fullCaps), false);
});
