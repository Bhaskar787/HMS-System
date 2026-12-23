import assert from "node:assert/strict";
import { readFile, writeFile, rm } from "node:fs/promises";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const adminSource = new URL("../src/features/administration/rbacPresentation.ts", import.meta.url);
const componentSource = new URL("../src/features/administration/components/RBACMatrix.tsx", import.meta.url);
const historySource = new URL("../src/features/administration/components/AccessAuditHistory.tsx", import.meta.url);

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

async function loadAuditHistoryView() {
  let source = await readFile(historySource, "utf8");
  source = source.replace('import { Card } from "../../../shared/components/ui";', 'const Card = ({ children, ...props }) => <section {...props}>{children}</section>;')
    .replace('import FeedbackMessage from "../../../shared/components/FeedbackMessage";', 'const FeedbackMessage = ({ children, kind }) => <p role={kind === "error" ? "alert" : "status"}>{children}</p>;')
    .replace('import { fetchRolePermissionChanges, fetchSecurityEvents, type RolePermissionChange, type SecurityEvent } from "../api";', 'const fetchRolePermissionChanges = (...args) => globalThis.__auditChanges(...args); const fetchSecurityEvents = (...args) => globalThis.__auditEvents(...args);')
    .replace('from "../rbacPresentation"', 'from "../.rbacPresentation.audit-runtime.mjs"');
  const historyFile = new URL("../src/features/administration/components/.AccessAuditHistory.test-runtime.mjs", import.meta.url);
  const presentationFile = new URL("../src/features/administration/.rbacPresentation.audit-runtime.mjs", import.meta.url);
  const presentation = await readFile(adminSource, "utf8");
  await Promise.all([
    writeFile(historyFile, ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText),
    writeFile(presentationFile, ts.transpileModule(presentation, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText),
  ]);
  try { return await import(`${historyFile.href}?v=${Date.now()}`); }
  finally { await Promise.all([rm(historyFile, { force: true }), rm(presentationFile, { force: true })]); }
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

test("permission history and security-event views show empty and populated states without sensitive event metadata", async () => {
  const { AccessAuditHistoryView } = await loadAuditHistoryView();
  const base = { facilityCode: "C03", changesLoading: false, eventsLoading: false, changesError: "", eventsError: "", changes: [], events: [] };
  const empty = renderToStaticMarkup(createElement(AccessAuditHistoryView, base));
  assert.match(empty, /No permission changes have been recorded/);
  assert.match(empty, /No security events are available/);
  assert.match(empty, /facility C03/);
  const loading = renderToStaticMarkup(createElement(AccessAuditHistoryView, { ...base, changesLoading: true, eventsLoading: true }));
  assert.match(loading, /Loading permission history/);
  assert.match(loading, /Loading security events/);
  const failed = renderToStaticMarkup(createElement(AccessAuditHistoryView, { ...base, changesError: "network unavailable", eventsError: "forbidden" }));
  assert.match(failed, /Could not load permission history: network unavailable/);
  assert.match(failed, /Could not load security events: forbidden/);
  assert.doesNotMatch(failed, /No permission changes have been recorded|No security events are available/);
  const populated = renderToStaticMarkup(createElement(AccessAuditHistoryView, {
    ...base,
    changes: [{ role: "Doctor", changed_by: "admin", scope: "global", permissions_before: ["emr.read"], permissions_after: ["emr.read", "emr.write"], changed_at: "2026-12-16T10:00:00Z" }],
    events: [{ id: 7, facility: "C03", actor: "admin", action: "rbac.assignment.created", resource_type: "role_assignment", resource_id: "42", result: "success", remote_addr: null, metadata: { role: "Doctor", remote_addr: "10.0.0.1", before: ["private"] }, created_at: "2026-12-16T10:00:00Z" }],
  }));
  assert.match(populated, /Doctor/);
  assert.match(populated, /\+ 1 grants/);
  assert.match(populated, /rbac\.assignment\.created/);
  assert.doesNotMatch(populated, /10\.0\.0\.1|private/);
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
