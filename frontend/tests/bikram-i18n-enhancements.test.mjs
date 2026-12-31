import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import * as ts from "typescript";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ROOT = path.resolve(import.meta.dirname, "..");

function loadTs(relPath, extraMocks = {}) {
  const full = path.join(ROOT, relPath);
  const src = fs.readFileSync(full, "utf8");
  const { outputText } = ts.transpileModule(src, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
  });
  const mod = { exports: {} };
  const fn = new Function("exports", "require", "module", outputText);
  fn(mod.exports, (id) => {
    if (id in extraMocks) return extraMocks[id];
    if (id.endsWith("bsCalendarData") || id.endsWith("bsCalendarData.ts")) {
      return loadTs("src/shared/nepali/bsCalendarData.ts");
    }
    return require(id);
  }, mod);
  return mod.exports;
}

test("Bikram Sambat conversion matches authoritative Nepal calendar", () => {
  const bs = loadTs("src/shared/nepali/bikramSambat.ts");
  assert.deepEqual(bs.adIsoToBs("1918-04-13"), { year: 1975, month: 1, day: 1 });
  assert.deepEqual(bs.adIsoToBs("2026-12-31"), { year: 2083, month: 9, day: 16 });
  assert.deepEqual(bs.adIsoToBs("2026-07-17"), { year: 2083, month: 4, day: 1 });
  assert.equal(bs.bsToAdIso(1975, 1, 1), "1918-04-13");
  assert.equal(bs.bsToAdIso(2083, 9, 16), "2026-12-31");
  assert.equal(bs.bsToAdIso(2083, 4, 1), "2026-07-17");
  assert.equal(bs.bsToAdIso(2083, 3, 32), "2026-07-16");
  assert.equal(bs.bsToAdIso(2083, 9, 31), null);
  assert.equal(bs.bsFiscalYearForAd("2026-07-16"), "2082-83");
  assert.equal(bs.bsFiscalYearForAd("2026-07-17"), "2083-84");
  assert.equal(bs.bsPeriodForAd("2026-12-31"), "208309");
  assert.match(bs.formatBsDate("2026-12-31", "ne"), /२०८३-०९-१६/);
});

test("English and Nepali locale JSON dictionaries have exact key parity", () => {
  const en = JSON.parse(fs.readFileSync(path.join(ROOT, "src/shared/i18n/locales/en.json"), "utf8"));
  const ne = JSON.parse(fs.readFileSync(path.join(ROOT, "src/shared/i18n/locales/ne.json"), "utf8"));
  assert.deepEqual(Object.keys(en).sort(), Object.keys(ne).sort());
  for (const [k, v] of Object.entries(ne)) {
    assert.ok(typeof v === "string" && v.trim().length > 0, `Empty Nepali translation for ${k}`);
  }
});

test("Stores batch correction and Reports builder/digest API clients hit expected routes", async () => {
  const calls = [];
  const apiMock = (url, opts) => {
    calls.push({ url, method: opts?.method ?? "GET", body: opts?.body ? JSON.parse(opts.body) : null });
    return Promise.resolve({});
  };
  const storesApi = loadTs("src/features/stores/api.ts", { "../../shared/api/client": { api: apiMock } });
  const reportsApi = loadTs("src/features/reports/api.ts", { "../../shared/api/client": { api: apiMock } });

  await storesApi.requestBatchCorrection({ batch_id: "b1", mrp: "2.50", reason: "Typo" });
  await storesApi.decideBatchCorrection("c1", { approve: true, decision_note: "Verified" });
  await reportsApi.runCustomReport({ data_source: "census", columns: ["metric", "value"] });
  await reportsApi.createReportDigest({ name: "AM", report_key: "census", frequency: "daily", send_hour_nepal: 7, recipients: ["a@b.com"] });
  await reportsApi.sendReportDigestNow("d1");

  assert.equal(calls[0].url, "/api/v1/stores/batch-corrections/");
  assert.equal(calls[1].url, "/api/v1/stores/batch-corrections/c1/decide/");
  assert.equal(calls[2].url, "/api/v1/reports/custom-builder/run/");
  assert.equal(calls[3].url, "/api/v1/reports/digests/");
  assert.equal(calls[4].url, "/api/v1/reports/digests/d1/send-now/");
});
