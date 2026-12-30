import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";

const panel = await readFile(new URL("../src/features/emr/LaboratoryPanel.tsx", import.meta.url), "utf8");
const visit = await readFile(new URL("../src/features/emr/VisitPage.tsx", import.meta.url), "utf8");

test("laboratory workspace is integrated into the clinical visit", () => {
  assert.match(visit, /LaboratoryPanel/);
  assert.match(panel, /encounter_id: encounter\.id/);
  assert.match(panel, /patient_id: encounter\.patient_id/);
  assert.match(panel, /hasPermission\(user, "laboratory\.order_place"\)/);
});

test("clinical catalogue and private report downloads remain encounter scoped", () => {
  assert.match(panel, /orders\/encounters\/\$\{encounter\.id\}\/catalogue\//);
  assert.match(panel, /orders\/encounters\/\$\{encounter\.id\}\/reports\//);
  assert.match(panel, /getLabPdf\(`orders\/encounters\/\$\{encounterId\}\/reports\/\$\{row\.id\}\/pdf\//);
});
