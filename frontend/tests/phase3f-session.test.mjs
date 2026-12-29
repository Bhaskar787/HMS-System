import assert from "node:assert/strict";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

function storage() {
  const values = new Map();
  return { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key) };
}
function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
const denied = () => Response.json({ detail: "Expired" }, { status: 401 });
async function setup() {
  globalThis.sessionStorage = storage();
  globalThis.window = new EventTarget();
  const { createSessionClient } = await importTs("../src/shared/api/session.ts");
  const staff = createSessionClient({ accessKey: "staff.a", refreshKey: "staff.r", expiredEvent: "staff.expired",
    contextHeaders: () => ({ "X-Facility-Code": "A01" }) });
  const patient = createSessionClient({ accessKey: "patient.a", refreshKey: "patient.r", expiredEvent: "patient.expired" });
  staff.save({ access: "sa", refresh: "sr" });
  patient.save({ access: "pa", refresh: "pr" });
  return { staff, patient };
}

test("each audience shares its own refresh and late 401 uses the rotated access", async () => {
  const { staff, patient } = await setup();
  const late = deferred();
  const refreshes = [];
  globalThis.fetch = async (url, init) => {
    const path = new URL(url).pathname;
    const headers = new Headers(init.headers);
    if (path.endsWith("/auth/refresh/")) {
      const token = JSON.parse(init.body).refresh;
      refreshes.push(token);
      await tick();
      return Response.json({ access: token + "-new-a", refresh: token + "-new-r" });
    }
    const token = headers.get("Authorization");
    if (path.endsWith("/late/") && token === "Bearer sa") { await late.promise; return denied(); }
    if (["Bearer sa", "Bearer pa"].includes(token)) return denied();
    assert.equal(headers.has("X-Facility-Code"), !token?.includes("pr"));
    return Response.json({ ok: true });
  };
  const delayed = staff.request("/api/v1/late/");
  await Promise.all([staff.request("/api/v1/a/"), staff.request("/api/v1/b/"),
    patient.request("/api/v1/portal/me/"), patient.request("/api/v1/portal/appointments/")]);
  late.resolve();
  await delayed;
  assert.deepEqual(refreshes.sort(), ["pr", "sr"]);
  assert.equal(sessionStorage.getItem("staff.r"), "sr-new-r");
  assert.equal(sessionStorage.getItem("patient.r"), "pr-new-r");
  globalThis.fetch = async (url, init) => {
    if (new URL(url).pathname.endsWith("/refresh/")) {
      assert.equal(JSON.parse(init.body).refresh, "sr-new-r");
      return Response.json({ access: "second", refresh: "second-r" });
    }
    return new Headers(init.headers).get("Authorization") === "Bearer second" ? Response.json({}) : denied();
  };
  await staff.request("/api/v1/a/");
});

test("failed refresh invalidates only its audience and retries at most once", async () => {
  const { staff, patient } = await setup();
  let expired = 0, refreshes = 0, calls = 0;
  window.addEventListener("staff.expired", () => expired++);
  globalThis.fetch = async url => {
    if (String(url).endsWith("/refresh/")) { refreshes++; return Response.json({ access: "new", refresh: "new-r" }); }
    calls++; return denied();
  };
  await assert.rejects(staff.request("/api/v1/private/"));
  assert.equal(refreshes, 1); assert.equal(calls, 2); assert.equal(expired, 1);
  assert.equal(staff.hasSession(), false); assert.equal(patient.hasSession(), true);
});

test("public requests, permission denial, throttling and network failures never refresh or replay", async () => {
  const { staff, patient } = await setup();
  let calls = 0;
  globalThis.fetch = async (_url, init) => {
    calls++;
    assert.equal(new Headers(init.headers).has("Authorization"), false);
    assert.equal(new Headers(init.headers).has("X-Facility-Code"), false);
    return denied();
  };
  await assert.rejects(patient.request("/api/v1/portal/otp/verify/", { method: "POST" }, { public: true }));
  assert.equal(calls, 1);
  for (const status of [403, 409, 429, 503]) {
    calls = 0;
    globalThis.fetch = async () => { calls++; return Response.json({ detail: "Unavailable" }, { status }); };
    await assert.rejects(staff.request("/api/v1/appointments/", { method: "POST" }));
    assert.equal(calls, 1);
  }
  calls = 0;
  globalThis.fetch = async () => { calls++; throw new Error("offline"); };
  await assert.rejects(staff.request("/api/v1/appointments/", { method: "POST" }), /Cannot reach/);
  assert.equal(calls, 1);
  assert.equal(staff.hasSession(), true); assert.equal(patient.hasSession(), true);
});

