import assert from "node:assert/strict";
import { readFile, writeFile, rm } from "node:fs/promises";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const adminSource = new URL("../src/features/administration/rbacPresentation.ts", import.meta.url);
const componentSource = new URL("../src/features/administration/components/RBACMatrix.tsx", import.meta.url);

async function loadPresentation() {
  const source = await readFile(adminSource, "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
}

async function loadMatrix() {
  const source = (await readFile(componentSource, "utf8"))
    .replace('import { Button, Card, ConfirmDialog } from "../../../shared/components/ui";', 'const Button = ({ children, ...props }) => <button {...props}>{children}</button>; const Card = ({ children, ...props }) => <section {...props}>{children}</section>; const ConfirmDialog = ({ open, title, description, confirmLabel }) => open ? <div role="dialog"><h2>{title}</h2><p>{description}</p><button>{confirmLabel}</button></div> : null;')
    .replace('import FeedbackMessage from "../../../shared/components/FeedbackMessage";', 'const FeedbackMessage = ({ children, kind }) => <p role={kind === "error" ? "alert" : "status"}>{children}</p>;');
  const presentation = await readFile(adminSource, "utf8");
  const presentationFile = new URL("../src/features/administration/.rbacPresentation.test-runtime.mjs", import.meta.url);
  const testFile = new URL("../src/features/administration/components/.RBACMatrix.test-runtime.mjs", import.meta.url);
  const compiledPresentation = ts.transpileModule(presentation, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText.replace('from "../rbacPresentation"', 'from "../.rbacPresentation.test-runtime.mjs"');
  await Promise.all([writeFile(presentationFile, compiledPresentation), writeFile(testFile, compiled)]);
  try { return await import(`${testFile.href}?v=${Date.now()}`); }
  finally { await Promise.all([rm(testFile, { force: true }), rm(presentationFile, { force: true })]); }
}

test("role matrix renders read, write and approve grants grouped under module columns", async () => {
  const { RBACMatrix } = await loadMatrix();
  const admin = {
    loading: false, loadError: null,
    modules: [{ code: "registration", name: "Registration" }],
    matrix: [{ role: "Doctor", permissions: ["registration.read", "registration.write", "registration.approve"] }],
    selectedRole: "Doctor", roles: [{ name: "Doctor" }], permissionCodes: ["registration.read", "registration.write", "registration.approve"],
    editedPermissions: ["registration.read", "registration.write", "registration.approve"],
    onRoleSelect() {}, toggleRolePermission() {}, onSaveRolePermissions() {}, savingPermissions: false,
  };
  const markup = renderToStaticMarkup(createElement(RBACMatrix, { admin, canAdmin: true }));
  assert.match(markup, /Role permission matrix/);
  assert.match(markup, /Registration/);
  assert.match(markup, /R · W · A/);
  assert.match(markup, /Write \(create and update\)/);
  assert.match(markup, /There is no separate delete permission/);
});

test("permission change requires review and displays global impact warning", async () => {
  const { RBACMatrix } = await loadMatrix();
  const admin = {
    loading: false, loadError: null,
    modules: [{ code: "registration", name: "Registration" }],
    matrix: [{ role: "Doctor", permissions: ["registration.read"] }],
    selectedRole: "Doctor", roles: [{ name: "Doctor" }], permissionCodes: ["registration.read", "registration.write"],
    editedPermissions: ["registration.read", "registration.write"],
    onRoleSelect() {}, toggleRolePermission() {}, onSaveRolePermissions() {}, savingPermissions: false,
  };
  const markup = renderToStaticMarkup(createElement(RBACMatrix, { admin, canAdmin: true }));
  assert.match(markup, /Review and save permissions/);
  assert.match(markup, /These permission changes apply globally to every staff member assigned to this role/);
  assert.match(markup, /Review and save permissions/);
});

test("permission editor includes special permissions and expandable module controls", async () => {
  const { RBACMatrix } = await loadMatrix();
  const codes = ["registration.read", "registration.grant_patient_access", "registration.revoke_patient_access"];
  const admin = {
    loading: false, loadError: null, modules: [{ code: "registration", name: "Registration" }],
    matrix: [{ role: "Hospital administrator", permissions: codes }],
    selectedRole: "Hospital administrator", roles: [{ name: "Hospital administrator" }],
    permissionCodes: codes, editedPermissions: codes, savingPermissions: false,
    onRoleSelect() {}, toggleRolePermission() {}, onSaveRolePermissions() {},
  };
  const markup = renderToStaticMarkup(createElement(RBACMatrix, { admin, canAdmin: true }));
  assert.match(markup, /Expand all/);
  assert.match(markup, /Collapse all/);
  assert.match(markup, /registration\.grant_patient_access/);
  assert.match(markup, /registration\.revoke_patient_access/);
  assert.match(markup, /3 of 3 granted/);
  assert.match(markup, /<details/);
  assert.doesNotMatch(renderToStaticMarkup(createElement(RBACMatrix, { admin, canAdmin: false })), /Edit role permissions/);
});

test("role matrix provides loading, empty and error states", async () => {
  const { RBACMatrix } = await loadMatrix();
  const base = { modules: [], matrix: null, roles: [], permissionCodes: [], selectedRole: "", editedPermissions: [], onRoleSelect() {}, toggleRolePermission() {}, onSaveRolePermissions() {}, savingPermissions: false };
  assert.match(renderToStaticMarkup(createElement(RBACMatrix, { admin: { ...base, loading: true, loadError: null }, canAdmin: false })), /Loading roles and permissions/);
  assert.match(renderToStaticMarkup(createElement(RBACMatrix, { admin: { ...base, loading: false, loadError: "Request failed" }, canAdmin: false })), /Request failed/);
  assert.match(renderToStaticMarkup(createElement(RBACMatrix, { admin: { ...base, loading: false, loadError: null }, canAdmin: false })), /can’t view role permissions/);
});

test("assignment status reflects date and revocation state", async () => {
  const { assignmentStatus } = await loadPresentation();
  const row = { valid_from: "2026-12-16", valid_to: null, revoked_at: null };
  assert.equal(assignmentStatus(row, "2026-12-16"), "active");
  assert.equal(assignmentStatus({ ...row, valid_from: "2026-12-17" }, "2026-12-16"), "future-dated");
  assert.equal(assignmentStatus({ ...row, valid_to: "2026-12-15" }, "2026-12-16"), "expired");
  assert.equal(assignmentStatus({ ...row, revoked_at: "2026-12-16T00:00:00Z" }, "2026-12-16"), "revoked");
});

test("security-event metadata allowlist omits addresses and permission payloads", async () => {
  const { safeEventMetadata } = await loadPresentation();
  assert.deepEqual(safeEventMetadata({ role: "Doctor", department: "MED", remote_addr: "127.0.0.1", before: ["secret.read"], method: "POST" }), ["role: Doctor", "department: MED", "method: POST"]);
});

test("audit workspace provides separate routes, filters and private detail views", async () => {
  const root = new URL("../src/", import.meta.url);
  const [page, tabs, router] = await Promise.all([
    readFile(new URL("features/administration/pages/AuditWorkspacePage.tsx", root), "utf8"),
    readFile(new URL("features/administration/components/RBACWorkspaceTabs.tsx", root), "utf8"),
    readFile(new URL("app/router.tsx", root), "utf8"),
  ]);
  assert.match(router, /path: routes\.permissionHistory/);
  assert.match(router, /path: routes\.securityEvents/);
  assert.match(tabs, /user\.is_superuser/);
  assert.match(tabs, /facility_permissions/);
  assert.match(page, /authorizationScope\(user\)/);
  assert.match(page, /active = false/);
  assert.match(page, /Asia\/Kathmandu/);
  assert.match(page, /Clear filters/);
  assert.match(page, /View details/);
});

test("RBAC history screen is behind the existing admin read route guard", async () => {
  const source = await readFile(new URL("../src/app/router.tsx", import.meta.url), "utf8");
  assert.match(source, /PermissionRoute permission="admin\.read"/);
  assert.match(source, /path: routes\.matrix, element: <AdministrationPage \/>/);
});

test("RBAC history and revocation clients use existing API contracts", async () => {
  const url = new URL("../src/features/administration/api.ts", import.meta.url);
  const source = (await readFile(url, "utf8")).replace('import { api, facilityApi } from "../../shared/api/client";', "const api = (...args) => globalThis.__rbacApiMock(...args); const facilityApi = api;");
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  const api = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
  const calls = [];
  globalThis.__rbacApiMock = async (...args) => { calls.push(args); return []; };
  await api.fetchRolePermissionChanges();
  await api.fetchSecurityEvents();
  await api.saveRolePermissions("Doctor", ["emr.read"]);
  await api.revokeRole(42);
  assert.deepEqual(calls.map(([path, options]) => [path, options?.method]), [
    ["/api/v1/role-permission-changes/", undefined],
    ["/api/v1/security-events/", undefined],
    ["/api/v1/roles/Doctor/permissions/", "PUT"],
    ["/api/v1/role-assignments/42/", "DELETE"],
  ]);
  assert.deepEqual(JSON.parse(calls[2][1].body), { permissions: ["emr.read"] });
  delete globalThis.__rbacApiMock;
});
