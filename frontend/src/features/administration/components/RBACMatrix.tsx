import { useState } from "react";
import type { useAdministration } from "../useAdministration";
import { permissionGrantLabel } from "../rbacPresentation";
import { Button, Card, ConfirmDialog } from "../../../shared/components/ui";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";

type Admin = ReturnType<typeof useAdministration>;

export function RBACMatrix({ admin, canAdmin }: { admin: Admin; canAdmin: boolean }) {
  const [confirmSave, setConfirmSave] = useState(false);
  const modules = admin.modules;
  if (admin.loading && !admin.matrix) return <Card><p role="status">Loading roles and permissions…</p></Card>;
  if (admin.loadError && !admin.matrix) return <Card><FeedbackMessage kind="error">{admin.loadError}</FeedbackMessage></Card>;
  if (!admin.matrix) return <Card><p className="hint">You can’t view role permissions with your current access.</p></Card>;

  const selectedPermissions = admin.matrix.find((row) => row.role === admin.selectedRole)?.permissions ?? [];
  const hasChanges = [...new Set([...selectedPermissions, ...admin.editedPermissions])].some(
    (code) => selectedPermissions.includes(code) !== admin.editedPermissions.includes(code),
  );

  return <section className="rbac-sections">
    <Card className="rbac-matrix-wrap">
      <div className="rbac-section-heading"><div><h2>Role permission matrix</h2><p>Current grants for each predefined role. Facility scope and enabled modules still apply.</p></div></div>
      <p className="lead">Read views information. Write allows creating and updating records. Approve allows approval actions. There is no separate delete permission.</p>
      <p className="rbac-matrix-scroll-hint">Scroll horizontally to compare modules. Role names remain fixed for reference.</p>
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
    </Card>
    {canAdmin && <Card>
      <h2>Edit role permissions</h2>
      <label className="form-field">Role<select value={admin.selectedRole} onChange={(event) => admin.onRoleSelect(event.target.value)}>
        {admin.roles.map((role) => <option key={role.name} value={role.name}>{role.name}</option>)}
      </select></label>
      <p className="hint">Permission changes affect every current and future holder of this role, at the next API request. Global edits require a system superuser.</p>
      {admin.selectedRole === "Doctor" && <p className="clinical-role-help"><strong>Doctor self setup:</strong> <code>appointments.manage_own_setup</code>, an active Doctor assignment and the Appointments module are required for the doctor’s personal setup. Facility-wide setup requires <code>admin.write</code>.</p>}
      <div className="permission-editor">{modules.map((module) => {
        const options = admin.permissionCodes.filter((code) => code.startsWith(`${module.code}.`));
        return options.length ? <fieldset key={module.code}><legend>{module.name}</legend>
          {["read", "write", "approve", "manage_own_setup"].map((action) => {
            const code = `${module.code}.${action}`;
            if (!options.includes(code)) return null;
            return <label key={code} className="check-option"><input type="checkbox" checked={admin.editedPermissions.includes(code)} onChange={(event) => admin.toggleRolePermission(code, event.target.checked)} /><span>{permissionGrantLabel(code)}</span></label>;
          })}
        </fieldset> : null;
      })}</div>
      {hasChanges && <FeedbackMessage kind="notice">Review the changes and confirm before saving. These permission changes apply globally to every staff member assigned to this role.</FeedbackMessage>}
      <Button type="button" disabled={!hasChanges || admin.savingPermissions} onClick={() => setConfirmSave(true)}>{admin.savingPermissions ? "Saving permissions…" : "Review and save permissions"}</Button>
      <ConfirmDialog open={confirmSave} title="Apply these role permission changes?" description="These permission changes apply globally to every staff member assigned to this role. The change will be recorded in permission history." confirmLabel={admin.savingPermissions ? "Saving…" : "Apply changes"} onConfirm={() => { setConfirmSave(false); void admin.onSaveRolePermissions(); }} onCancel={() => setConfirmSave(false)} />
    </Card>}
    {admin.loadError && <FeedbackMessage kind="error">Some administration data could not be loaded: {admin.loadError}</FeedbackMessage>}
  </section>;
}
