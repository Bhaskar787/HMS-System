import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

test("appointment filters omit unset values", async () => {
  const source = (await readFile(new URL("../src/features/scheduling/api.ts", import.meta.url), "utf8"))
    .replace('import { api } from "../../shared/api/client";', 'const api = (path) => Promise.resolve(path);');
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  const { fetchAppointmentPage, fetchFreeSlotRange } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
  assert.equal(await fetchAppointmentPage({ date: undefined, department_code: "", patient_q: " Sita " }),
    "/api/v1/scheduling/appointments/?patient_q=Sita");
  assert.equal(await fetchAppointmentPage({}), "/api/v1/scheduling/appointments/");
  assert.equal(await fetchFreeSlotRange(7, "2026-12-21"),
    "/api/v1/scheduling/slots/free-range/?practitioner_id=7&date_from=2026-12-21&days=14");
});

test("appointment page includes requested page and preserves filters", async () => {
  const source = (await readFile(new URL("../src/features/scheduling/api.ts", import.meta.url), "utf8"))
    .replace('import { api } from "../../shared/api/client";', 'const api = (path) => Promise.resolve(path);');
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
  const { fetchAppointmentPage } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
  assert.equal(await fetchAppointmentPage({ page: 2, status: "booked" }),
    "/api/v1/scheduling/appointments/?status=booked&page=2");
});

test("staff booking forwards the caller's idempotency key", async () => {
  const source = (await readFile(new URL("../src/features/scheduling/api.ts", import.meta.url), "utf8"))
    .replace('import { api } from "../../shared/api/client";', 'const api = (path, init) => Promise.resolve({path, init});');
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
  const { bookAppointment } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
  const result = await bookAppointment({ patient_id: "example", slot_id: 7 }, "test-key");
  assert.equal(result.init.headers["Idempotency-Key"], "test-key");
  assert.deepEqual(JSON.parse(result.init.body), { patient_id: "example", slot_id: 7 });
});
