import test from "node:test";
import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import { importTs, loadTs } from "./load-ts.mjs";

globalThis.crypto ??= webcrypto;
const data = new Map();
globalThis.sessionStorage = {
  getItem: k => data.get(k) ?? null,
  setItem: (k, v) => data.set(k, v),
  removeItem: k => data.delete(k),
};
const path = new URL("../src/shared/api/bookingIntent.ts", import.meta.url);

test("retries and reloads reuse a key without storing patient payload", async () => {
  const api = await importTs(path);
  const payload = { patient_id: "synthetic-sensitive-id", slot_id: 12 };
  const key = await api.bookingKey("staff:A01", payload);
  assert.equal(await api.bookingKey("staff:A01", payload), key);
  const reload = await import(await loadTs(path));
  assert.equal(await reload.bookingKey("staff:A01", payload), key);
  assert.ok(!JSON.stringify([...data]).includes(payload.patient_id));
  assert.notEqual(await reload.bookingKey("staff:B02", payload), key);
  assert.notEqual(await reload.bookingKey("staff:A01", { ...payload, slot_id: 13 }), key);
});

test("successful booking clears the retry key", async () => {
  const api = await importTs(path);
  const key = await api.bookingKey("patient:test", 8);
  await api.clearBookingKey("patient:test", 8);
  assert.notEqual(await api.bookingKey("patient:test", 8), key);
});
