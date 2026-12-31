import assert from "node:assert/strict";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const reportsPres = await importTs("../src/features/reports/presentation.ts");
const claimsPres = await importTs("../src/features/claims/presentation.ts");
const financePres = await importTs("../src/features/finance/presentation.ts");
const access = await importTs("../src/features/auth/access.ts");
const { sidebarGroups, dashboardShortcuts } = await importTs("../src/app/workspaceAccess.ts");

test("reports occupancy and HMIS CSV export formatting", () => {
  assert.equal(reportsPres.occupancyPercent(0, 0), "0%");
  assert.equal(reportsPres.occupancyPercent(3, 4), "75%");
  const csv = reportsPres.hmisExportToCsv({
    id: "1",
    export_number: "HMIS/2083-84/00001",
    fiscal_year: "2083-84",
    period: "208304",
    period_start: "2026-07-17",
    period_end: "2026-08-16",
    org_unit_code: "ORG-1",
    data_set_code: "DS-1",
    counts_json: { opd_visits: 12 },
    payload_json: {
      dataSet: "DS-1",
      completeDate: "2026-08-16",
      period: "208304",
      orgUnit: "ORG-1",
      dataValues: [{ dataElement: "DE_OPD", value: 12 }],
    },
    created_at: "2026-08-16T00:00:00Z",
    recorded_by_name: "Admin",
  });
  assert.match(csv, /HMIS\/2083-84\/00001,208304,ORG-1,DS-1,DE_OPD,,12/);
});

test("claims co-pay split, required document checklist, and remittance net", () => {
  assert.deepEqual(claimsPres.claimSplit("1000.00", "10"), {
    gross: "1000.00",
    copay: "100.00",
    claimed: "900.00",
  });
  assert.equal(claimsPres.claimSplit("1000.00", "120"), null);
  assert.deepEqual(claimsPres.missingRequiredDocs(["claim_form", "discharge_summary"], ["claim_form"]), ["discharge_summary"]);
  assert.equal(claimsPres.remittanceNet("900.00", "50.00", "90.00"), "760.00");
  assert.equal(claimsPres.remittanceNet("100.00", "60.00", "50.00"), null);
  assert.equal(claimsPres.claimStatusTone("settled"), "success");
  assert.equal(claimsPres.claimStatusTone("rejected"), "warning");
});

test("finance journal balance validation, doctor share TDS, and GL CSV export", () => {
  assert.equal(financePres.journalBalanced([{ account_id: "a", debit: "100", credit: "0" }]).ok, false);
  assert.equal(
    financePres.journalBalanced([
      { account_id: "a", debit: "100.00", credit: "0" },
      { account_id: "b", debit: "0", credit: "99.99" },
    ]).ok,
    false,
  );
  assert.deepEqual(
    financePres.journalBalanced([
      { account_id: "a", debit: "100.00", credit: "0" },
      { account_id: "b", debit: "0", credit: "100.00" },
    ]),
    { ok: true, debit: "100.00", credit: "100.00", reason: "" },
  );
  assert.deepEqual(financePres.doctorShareNet("1000.00", "40", "15"), {
    share: "400.00",
    tds: "60.00",
    net: "340.00",
  });
  const glCsv = financePres.glRowsToCsv([
    {
      journal_number: "JRN/2083-84/00001",
      entry_date: "2026-07-17",
      period: "Shrawan 2083",
      status: "posted",
      entry_description: "Test",
      account_code: "1010",
      account_name: "Cash",
      line_description: "Receipt",
      debit: "500.00",
      credit: "0.00",
    },
  ]);
  assert.match(glCsv, /JRN\/2083-84\/00001.*1010,Cash,Receipt,500\.00,0\.00/);
});

test("claims, finance, and reports routes and sidebar visibility respect modules and permissions", () => {
  const makeUser = (permissions, modules) => ({
    permissions,
    roles: [],
    modules: modules.map((code) => ({ code, is_enabled: true })),
  });
  const full = makeUser(
    ["claims.read", "finance.read", "reports.read"],
    ["claims", "finance", "reports"],
  );
  assert.equal(access.canOpenClaims(full), true);
  assert.equal(access.canOpenFinance(full), true);
  assert.equal(access.canOpenReports(full), true);

  const billingGroup = sidebarGroups(full).find((g) => g.title === "Billing")?.items.map((i) => i.label) ?? [];
  assert.deepEqual(billingGroup, ["Insurance claims", "Accounts & GL"]);
  const reportsGroup = sidebarGroups(full).find((g) => g.title === "Reports")?.items.map((i) => i.label) ?? [];
  assert.deepEqual(reportsGroup, ["Reports & HMIS"]);
  assert.equal(dashboardShortcuts(full).length, 3);

  const disabled = makeUser(["claims.read", "finance.read", "reports.read"], []);
  assert.equal(access.canOpenClaims(disabled), false);
  assert.equal(access.canOpenFinance(disabled), false);
  assert.equal(access.canOpenReports(disabled), false);
  assert.deepEqual(dashboardShortcuts(disabled), []);
});
