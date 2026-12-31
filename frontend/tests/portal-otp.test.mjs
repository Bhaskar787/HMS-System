import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";
import { importTs } from "./load-ts.mjs";

async function load(name, replacements = []) {
  let source = await readFile(new URL("../src/features/portal/" + name, import.meta.url), "utf8");
  if (name === "api.ts") {
    const presentation = await readFile(new URL("../src/features/portal/portalPresentation.ts", import.meta.url), "utf8");
    const js = ts.transpileModule(presentation, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
    source = source.replace('"./portalPresentation"', `"data:text/javascript;base64,${Buffer.from(js).toString("base64")}"`);
  }
  for (const [from, to] of replacements) source = source.replaceAll(from, to);
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
}

test("patient payloads contain mobile and consent without passwords", async () => {
  const { otpPayload } = await load("otpPresentation.ts");
  const values = { phone: "9800000001", name: "Test", sex: "F", dob: "1990-01-01",
    uhid: "A01-0000001-7", ticket: "ticket", consent: true };
  assert.deepEqual(otpPayload("login", values), { phone: values.phone });
  assert.deepEqual(otpPayload("register", values), { phone: values.phone, name: "Test", sex: "F", dob: values.dob, consent: true });
  assert.deepEqual(otpPayload("link", values), { phone: values.phone, uhid: values.uhid, consent: true, recovery_ticket: "ticket" });
});

test("resend and expiry use server intervals", async () => {
  const { timedChallenge, otpTiming } = await load("otpPresentation.ts");
  const challenge = timedChallenge({ challenge_id: "id", expires_in: 300, resend_after: 60 }, 1000);
  assert.deepEqual(otpTiming(challenge, 1000), { remaining: 60, expired: false });
  assert.deepEqual(otpTiming(challenge, 61000), { remaining: 0, expired: false });
  assert.deepEqual(otpTiming(challenge, 301000), { remaining: 0, expired: true });
});

test("OTP requests and verification omit stored bearer credentials", async () => {
  const api = await importTs("../src/features/portal/api.ts");
  const originalFetch = globalThis.fetch;
  const originalStorage = globalThis.sessionStorage;
  const calls = [];
  globalThis.sessionStorage = { getItem: key => key.startsWith("hms.portal.") ? null : "staff-token" };
  globalThis.fetch = async (url, init) => {
    calls.push({ url, headers: init.headers, body: JSON.parse(init.body) });
    return new Response(JSON.stringify({ challenge_id: "id" }), { status: 200 });
  };
  try {
    await api.requestPortalOtp("login", { phone: "9800000001" });
    await api.verifyPortalOtp("login", "id", "123456");
    assert.match(calls[0].url, /portal\/login\/$/);
    assert.match(calls[1].url, /portal\/otp\/verify\/$/);
    assert.equal(calls[0].headers.has("Authorization"), false);
    assert.equal(calls[1].headers.has("Authorization"), false);
    assert.deepEqual(calls[1].body, { purpose: "login", challenge_id: "id", code: "123456" });
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.sessionStorage = originalStorage;
  }
});

test("patient form supports accessible OTP entry and guarded submissions", async () => {
  const form = await readFile(new URL("../src/features/portal/PortalAuthForm.tsx", import.meta.url), "utf8");
  assert.match(form, /autoComplete="one-time-code"/);
  const exchange = await readFile(new URL("../src/features/portal/usePatientOtp.ts", import.meta.url), "utf8");
  assert.match(exchange, /inFlight\.current/);
  assert.match(form, /role="alert"/);
  assert.doesNotMatch(form, /type="password"/);
  const staff = await readFile(new URL("../src/features/auth/LoginPage.tsx", import.meta.url), "utf8");
  assert.match(staff, /current-password/);
});
