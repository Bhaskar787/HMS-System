import assert from "node:assert/strict";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const access = await importTs("../src/features/auth/access.ts");
const { sidebarGroups, dashboardShortcuts } = await importTs("../src/app/workspaceAccess.ts");
const presentation = await importTs("../src/features/platform/presentation.ts");

const userWith = (permissions, modules) => ({
  permissions,
  modules: modules.map((code) => ({ code, is_enabled: true })),
  roles: [],
  staff: null,
  facility: "A01",
});

test("platform workspace gates tabs and nav by both module flag and permission", () => {
  const full = userWith(
    ["outbox.read", "edge.read", "fhir.read", "ai_pilots.read"],
    ["outbox", "edge", "fhir", "ai_pilots"]
  );
  assert.equal(access.canOpenPlatform(full), true);
  assert.deepEqual(
    presentation.visiblePlatformTabs(full).map((t) => t.key),
    ["outbox", "edge", "fhir", "ai_pilots"]
  );
  assert.equal(presentation.resolveActivePlatformTab("fhir", presentation.visiblePlatformTabs(full)), "fhir");
  assert.equal(presentation.resolveActivePlatformTab("unknown", presentation.visiblePlatformTabs(full)), "outbox");

  const fhirOnly = userWith(["fhir.read", "outbox.read"], ["fhir"]);
  assert.deepEqual(presentation.visiblePlatformTabs(fhirOnly).map((t) => t.key), ["fhir"]);
  assert.equal(access.canOpenOutbox(fhirOnly), false);
  assert.equal(access.canOpenFhir(fhirOnly), true);

  const none = userWith(["outbox.read"], []);
  assert.equal(access.canOpenPlatform(none), false);
  assert.deepEqual(presentation.visiblePlatformTabs(none), []);

  const navLinks = sidebarGroups(full).flatMap((g) => g.items.map((i) => i.to));
  assert.ok(navLinks.includes("/platform"));
  assert.equal(dashboardShortcuts(full).filter((s) => s.label === "Platform & AI").length, 4);
});

test("ZPL helper extracts placeholders and strips command prefixes", () => {
  assert.deepEqual(
    presentation.extractZplPlaceholders("^XA^FD{{patient_name}} {{uhid}} {{patient_name}}^FS^XZ"),
    ["patient_name", "uhid"]
  );
  assert.equal(presentation.sanitizeZplPreviewInput("Asha^FDHACK~JR\n"), "Asha FDHACK JR");
});

test("downtime review validation requires note for rejections and conflicts", () => {
  assert.equal(presentation.missingReviewNote("commit", false, ""), null);
  assert.match(presentation.missingReviewNote("commit", true, " "), /Conflict detected/);
  assert.equal(presentation.missingReviewNote("commit", true, "Confirmed vitals"), null);
  assert.match(presentation.missingReviewNote("reject", false, ""), /review note/);
  assert.equal(presentation.missingReviewNote("reject", false, "Duplicate"), null);
});

test("FHIR bundle extractor safely handles non-bundle responses", () => {
  assert.deepEqual(presentation.bundleEntries({ resourceType: "CapabilityStatement" }), []);
  assert.deepEqual(
    presentation.bundleEntries({
      resourceType: "Bundle",
      entry: [{ resource: { resourceType: "Patient", id: "1" } }],
    }),
    [{ resourceType: "Patient", id: "1" }]
  );
});
