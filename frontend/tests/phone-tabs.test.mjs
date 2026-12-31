import assert from "node:assert/strict";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const { phoneTabs, sidebarGroups } = await importTs("../src/app/workspaceAccess.ts");
const person = ({ permissions = [], modules = [], roles = [] }) => ({
  username: "staff1", permissions, modules: modules.map((code) => ({ code, is_enabled: true })), staff: null,
  roles: roles.map((role) => ({ role })), facility: null, is_superuser: false,
});
const paths = (user) => phoneTabs(user).map(({ to }) => to);

test("the phone bar only offers pages that are in the person's own menu", () => {
  for (const user of [null, person({}), person({ roles: ["Cashier / billing", "Doctor"] }),
    person({ permissions: ["billing.read", "cashier.read", "appointments.read"], modules: ["billing", "cashier", "appointments"], roles: ["Cashier / billing"] })]) {
    const menu = sidebarGroups(user).flatMap(({ items }) => items.map(({ to }) => to));
    assert.ok(paths(user).every((to) => menu.includes(to)));
    assert.equal(new Set(paths(user)).size, paths(user).length);
  }
});

test("a role sees its own pages first, and never more than Home and three others", () => {
  const cashier = { permissions: ["billing.read", "cashier.read", "appointments.read", "patients.read", "registration.read", "emergency.read"],
    modules: ["billing", "cashier", "appointments", "registration", "emergency"] };
  assert.deepEqual(paths(person({ ...cashier, roles: ["Cashier / billing"] })).slice(0, 3), ["/", "/cashier", "/billing"]);
  assert.ok(!paths(person(cashier)).includes("/cashier"));
  assert.ok(paths(person({ ...cashier, roles: ["Cashier / billing"] })).length <= 4);
});

test("losing a permission or module removes the tab", () => {
  const base = { permissions: ["billing.read", "cashier.read"], modules: ["billing", "cashier"], roles: ["Cashier / billing"] };
  assert.deepEqual(paths(person(base)), ["/", "/cashier", "/billing"]);
  assert.deepEqual(paths(person({ ...base, modules: ["billing"] })), ["/", "/billing"]);
  assert.deepEqual(paths(person({ ...base, permissions: ["cashier.read"] })), ["/", "/cashier"]);
});
