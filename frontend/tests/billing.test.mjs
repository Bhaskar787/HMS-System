import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { importTs } from "./load-ts.mjs";

const money = await importTs("../src/features/billing/presentation.ts");
const { settlementText } = await importTs("../src/features/ipd/presentation.ts");
const { sidebarGroups } = await importTs("../src/app/workspaceAccess.ts");
const cash = (amount) => ({ method: "cash", amount, reference: "" });

test("amounts are added in whole paisa", () => {
  assert.equal(money.paisa("0.1") + money.paisa("0.20"), 30);
  for (const wrong of ["", "1.234", "1,000", "abc", "1e3", "."]) assert.equal(money.paisa(wrong), null);
  assert.deepEqual([5, 1250, -30, 100000].map(money.amount), ["0.05", "12.50", "-0.30", "1000.00"]);
  assert.equal(money.tenderTotal([cash("0.10"), cash("0.20")]), 30);
  assert.equal(money.tenderTotal([cash("10"), cash("")]), null);
});

test("amounts are written with Nepali grouping", () => {
  assert.deepEqual(["0", "999.5", "1000.00", "123456.78", "12345678.00", "-1500.00"].map(money.rupees),
    ["Rs 0.00", "Rs 999.50", "Rs 1,000.00", "Rs 1,23,456.78", "Rs 1,23,45,678.00", "-Rs 1,500.00"]);
});

test("a payment above the balance needs a decision, and only cash goes without a reference", () => {
  assert.equal(money.tenderProblem([cash("100")], "100.00", false), "");
  assert.match(money.tenderProblem([cash("100.01")], "100.00", false), /Only Rs 100.00 is due/);
  assert.equal(money.tenderProblem([cash("100.01")], "100.00", true), "");
  assert.match(money.tenderProblem([{ method: "card", amount: "5", reference: " " }], "100.00", false), /reference/);
  assert.match(money.tenderProblem([cash("0")], "100.00", false), /above zero/);
});

test("the state of an invoice follows its balance", () => {
  const state = (change) => money.invoiceState({ status: "finalised", total: "100.00", credited: "0.00", balance: "0.00", credit_approved: "0.00", ...change }).label;
  assert.equal(state({ status: "draft", balance: "100.00" }), "Draft");
  assert.equal(state({ balance: "10.00" }), "Unpaid");
  assert.equal(state({ balance: "10.00", credit_approved: "9.99" }), "Unpaid");
  assert.equal(state({ balance: "10.00", credit_approved: "10.00" }), "On approved credit");
  assert.equal(state({}), "Paid");
  assert.equal(state({ credited: "100.00" }), "Cancelled by credit note");
  assert.equal(state({ balance: "-5.00" }), "To give back");
});

test("a draft says what stops it", () => {
  const line = { description: "X-ray", problem: "No price is set for XRAY." };
  assert.deepEqual(money.draftProblems({ lines: [line, { ...line, problem: "" }], discount_needs_approval: false }), ["X-ray: No price is set for XRAY."]);
  assert.equal(money.draftProblems({ lines: [], discount_needs_approval: true }).length, 1);
});

test("the gate pass text names what is open", () => {
  const row = { basis: "", is_clear: false, unbilled: 0, due: "0.00", credit: "0.00" };
  assert.equal(settlementText({ ...row, unbilled: 1, due: "5.00" }), "1 charge is not billed yet and Rs 5.00 is due.");
  assert.match(settlementText(row), /switched off/);
  assert.equal(settlementText({ ...row, basis: "paid" }), "The bill is paid.");
});

test("the menu shows billing and cashier by module and permission", () => {
  const user = (permissions, ...modules) => ({ permissions, roles: [], modules: modules.map((code) => ({ code, is_enabled: true })) });
  const items = (person) => sidebarGroups(person).find((group) => group.title === "Billing")?.items.map((item) => item.label) ?? [];
  assert.deepEqual(items(user(["billing.read", "cashier.read"], "billing", "cashier")), ["Billing", "Cashier"]);
  assert.deepEqual(items(user(["billing.read", "cashier.read"], "cashier")), ["Cashier"]);
  assert.deepEqual(items(user(["ipd.read"], "billing", "cashier")), []);
});

test("every request that moves money carries an idempotency key", async () => {
  for (const [file, calls] of [["cashier", ["takePayment", "payRefund"]], ["deposits", ["receiveDeposit", "applyDeposit", "keepAsDeposit"]], ["billing", ["addDeskCharge"]]]) {
    const source = await readFile(new URL(`../src/features/${file}/api.ts`, import.meta.url), "utf8");
    for (const name of calls) assert.match(source, new RegExp(`${name} = [^=]*key: string\\)[^=]*=>[^=]*, key\\);`), name);
  }
});
