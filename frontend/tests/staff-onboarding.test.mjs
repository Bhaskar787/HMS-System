import assert from "node:assert/strict";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

test("password confirmation and account statuses are presented consistently", async () => {
  const { passwordsMatch, staffAccountLabel } = await importTs("../src/features/auth/credentialPresentation.ts");
  assert.equal(passwordsMatch("new", "different"), false);
  assert.equal(passwordsMatch("new", "new"), true);
  assert.equal(staffAccountLabel("pending_activation", true, true), "Pending activation");
  assert.equal(staffAccountLabel("invitation_expired", true, true), "Invitation expired");
  assert.equal(staffAccountLabel("email_delivery_failed", true, true), "Email delivery failed");
  assert.equal(staffAccountLabel("suspended", false, false), "Suspended");
});

test("invitation exchange does not create a normal staff session", async () => {
  const values = new Map();
  globalThis.sessionStorage = { getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)), removeItem: key => values.delete(key) };
  globalThis.window = new EventTarget();
  const { login, staffSession } = await importTs("../src/shared/api/client.ts");
  globalThis.fetch = async () => Response.json({ setup_authorization: "setup.test", expires_in: 900 });
  assert.equal(await login("staff", "invite.test"), "setup.test");
  assert.equal(staffSession.hasSession(), false);
  globalThis.fetch = async url => Response.json(String(url).endsWith("/auth/me/")
    ? { facility: "B02" } : { access: "access", refresh: "refresh" });
  assert.equal(await login("staff", "normal"), null);
  assert.equal(staffSession.hasSession(), true);
});
