import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

async function loadPatientApi() {
  const url = new URL("../src/features/patients/api.ts", import.meta.url);
  const source = (await readFile(url, "utf8")).replace(
    'import { api } from "../../shared/api/client";',
    "const api = (...args) => globalThis.__patientApiMock(...args);",
  );
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
}

test("patient search passes query and server pagination and consumes the paginated response", async () => {
  const calls = [];
  globalThis.__patientApiMock = async (...args) => { calls.push(args); return { count: 44, page: 2, page_size: 20, next: "?page=3", previous: "?page=1", results: [{ id: "patient-2", uhid: "A01-0000002-9" }] }; };
  const api = await loadPatientApi();
  const result = await api.searchPatients("Ram Rai", 2, 20);
  assert.equal(calls[0][0], "/api/v1/patients/search/?q=Ram%20Rai&page=2&page_size=20");
  assert.equal(result.count, 44);
  assert.equal(result.results[0].id, "patient-2");
});

test("patient profile reads and edits use UUID detail endpoint and allowed demographic patch", async () => {
  const calls = [];
  globalThis.__patientApiMock = async (...args) => { calls.push(args); return { id: "patient-uuid", uhid: "A01-0000002-9" }; };
  const api = await loadPatientApi();
  await api.fetchPatient("patient-uuid");
  const patch = { name: "Updated Name", name_local: "स्थानीय", sex: "F", dob: "1990-01-01", category: 3 };
  await api.updatePatient("patient-uuid", patch);
  assert.equal(calls[0][0], "/api/v1/patients/patient-uuid/");
  assert.equal(calls[1][0], "/api/v1/patients/patient-uuid/");
  assert.equal(calls[1][1].method, "PATCH");
  assert.deepEqual(JSON.parse(calls[1][1].body), patch);
});

test("patient directory serializes only supported filters against the collection endpoint", async () => {
  const calls = [];
  globalThis.__patientApiMock = async (...args) => {
    calls.push(args);
    return { count: 1, next: null, previous: null, page: 1, page_size: 20, results: [] };
  };
  const api = await loadPatientApi();
  const response = await api.fetchPatientDirectory({
    search: "Bhaskar Rai", gender: "M", date_from: "2026-12-01", date_to: "2026-12-17",
    ordering: "-registration_date", page: 2, page_size: 50,
  });
  assert.equal(calls[0][0], "/api/v1/patients/?search=Bhaskar+Rai&gender=M&date_from=2026-12-01&date_to=2026-12-17&ordering=-registration_date&page=2&page_size=50");
  assert.equal(response.page_size, 20);
});

test("patient directory supports an unfiltered first page without a search term", async () => {
  const calls = [];
  globalThis.__patientApiMock = async (...args) => { calls.push(args); return {}; };
  const api = await loadPatientApi();
  await api.fetchPatientDirectory({ page: 1, page_size: 20 });
  assert.equal(calls[0][0], "/api/v1/patients/?page=1&page_size=20");
});
