import assert from "node:assert/strict";
import { test } from "node:test";

import { importTs } from "./load-ts.mjs";
const loadClient = () => importTs("../src/shared/api/client.ts");

function storageMock() {
  const entries = new Map();
  return {
    getItem: (key) => entries.get(key) ?? null,
    setItem: (key, value) => entries.set(key, String(value)),
    removeItem: (key) => entries.delete(key),
  };
}

test("parallel 401 responses share one rotating refresh request", async () => {
  globalThis.sessionStorage = storageMock();
  sessionStorage.setItem("hms.access", "old-access");
  sessionStorage.setItem("hms.refresh", "old-refresh");
  let refreshCount = 0;
  globalThis.fetch = async (url, init = {}) => {
    if (String(url).endsWith("/auth/refresh/")) {
      refreshCount += 1;
      await new Promise((resolve) => setTimeout(resolve, 15));
      return Response.json({ access: "new-access", refresh: "new-refresh" });
    }
    if (new Headers(init.headers).get("Authorization") === "Bearer new-access") {
      return Response.json({ ok: true });
    }
    return new Response(JSON.stringify({ detail: "expired" }), { status: 401 });
  };

  const client = await loadClient();
  const values = await Promise.all([client.api("/api/v1/one/"), client.api("/api/v1/two/")]);
  assert.deepEqual(values, [{ ok: true }, { ok: true }]);
  assert.equal(refreshCount, 1);
  assert.equal(sessionStorage.getItem("hms.refresh"), "new-refresh");
});

test("logout clears local tokens immediately and waits for server revocation", async () => {
  globalThis.sessionStorage = storageMock();
  sessionStorage.setItem("hms.access", "access-token");
  sessionStorage.setItem("hms.refresh", "refresh-token");
  let finishRequest;
  let sentBody;
  globalThis.fetch = async (_url, init) => {
    sentBody = JSON.parse(init.body);
    return new Promise((resolve) => { finishRequest = resolve; });
  };

  const client = await loadClient();
  let finished = false;
  const revocation = client.logout().then(() => { finished = true; });
  assert.equal(sessionStorage.getItem("hms.access"), null);
  assert.equal(sessionStorage.getItem("hms.refresh"), null);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(sentBody, { refresh: "refresh-token" });
  assert.equal(finished, false);
  finishRequest(Response.json({ detail: "revoked" }));
  await revocation;
  assert.equal(finished, true);
});

test("an unrecoverable 401 notifies the auth provider that the session expired", async () => {
  globalThis.sessionStorage = storageMock();
  sessionStorage.setItem("hms.access", "expired-access");
  sessionStorage.setItem("hms.refresh", "expired-refresh");
  let expiredEvent = false;
  globalThis.window = { dispatchEvent: (event) => { expiredEvent = event.type === "hms:session-expired"; } };
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: "expired" }), { status: 401 });

  const client = await loadClient();
  await assert.rejects(client.api("/api/v1/private/"));
  assert.equal(expiredEvent, true);
});

test("field validation errors from Django are shown instead of a generic HTTP status", async () => {
  globalThis.sessionStorage = storageMock();
  sessionStorage.setItem("hms.access", "access");
  globalThis.fetch = async () => Response.json({
    role: ["This role already has an overlapping assignment for that scope."],
  }, { status: 400 });

  const client = await loadClient();
  await assert.rejects(
    client.api("/api/v1/role-assignments/create/", { method: "POST", body: "{}" }),
    /role: This role already has an overlapping assignment for that scope\./,
  );
});

test("the shared login client loads server-provided superuser and staff context", async () => {
  globalThis.sessionStorage = storageMock();
  const requests = [];
  let identity = "root";
  globalThis.fetch = async (url, init = {}) => {
    requests.push({ url: String(url), init });
    if (String(url).endsWith("/auth/logout/")) return Response.json({});
    if (String(url).endsWith("/auth/login/")) return Response.json({ access: `access-${identity}`, refresh: `refresh-${identity}` });
    if (String(url).endsWith("/auth/me/")) {
      return Response.json(identity === "root"
        ? { username: "root", is_superuser: true, staff: null, facility: "A01", permissions: ["admin.write"], modules: [{ code: "admin", is_enabled: true }] }
        : { username: "doctor1", is_superuser: false, staff: { staff_code: "D100" }, facility: "B02", roles: [{ role: "Doctor" }], permissions: ["emr.read"], modules: [{ code: "emr", is_enabled: true }] });
    }
    throw new Error(`Unexpected request: ${url}`);
  };
  const client = await loadClient();
  await client.login("root", "existing-password");
  const superuserContext = await client.api("/api/v1/auth/me/");
  assert.equal(superuserContext.is_superuser, true);
  assert.equal(superuserContext.staff, null);
  assert.deepEqual(superuserContext.permissions, ["admin.write"]);
  identity = "doctor1";
  await client.login("doctor1", "staff-password");
  const staffContext = await client.api("/api/v1/auth/me/");
  assert.equal(staffContext.is_superuser, false);
  assert.equal(staffContext.facility, "B02");
  assert.deepEqual(staffContext.roles.map((row) => row.role), ["Doctor"]);
  assert.deepEqual(staffContext.permissions, ["emr.read"]);
  const profileRequests = requests.filter((request) => request.url.endsWith("/auth/me/"));
  assert.deepEqual(profileRequests.map((request) => new Headers(request.init.headers).get("X-Facility-Code")), [null, "A01", null, "B02"],
    "sign-in asks for the account's own branch, then every request names it");
});

test("facility-wide portal management omits department without changing ordinary requests", async () => {
  globalThis.sessionStorage = storageMock();
  sessionStorage.setItem("hms.access", "access");
  sessionStorage.setItem("hms.facility", "B31");
  const client = await loadClient();
  client.setStaffDepartment("MED");
  const seen = [];
  globalThis.fetch = async (_url, init) => {
    seen.push(new Headers(init.headers));
    return Response.json({});
  };
  await client.facilityApi("/api/v1/portal/accounts/1/lifecycle/suspend/");
  await client.api("/api/v1/portal/consents/1/withdraw/");
  assert.equal(seen[0].get("X-Facility-Code"), "B31");
  assert.equal(seen[0].has("X-Department-Code"), false);
  assert.equal(seen[1].get("X-Department-Code"), "MED");
});