test("logout clears immediately and revokes a refresh rotated during logout", async () => {
  const { staff, patient } = await setup();
  const refresh = deferred(), started = deferred();
  const revocations = [];
  globalThis.fetch = async (url, init) => {
    if (String(url).endsWith("/refresh/")) { started.resolve(); return refresh.promise; }
    if (String(url).endsWith("/logout/")) { revocations.push(JSON.parse(init.body).refresh); return Response.json({}); }
    return denied();
  };
  const request = staff.request("/api/v1/me/");
  const rejected = assert.rejects(request);
  await started.promise;
  const logout = staff.logout();
  assert.equal(staff.hasSession(), false); assert.equal(patient.hasSession(), true);
  await assert.rejects(staff.request("/api/v1/me/"));
  refresh.resolve(Response.json({ access: "rotated-a", refresh: "rotated-r" }));
  await Promise.all([logout, rejected]);
  assert.deepEqual(revocations, ["rotated-r"]);
  assert.equal(staff.hasSession(), false);
});

test("late profile and refresh failures cannot overwrite a newer session", async () => {
  const { staff } = await setup();
  const profile = deferred(), refresh = deferred(), started = deferred();
  globalThis.fetch = async url => {
    if (String(url).endsWith("/refresh/")) { started.resolve(); return refresh.promise; }
    if (String(url).endsWith("/profile/")) return profile.promise;
    return denied();
  };
  const oldProfile = assert.rejects(staff.request("/api/v1/profile/"));
  const oldRefresh = assert.rejects(staff.request("/api/v1/private/"));
  await started.promise;
  staff.save({ access: "new-a", refresh: "new-r" });
  profile.resolve(Response.json({ name: "old" }));
  refresh.resolve(denied());
  await Promise.all([oldProfile, oldRefresh]);
  assert.equal(sessionStorage.getItem("staff.a"), "new-a");
  assert.equal(sessionStorage.getItem("staff.r"), "new-r");
});

test("context changes reject stale responses and logout failures are reported even with portal disabled", async () => {
  const { staff, patient } = await setup();
  const profile = deferred();
  globalThis.fetch = async () => profile.promise;
  const stale = assert.rejects(staff.request("/api/v1/me/"));
  staff.resetRequests();
  profile.resolve(Response.json({}));
  await stale;
  globalThis.fetch = async (url, init) => {
    assert.match(String(url), /\/api\/v1\/auth\/logout\/$/);
    assert.equal(JSON.parse(init.body).refresh, "pr");
    throw new Error("offline");
  };
  const logout = patient.logout();
  assert.equal(patient.hasSession(), false);
  await assert.rejects(logout, /Cannot reach/);
  assert.equal(staff.hasSession(), true);
});

test("unsafe destinations and caller-provided authorization headers cannot leak credentials", async () => {
  const { staff } = await setup();
  let calls = 0;
  globalThis.fetch = async (_url, init) => {
    calls++;
    assert.equal(init.redirect, "error");
    assert.equal(new Headers(init.headers).has("Authorization"), false);
    return Response.json({});
  };
  for (const path of ["https://evil.test/api/v1/", "//evil.test/", "/api/v1/../../secret", "/api/v1/\\evil"]) {
    await assert.rejects(staff.request(path, {}, { public: true }));
  }
  assert.equal(calls, 0);
  await staff.request("/api/v1/public/", { headers: { Authorization: "Bearer injected" } }, { public: true });
  assert.equal(calls, 1);
});

test("private report PDF responses reject invalid content and discard late bytes after logout", async () => {
  const { patient } = await setup();
  const path = "/api/v1/portal/lab-reports/00000000-0000-0000-0000-000000000001/pdf/";
  const options = { responseType: "pdf" };
  globalThis.fetch = async (_url, init) => {
    assert.equal(new Headers(init.headers).get("Authorization"), "Bearer pa");
    assert.equal(init.cache, "no-store");
    return Response.json({});
  };
  await assert.rejects(patient.request(path, {}, options), /report file is unavailable/);

  const bytes = deferred();
  const reading = deferred();
  globalThis.fetch = async () => ({
    ok: true,
    status: 200,
    headers: new Headers({ "Content-Type": "application/pdf" }),
    blob: () => { reading.resolve(); return bytes.promise; },
  });
  const stale = assert.rejects(patient.request(path, {}, options));
  await reading.promise;
  patient.clear();
  bytes.resolve(new Blob(["%PDF-"], { type: "application/pdf" }));
  await stale;
});
