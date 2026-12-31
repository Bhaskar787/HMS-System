import assert from "node:assert/strict";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const { identifierKind, signInErrorMessage } = await importTs("../src/features/auth/signInIdentifier.ts");

test("what is typed decides the sign-in step", () => {
  for (const value of ["9800000001", " 98000-00001 ", "+977 9800000001", "9779700000001", "009779800000001", "९८०००००००१"]) {
    assert.equal(identifierKind(value), "mobile", value);
  }
  for (const value of ["98000", "doctor", "itadmin", "asha.98", "9800000001x", "dr@hospital", "1001", "0123456789"]) {
    assert.equal(identifierKind(value), "username", value);
  }
  for (const value of ["980000000", "98000000011", "+97798000", "+1 202 555 0100"]) {
    assert.equal(identifierKind(value), "incomplete-mobile", value);
  }
});

test("a wrong username and a wrong password read the same", () => {
  const expected = "That username or password isn’t right. Check both and try again.";
  assert.equal(signInErrorMessage(new Error("No active account found with the given credentials")), expected);
  assert.equal(signInErrorMessage(new Error("Invalid account or credentials.")), expected);
  assert.equal(signInErrorMessage(new Error("Cannot reach the hospital service.")), "Cannot reach the hospital service.");
});

test("the department menu appears only when there is a choice", async () => {
  const { hasDepartmentChoice } = await importTs("../src/features/auth/access.ts");
  const med = { code: "MED", name: "Medicine" }, lab = { code: "LAB", name: "Laboratory" };
  assert.equal(hasDepartmentChoice(null), false);
  assert.equal(hasDepartmentChoice({ operational_departments: [], facility_wide_scope: true }), false);
  assert.equal(hasDepartmentChoice({ operational_departments: [med], facility_wide_scope: false }), false);
  assert.equal(hasDepartmentChoice({ operational_departments: [med], facility_wide_scope: true }), true);
  assert.equal(hasDepartmentChoice({ operational_departments: [med, lab], facility_wide_scope: false }), true);
});

function installBrowser() {
  const values = new Map();
  globalThis.sessionStorage = { getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)), removeItem: key => values.delete(key) };
  globalThis.window = new EventTarget();
  return values;
}

test("sign-in never reuses the previous person's branch or department", async () => {
  const values = installBrowser();
  const { login, getFacility, getStaffDepartment, setStaffDepartment } = await importTs("../src/shared/api/client.ts");
  values.set("hms.facility", "OLD"); setStaffDepartment("OLD-DEPT");
  let seen;
  globalThis.fetch = async (url, init) => {
    if (String(url).endsWith("/auth/login/")) return Response.json({ access: "a", refresh: "r" });
    seen = new Headers(init.headers);
    return Response.json({ facility: "B02" });
  };
  await login("nurse", "password");
  assert.equal(seen.has("X-Facility-Code"), false);
  assert.equal(seen.has("X-Department-Code"), false);
  assert.equal(getFacility(), "B02");
  assert.equal(getStaffDepartment(), null);
});

test("an account without a branch, or a failed lookup, leaves no session and is revoked", async () => {
  for (const [answer, message] of [
    [() => Response.json({ facility: null }), /isn’t linked to an active hospital branch/],
    [() => Response.json({ detail: "down" }, { status: 503 }), /./],
  ]) {
    installBrowser();
    const { login, staffSession } = await importTs("../src/shared/api/client.ts");
    const calls = [];
    globalThis.fetch = async url => {
      const path = new URL(String(url)).pathname; calls.push(path);
      if (path.endsWith("/auth/login/")) return Response.json({ access: "a", refresh: "r" });
      return path.endsWith("/auth/me/") ? answer() : Response.json({});
    };
    await assert.rejects(login("staff", "password"), message);
    assert.equal(staffSession.hasSession(), false);
    assert.ok(calls.some(path => path.endsWith("/auth/logout/")));
  }
});

test("staff return to the page they asked for; patient paths are ignored", async () => {
  const { staffReturnPath } = await importTs("../src/app/routePaths.ts");
  assert.equal(staffReturnPath({ from: { pathname: "/appointments", search: "?day=1", hash: "" } }), "/appointments?day=1");
  for (const state of [null, {}, { from: "/portal/book" }, { from: null }]) assert.equal(staffReturnPath(state), "/");
});
