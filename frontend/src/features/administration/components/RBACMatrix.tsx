import { useState } from "react";
import type { useAdministration } from "../useAdministration";
import { permissionGrantLabel } from "../rbacPresentation";
import { Button, Card, ConfirmDialog } from "../../../shared/components/ui";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";

type Admin = ReturnType<typeof useAdministration>;

export function RBACMatrix({ admin, canAdmin }: { admin: Admin; canAdmin: boolean }) {
  const [confirmSave, setConfirmSave] = useState(false);
  const [expanded, setExpanded] = useState<string[]>([]);
  const [selectedModule, setSelectedModule] = useState("__all__");
  const modules = admin.modules;
  if (admin.loading && !admin.matrix) return <Card><p role="status">Loading roles and permissions…</p></Card>;
  if (admin.loadError && !admin.matrix) return <Card><FeedbackMessage kind="error">{admin.loadError}</FeedbackMessage></Card>;
  if (!admin.matrix) return <Card><p className="hint">You can’t view role permissions with your current access.</p></Card>;

  const selectedPermissions = admin.matrix.find((row) => row.role === admin.selectedRole)?.permissions ?? [];
  const hasChanges = [...new Set([...selectedPermissions, ...admin.editedPermissions])].some(
    (code) => selectedPermissions.includes(code) !== admin.editedPermissions.includes(code),
  );
  const groups = [...new Set(admin.permissionCodes.map(code => code.split(".")[0]))].map(code => ({
    code,
    name: modules.find(module => module.code === code)?.name ?? code,
    permissions: admin.permissionCodes.filter(permission => permission.startsWith(code + ".")).sort(),
  })).sort((a, b) => a.name.localeCompare(b.name));
  const focusedModule = selectedModule === "__all__" ? null : modules.find((module) => module.code === selectedModule) ?? null;
  const focusedPermissions = focusedModule
    ? admin.permissionCodes.filter((code) => code.startsWith(`${focusedModule.code}.`)).sort()
    : [];

  function toggleGroup(code: string) {
    setExpanded(current => current.includes(code) ? current.filter(item => item !== code) : [...current, code]);
  }

  return <section className="rbac-sections">
    <Card className="rbac-matrix-wrap">
      <div className="rbac-section-heading">
        <div><h2>Role permission matrix</h2><p>Current grants for each predefined role. Facility scope and enabled modules still apply.</p></div>
        <label className="form-field rbac-module-filter">Module view<select value={selectedModule} onChange={(event) => setSelectedModule(event.target.value)}>
          <option value="__all__">All modules (overview)</option>
          {modules.map((module) => <option key={module.code} value={module.code}>{module.name}</option>)}
        </select></label>
      </div>
      <p className="lead">Read views information. Write allows creating and updating records. Approve allows approval actions. There is no separate delete permission.</p>
      {focusedModule ? (
        focusedPermissions.length ? (
          <div className="rbac-matrix-scroll">
            <table className="rbac-matrix-table">
              <thead><tr><th scope="col">Role</th>{focusedPermissions.map((code) => <th key={code} title={code} scope="col">{permissionGrantLabel(code)}</th>)}</tr></thead>
              <tbody>{admin.matrix.map((row) => <tr key={row.role}><th scope="row">{row.role}</th>{focusedPermissions.map((code) => {
                const granted = row.permissions.includes(code);
                return <td key={code} className={granted ? "grant" : "empty"}>{granted ? "Granted" : "—"}</td>;
              })}</tr>)}</tbody>
            </table>
          </div>
        ) : <p className="hint">No explicit actions are registered for {focusedModule.name}.</p>
      ) : (
        <>
          <p className="rbac-matrix-scroll-hint">Scroll horizontally to compare modules, or pick one module above to inspect every granular action.</p>
          <div className="rbac-matrix-scroll">
            <table className="rbac-matrix-table">
              <colgroup><col className="rbac-role-column" />{modules.map((module) => <col key={module.code} className="rbac-module-column" />)}</colgroup>
              <thead><tr><th scope="col">Role</th>{modules.map((module) => <th key={module.code} title={module.code} scope="col">{module.name}</th>)}</tr></thead>
              <tbody>{admin.matrix.map((row) => <tr key={row.role}><th scope="row">{row.role}</th>{modules.map((module) => {
                const grants = ["read", "write", "approve", "manage_own_setup", "recover_account"].filter((action) => row.permissions.includes(`${module.code}.${action}`));
                return <td key={module.code} className={grants.length ? "grant" : "empty"}>{grants.length ? grants.map((action) => action === "manage_own_setup" ? "Own setup" : action[0].toUpperCase()).join(" · ") : "—"}</td>;
              })}</tr>)}</tbody>
            </table>
          </div>
        </>
      )}
    </Card>
    {canAdmin && <Card>
      <h2>Edit role permissions</h2>
      <div className="role-permission-controls"><label className="form-field">Role<select value={admin.selectedRole} onChange={(event) => admin.onRoleSelect(event.target.value)}>
        {admin.roles.map((role) => <option key={role.name} value={role.name}>{role.name}</option>)}
      </select></label>
        <div className="permission-expand-actions">
          <Button type="button" variant="secondary" disabled={expanded.length === groups.length} onClick={() => setExpanded(groups.map(group => group.code))}>Expand all</Button>
          <Button type="button" variant="secondary" disabled={!expanded.length} onClick={() => setExpanded([])}>Collapse all</Button>
        </div>
      </div>
      <p className="hint">Permission changes affect every current and future holder of this role, at the next API request. Global edits require a system superuser.</p>
      {admin.selectedRole === "Doctor" && <p className="clinical-role-help"><strong>Doctor self setup:</strong> <code>appointments.manage_own_setup</code>, an active Doctor assignment and the Appointments module are required for the doctor’s personal setup. Facility-wide setup requires <code>admin.write</code>.</p>}
      <p className="hint">Expand a module to review its permissions. Changes are saved only after review and confirmation.</p>
      <div className="permission-editor-scroll" role="region" aria-label="Role permission list" tabIndex={0}>
      <div className="permission-groups">{groups.map(group => {
        const open = expanded.includes(group.code);
        const granted = group.permissions.filter(code => admin.editedPermissions.includes(code)).length;
        return <details key={group.code} open={open} className="permission-group">
          <summary onClick={event => { event.preventDefault(); toggleGroup(group.code); }}>
            <strong>{group.name}</strong><span>{granted} of {group.permissions.length} granted</span>
          </summary>
          <fieldset><legend className="sr-only">{group.name} permissions</legend>
            {group.permissions.map(code => <label key={code} className="check-option">
              <input type="checkbox" checked={admin.editedPermissions.includes(code)} onChange={(event) => admin.toggleRolePermission(code, event.target.checked)} />
              <span>{permissionGrantLabel(code)}<small>{code}</small></span>
            </label>)}
          </fieldset>
        </details>;
      })}</div>
      </div>
      {hasChanges && <FeedbackMessage kind="notice">Review the changes and confirm before saving. These permission changes apply globally to every staff member assigned to this role.</FeedbackMessage>}
      <Button type="button" disabled={!hasChanges || admin.savingPermissions} onClick={() => setConfirmSave(true)}>{admin.savingPermissions ? "Saving permissions…" : "Review and save permissions"}</Button>
      <ConfirmDialog open={confirmSave} title="Apply these role permission changes?" description="These permission changes apply globally to every staff member assigned to this role. The change will be recorded in permission history." confirmLabel={admin.savingPermissions ? "Saving…" : "Apply changes"} onConfirm={() => { setConfirmSave(false); void admin.onSaveRolePermissions(); }} onCancel={() => setConfirmSave(false)} />
    </Card>}
    {admin.loadError && <FeedbackMessage kind="error">Some administration data could not be loaded: {admin.loadError}</FeedbackMessage>}
  </section>;
}
