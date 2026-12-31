import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const access = await importTs("../src/features/auth/access.ts");
const rad = await importTs("../src/features/radiology/presentation.ts");
const bb = await importTs("../src/features/blood_bank/presentation.ts");
const hr = await importTs("../src/features/hr/presentation.ts");

test("module and permission guards gate radiology, blood bank, and HR", () => {
  const user = (moduleCode, permission, enabled = true) => ({
    permissions: [permission],
    modules: [{ code: moduleCode, is_enabled: enabled }],
  });

  for (const action of ["read", "order", "perform", "approve", "configure"]) {
    assert.equal(access.canOpenRadiology(user("radiology", `radiology.${action}`)), true);
  }
  assert.equal(access.canOpenRadiology(user("radiology", "radiology.read", false)), false);
  assert.equal(access.canOpenRadiology(user("radiology", "laboratory.read")), false);

  for (const action of ["read", "request", "write", "approve", "transfuse", "configure"]) {
    assert.equal(access.canOpenBloodBank(user("blood_bank", `blood_bank.${action}`)), true);
  }
  assert.equal(access.canOpenBloodBank(user("blood_bank", "blood_bank.read", false)), false);
  assert.equal(access.canOpenBloodBank(user("blood_bank", "radiology.read")), false);

  for (const action of ["read", "write", "approve", "configure", "roster", "attendance_ingest", "payroll_run", "payroll_approve"]) {
    assert.equal(access.canOpenHr(user("hr", `hr.${action}`)), true);
  }
  assert.equal(access.canOpenHr(user("hr", "hr.read", false)), false);
  assert.equal(access.canOpenHr(user("hr", "admin.read")), false);
});

test("radiology presentation helpers gate lifecycle, dose summary, and PACS link", () => {
  assert.equal(rad.canCancelOrder("ordered"), true);
  assert.equal(rad.canCancelOrder("completed"), false);
  assert.equal(rad.canPerformMpps("scheduled"), true);
  assert.equal(rad.canDraftReport("completed"), true);
  assert.equal(rad.canDraftReport("authorised"), false);
  assert.equal(rad.canAddAddendum({ status: "authorised", report: { status: "authorised" } }), true);
  assert.equal(rad.canAddAddendum({ status: "reported", report: { status: "draft" } }), false);
  assert.equal(rad.formatDoseSummary({ kvp: "120", mas: "250", ctdi_vol: null, dlp: "600", dap: null }), "120 kVp · 250 mAs · DLP 600");

  const order = { pacs_links: [{ viewer_url: "https://pacs.local/view?uid=1.2.3" }] };
  assert.equal(rad.pacsViewerHref(order, true), "https://pacs.local/view?uid=1.2.3");
  assert.equal(rad.pacsViewerHref(order, false), null);
});

test("blood bank presentation helpers enforce TTI clearance and expiry counts", () => {
  assert.equal(bb.bloodGroupLabel("O", "neg"), "O-");
  assert.equal(bb.bloodGroupLabel("AB", "pos"), "AB+");
  assert.equal(bb.componentTypeLabel("prbc"), "PRBC");

  assert.equal(bb.canReleaseUnit({ status: "quarantined", tti_status: "cleared" }), true);
  assert.equal(bb.canReleaseUnit({ status: "quarantined", tti_status: "reactive" }), false);

  const req = { component_type: "prbc", status: "pending" };
  assert.equal(bb.canCrossmatchUnit({ status: "available", tti_status: "cleared", component_type: "prbc" }, req), true);
  assert.equal(bb.canCrossmatchUnit({ status: "quarantined", tti_status: "reactive", component_type: "prbc" }, req), false);
  assert.equal(bb.canCrossmatchUnit({ status: "available", tti_status: "cleared", component_type: "ffp" }, req), false);

  assert.deepEqual(
    bb.expiryAlertCounts({ expired: [1], days_7: [2, 3], days_14: [], days_30: [4] }),
    { expired: 1, days_7: 2, days_14: 0, days_30: 1, total: 4 },
  );
});

test("HR presentation helpers check clearance blockers and payrun progression", () => {
  assert.equal(hr.formatPayPeriod(2026, 6), "2026-06");
  assert.equal(hr.nextPayrunAction("draft"), "calculate");
  assert.equal(hr.nextPayrunAction("calculated"), "approve");
  assert.equal(hr.nextPayrunAction("approved"), "finalise");
  assert.equal(hr.nextPayrunAction("finalised"), null);

  const baseClearance = {
    status: "in_progress",
    active_privilege_count: 0,
    privileges_revoked: true,
    handover_completed: true,
    assets_returned: true,
    accounts_settled: true,
  };
  assert.equal(hr.clearanceReady(baseClearance), true);
  assert.equal(hr.clearanceReady({ ...baseClearance, active_privilege_count: 1 }), false);
  assert.equal(hr.clearanceReady({ ...baseClearance, accounts_settled: false }), false);
});

test("frontend routing and navigation wire radiology, blood bank, and HR", async () => {
  const routerSrc = await readFile(new URL("../src/app/router.tsx", import.meta.url), "utf8");
  const navSrc = await readFile(new URL("../src/app/workspaceAccess.ts", import.meta.url), "utf8");
  const layoutSrc = await readFile(new URL("../src/app/AuthenticatedLayout.tsx", import.meta.url), "utf8");
  for (const symbol of ["RadiologyRoute", "BloodBankRoute", "HrRoute"]) {
    assert.match(routerSrc, new RegExp(symbol));
  }
  for (const routeKey of ["routes.radiology", "routes.bloodBank", "routes.hr"]) {
    assert.match(navSrc, new RegExp(routeKey));
    assert.match(layoutSrc, new RegExp(routeKey));
  }
});
