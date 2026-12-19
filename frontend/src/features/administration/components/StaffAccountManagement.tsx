import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import * as Dialog from "@radix-ui/react-dialog";
import { toast } from "sonner";
import { routes } from "../../../app/routePaths";
import {
  assignRole, createDepartment, createStaffAccount, createStaffPasswordResetLink,
  fetchAssignments, fetchDepartments, fetchRoles, fetchStaffAccounts, resendStaffSetupLink,
  revokeRole, setStaffAccountActive, updateStaffProfile,
  type DepartmentChoice, type RoleAssignment, type RoleName, type StaffAccount,
} from "../api";
import type { useAdministration } from "../useAdministration";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { Button, Card, ConfirmDialog, SelectInput, TextInput } from "../../../shared/components/ui";

type Admin = ReturnType<typeof useAdministration>;
type Props = { admin: Admin };
type ConfirmAction = { kind: "status"; staff: StaffAccount } | { kind: "revoke"; assignment: RoleAssignment } | null;

function PasswordLinkDialog({ value, onClose }: { value: string; onClose: () => void }) {
  if (!value) return null;
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(value);
      toast.success("Link copied");
    } catch {
      toast.error("Could not copy link. Select and copy it manually.");
    }
  }
  return <Dialog.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
    <Dialog.Portal>
      <Dialog.Overlay className="password-link-overlay" />
      <Dialog.Content className="password-link-dialog">
        <div className="password-link-header">
          <Dialog.Title className="password-link-title">Password link ready</Dialog.Title>
          <Dialog.Description className="password-link-description">Share this time-limited link with the staff member through an approved secure channel. HMS does not email links.</Dialog.Description>
        </div>
        <div className="password-link-field">
          <label htmlFor="staff-password-link">One-time password link</label>
          <TextInput id="staff-password-link" readOnly value={value} onFocus={(event) => event.currentTarget.select()} />
        </div>
        <div className="password-link-footer">
          <Dialog.Close asChild><Button variant="secondary" type="button">Close</Button></Dialog.Close>
          <Button type="button" onClick={() => void copyLink()}>Copy link</Button>
        </div>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}

function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section className="dialog staff-modal" role="dialog" aria-modal="true" aria-label={title}>
      <div className="staff-modal-heading"><h2>{title}</h2><button className="staff-modal-close" type="button" aria-label="Close" onClick={onClose}>×</button></div>
      {children}
    </section>
  </div>;
}

export function StaffAccountManagement({ admin }: Props) {
  const { staffCode } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const [rows, setRows] = useState<StaffAccount[]>([]);
  const [roles, setRoles] = useState<RoleName[]>([]);
  const [departments, setDepartments] = useState<DepartmentChoice[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [assignTarget, setAssignTarget] = useState<StaffAccount | null>(null);
  const [menuTarget, setMenuTarget] = useState<StaffAccount | null>(null);
  const [menuPosition, setMenuPosition] = useState({ top: 0, left: 0 });
  const [editTarget, setEditTarget] = useState<StaffAccount | null>(null);
  const [confirmAction, setConfirmAction] = useState<ConfirmAction>(null);
  const [resetTarget, setResetTarget] = useState<StaffAccount | null>(null);
  const [setupUrl, setSetupUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [staffCodeInput, setStaffCodeInput] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [designation, setDesignation] = useState("");
  const [phone, setPhone] = useState("");
  const [department, setDepartment] = useState("");
  const [role, setRole] = useState("");
  const [assignmentRole, setAssignmentRole] = useState("");
  const [assignmentDepartment, setAssignmentDepartment] = useState("");
  const [validFrom, setValidFrom] = useState("");
  const [validTo, setValidTo] = useState("");
  const [departmentCode, setDepartmentCode] = useState("");
  const [departmentName, setDepartmentName] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [staffRows, roleRows, departmentRows] = await Promise.all([fetchStaffAccounts(), fetchRoles(), fetchDepartments()]);
      setRows(staffRows);
      setRoles(roleRows);
      setDepartments(departmentRows);
      setRole((current) => current || roleRows[0]?.name || "");
      setAssignmentRole((current) => current || roleRows[0]?.name || "");
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not load facility staff.");
    } finally { setLoading(false); }
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => { void load(); }, 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  const currentStaff = useMemo(() => rows.find((item) => item.staff_code === staffCode), [rows, staffCode]);
  const visibleRows = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    if (!normalized) return rows;
    return rows.filter((row) => [row.full_name, row.staff_code, row.username, row.email, row.designation]
      .some((value) => value?.toLocaleLowerCase().includes(normalized)));
  }, [query, rows]);
  const staffAssignments = useMemo(() => admin.assignments.filter((item) => item.staff_code === staffCode), [admin.assignments, staffCode]);
  const isCreateRoute = location.pathname === routes.staffCreate;

  function toggleRowMenu(item: StaffAccount, button: HTMLButtonElement) {
    if (menuTarget?.staff_code === item.staff_code) { setMenuTarget(null); return; }
    const rect = button.getBoundingClientRect();
    const menuWidth = 195;
    const leftOfButton = rect.left - menuWidth - 8;
    setMenuPosition({
      top: Math.max(8, Math.min(rect.top, window.innerHeight - 220)),
      left: leftOfButton >= 8 ? leftOfButton : Math.min(rect.right + 8, window.innerWidth - menuWidth - 8),
    });
    setMenuTarget(item);
  }

  async function createAccount(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const result = await createStaffAccount({ staff_code: staffCodeInput.trim(), username: username.trim(), email: email.trim(), full_name: fullName.trim(), designation: designation.trim(), phone: phone.trim(), department, role });
      setSetupUrl(`${window.location.origin}/setup-password#token=${encodeURIComponent(result.setup_token)}`);
      navigate(routes.staff, { replace: true });
      setStaffCodeInput(""); setUsername(""); setEmail(""); setFullName(""); setDesignation(""); setPhone(""); setDepartment("");
      await load();
      toast.success(`Staff account created for ${result.username}`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not create staff account"); toast.error(reason instanceof Error ? reason.message : "Could not create staff account"); }
    finally { setBusy(false); }
  }

  async function saveProfile(event: FormEvent) {
    event.preventDefault(); if (!editTarget) return; setBusy(true);
    try {
      await updateStaffProfile(editTarget.staff_code, { full_name: fullName.trim(), email: email.trim(), phone: editTarget.phone, designation: designation.trim() });
      await load(); setEditTarget(null); toast.success("Staff profile updated");
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not update staff profile"); }
    finally { setBusy(false); }
  }

  async function submitRole(event: FormEvent) {
    event.preventDefault(); if (!assignTarget) return; setBusy(true);
    try {
      await assignRole({ staff_code: assignTarget.staff_code, role: assignmentRole, ...(assignmentDepartment ? { department: assignmentDepartment } : {}), ...(validFrom ? { valid_from: validFrom } : {}), valid_to: validTo || null });
      admin.setAssignments(await fetchAssignments());
      await admin.refreshAccess?.();
      setAssignTarget(null); setAssignmentDepartment(""); setValidFrom(""); setValidTo("");
      toast.success(`${assignmentRole} assigned to ${assignTarget.full_name}`);
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not assign role"); }
    finally { setBusy(false); }
  }

  async function addDepartment(event: FormEvent) {
    event.preventDefault();
    try {
      const created = await createDepartment({ code: departmentCode.trim().toUpperCase(), name: departmentName.trim(), is_clinical: true });
      setDepartments((current) => [...current, created].sort((a, b) => a.code.localeCompare(b.code)));
      setDepartment(created.code); setDepartmentCode(""); setDepartmentName(""); toast.success(`${created.name} department added`);
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not create department"); }
  }

  async function issuePasswordLink(item: StaffAccount) {
    try {
      const result = item.must_change_password ? await resendStaffSetupLink(item.staff_code) : await createStaffPasswordResetLink(item.staff_code);
      setSetupUrl(`${window.location.origin}/setup-password#token=${encodeURIComponent(result.setup_token)}`);
      await load(); toast.success(item.must_change_password ? "Password setup link created" : "Password reset link created");
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not create password link"); }
  }

  async function confirmSensitiveAction() {
    if (!confirmAction) return; setBusy(true);
    try {
      if (confirmAction.kind === "status") {
        const item = confirmAction.staff;
        await setStaffAccountActive(item.staff_code, !item.is_active);
        toast.success(item.is_active ? "Staff login deactivated" : "Staff login reactivated");
        await load();
        await admin.refreshAccess?.();
      } else {
        const item = confirmAction.assignment;
        await revokeRole(item.id);
        admin.setAssignments(await fetchAssignments());
        await admin.refreshAccess?.();
        toast.success(`${item.role} role revoked from ${item.staff_name}`);
      }
      setConfirmAction(null);
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Action could not be completed"); }
    finally { setBusy(false); }
  }

  function openEdit(item: StaffAccount) {
    setEditTarget(item); setFullName(item.full_name); setEmail(item.email); setDesignation(item.designation); setDepartment(item.department ?? "");
  }

  if (staffCode) {
    if (loading) return <Card><p>Loading staff profile…</p></Card>;
    if (!currentStaff) return <Card><h2>Staff profile not found</h2><p>This staff account is not available in the current facility.</p><Link to={routes.staff}>Back to staff</Link></Card>;
    return <div className="page-stack">
      <div className="staff-profile-back"><Link to={routes.staff}>← Back to staff list</Link></div>
      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      <Card className="staff-profile-card">
        <div className="staff-profile-heading"><div className="staff-avatar">{currentStaff.full_name.slice(0, 1).toUpperCase()}</div><div><p className="page-eyebrow">STAFF PROFILE · {currentStaff.staff_code}</p><h2>{currentStaff.full_name}</h2><p>{currentStaff.designation || "Staff member"} · {currentStaff.department_name ?? currentStaff.department ?? "Facility-wide"}</p></div><Button type="button" variant="secondary" onClick={() => openEdit(currentStaff)}>Edit profile</Button></div>
        <div className="staff-profile-details"><div><span>Username</span><strong>{currentStaff.username}</strong></div><div><span>Email</span><strong>{currentStaff.email || "Not recorded"}</strong></div><div><span>Phone</span><strong>{currentStaff.phone || "Not recorded"}</strong></div><div><span>Account</span><strong>{!currentStaff.is_active ? "Inactive" : currentStaff.must_change_password ? "Password setup required" : "Active"}</strong></div><div><span>Staff record</span><strong>{currentStaff.status.replaceAll("_", " ")}</strong></div></div>
      </Card>
      <Card>
        <div className="staff-section-heading"><div><h2>Facility roles</h2><p>Role assignments belong to this staff account and are facility-scoped.</p></div><Button type="button" onClick={() => { setAssignTarget(currentStaff); setAssignmentDepartment(currentStaff.department ?? ""); }}>Assign role</Button></div>
        {staffAssignments.length ? <div className="table-wrap"><table className="data-table"><thead><tr><th>Role</th><th>Department</th><th>Valid from</th><th>Expires</th><th>Status</th><th>Action</th></tr></thead><tbody>{staffAssignments.map((item) => <tr key={item.id}><td>{item.role}</td><td>{item.department_code ?? "Facility-wide"}</td><td>{item.valid_from}</td><td>{item.valid_to ?? "No expiry"}</td><td>{item.revoked_at ? "Revoked" : "Active / scheduled"}</td><td>{!item.revoked_at && <Button type="button" variant="danger" onClick={() => setConfirmAction({ kind: "revoke", assignment: item })}>Revoke</Button>}</td></tr>)}</tbody></table></div> : <p className="hint">No role assignment history is available for this staff account.</p>}
      </Card>
      <Card><h2>Clinical setup</h2><p>A Doctor role provides access permissions. Appointment booking additionally requires professional registration and a clinic schedule.</p><Link to={routes.doctors}>Open doctor setup</Link></Card>
      {assignTarget && <Modal title={`Assign a role · ${assignTarget.full_name}`} onClose={() => setAssignTarget(null)}><p className="hint">This creates a facility-scoped role assignment for the existing staff account. It does not create another person or login.</p><form className="form-grid staff-modal-form" onSubmit={(event) => void submitRole(event)}><label>Role<SelectInput required value={assignmentRole} onChange={(event) => setAssignmentRole(event.target.value)}>{roles.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</SelectInput></label><label>Department (optional)<SelectInput value={assignmentDepartment} onChange={(event) => setAssignmentDepartment(event.target.value)}><option value="">Facility-wide</option>{departments.map((item) => <option key={item.code} value={item.code}>{item.name} · {item.code}</option>)}</SelectInput></label><label>Valid from<TextInput type="date" value={validFrom} onChange={(event) => setValidFrom(event.target.value)} /></label><label>Expiry date (optional)<TextInput type="date" value={validTo} onChange={(event) => setValidTo(event.target.value)} /></label><div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setAssignTarget(null)}>Cancel</Button><Button disabled={busy}>{busy ? "Assigning…" : "Assign role"}</Button></div></form></Modal>}
      {editTarget && <Modal title={`Edit profile · ${editTarget.full_name}`} onClose={() => setEditTarget(null)}><form className="form-grid staff-modal-form" onSubmit={(event) => void saveProfile(event)}><label>Full name<TextInput required value={fullName} onChange={(event) => setFullName(event.target.value)} /></label><label>Email<TextInput type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label><label>Designation<TextInput value={designation} onChange={(event) => setDesignation(event.target.value)} /></label><div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setEditTarget(null)}>Cancel</Button><Button disabled={busy}>{busy ? "Saving…" : "Save profile"}</Button></div></form></Modal>}
      <ConfirmDialog open={Boolean(confirmAction)} title={confirmAction?.kind === "revoke" ? "Revoke this role assignment?" : confirmAction?.staff.is_active ? "Deactivate this staff login?" : "Reactivate this staff login?"} description={confirmAction?.kind === "revoke" ? `This ends ${confirmAction.assignment.role} access for ${confirmAction.assignment.staff_name}. The assignment remains in the audit history.` : confirmAction ? `${confirmAction.staff.is_active ? "The staff member will no longer be able to sign in." : "The staff member will be able to sign in again."} Their profile and medical audit history are retained.` : undefined} confirmLabel={confirmAction?.kind === "revoke" ? "Revoke role" : confirmAction?.staff.is_active ? "Deactivate login" : "Reactivate login"} onConfirm={() => void confirmSensitiveAction()} onCancel={() => setConfirmAction(null)} />
      {setupUrl && <PasswordLinkDialog value={setupUrl} onClose={() => setSetupUrl("")} />}
    </div>;
  }

  if (isCreateRoute) return <div className="page-stack">
    <div className="staff-profile-back"><Link to={routes.staff}>← Back to staff list</Link></div>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    <Card className="staff-create-page-card">
      <div className="staff-section-heading"><div><h2>Staff account details</h2><p>Enter the person’s login and facility details. You can add more information to this form as your staff profile grows.</p></div></div>
      <div className="staff-create-guidance"><strong>One staff identity, one login</strong><span>A full name does not need to be unique. HMS prevents reused staff codes, usernames, and email addresses.</span></div>
      <details className="department-create"><summary>Add a department to this facility</summary><form className="form-grid" onSubmit={(event) => void addDepartment(event)}><label>Department code<TextInput required maxLength={20} value={departmentCode} onChange={(event) => setDepartmentCode(event.target.value.toUpperCase())} /></label><label>Department name<TextInput required maxLength={200} value={departmentName} onChange={(event) => setDepartmentName(event.target.value)} /></label><Button type="submit">Add department</Button></form></details>
      <form className="form-grid staff-create-form" onSubmit={(event) => void createAccount(event)}>
        <fieldset className="staff-form-section"><legend>Staff profile</legend><div className="staff-form-grid"><label>Full name<TextInput required autoComplete="name" value={fullName} onChange={(event) => setFullName(event.target.value)} placeholder="e.g. Suman Budha" /></label><label>Staff code<TextInput required value={staffCodeInput} onChange={(event) => setStaffCodeInput(event.target.value)} placeholder="Unique staff code" /></label><label>Designation<TextInput value={designation} onChange={(event) => setDesignation(event.target.value)} placeholder="e.g. Medical Officer" /></label><label>Phone<TextInput autoComplete="tel" value={phone} onChange={(event) => setPhone(event.target.value)} placeholder="Optional contact number" /></label><label>Department<SelectInput value={department} onChange={(event) => setDepartment(event.target.value)}><option value="">Facility-wide / no department</option>{departments.map((item) => <option key={item.code} value={item.code}>{item.name} · {item.code}</option>)}</SelectInput></label></div></fieldset>
        <fieldset className="staff-form-section"><legend>Account access</legend><div className="staff-form-grid"><label>Username<TextInput required autoComplete="off" value={username} onChange={(event) => setUsername(event.target.value)} placeholder="Login username" /></label><label>Email<TextInput required type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@hospital.org" /></label><label>Initial role<SelectInput required value={role} onChange={(event) => setRole(event.target.value)}>{roles.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</SelectInput></label></div></fieldset>
        {role === "Doctor" && <p className="clinical-role-help">The Doctor role grants system permissions. To appear in appointment booking, complete professional registration and weekly clinic setup after creating the account.</p>}
        <div className="staff-create-actions"><Button type="button" variant="secondary" onClick={() => navigate(routes.staff)}>Cancel</Button><Button disabled={busy || !role}>{busy ? "Creating staff…" : "Create staff account"}</Button></div>
      </form>
    </Card>
  </div>;

  return <div className="page-stack">
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    {setupUrl && <PasswordLinkDialog value={setupUrl} onClose={() => setSetupUrl("")} />}
    <Card>
      <div className="staff-section-heading"><div><h2>Facility staff</h2><p>One row per staff login. Roles are grouped on the profile so a person is never repeated for each role.</p></div><Button type="button" onClick={() => navigate(routes.staffCreate)}>Add staff</Button></div>
      <div className="staff-list-toolbar"><label className="staff-search-label">Search staff<TextInput value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Name, staff code, username, email" /></label><span>{visibleRows.length} {visibleRows.length === 1 ? "staff member" : "staff members"}</span></div>
      {loading ? <p>Loading staff accounts…</p> : visibleRows.length ? <div className="table-wrap"><table className="data-table staff-list-table"><thead><tr><th>Staff</th><th>Login and contact</th><th>Roles</th><th>Account</th><th>Actions</th></tr></thead><tbody>{visibleRows.map((item) => <tr key={item.staff_code}><td><strong>{item.full_name}</strong><small>{item.designation || "Staff member"}</small><small>{item.department_name ?? item.department ?? "Facility-wide"} · {item.staff_code}</small></td><td><strong>{item.username}</strong><small>{item.email || "No email recorded"}</small><small>{item.phone || "No phone recorded"}</small></td><td>{item.roles.filter((assignedRole) => assignedRole.status !== "revoked").length ? item.roles.filter((assignedRole) => assignedRole.status !== "revoked").map((assignedRole, index) => <span className="staff-role-chip" key={`${assignedRole.name}-${assignedRole.department ?? "facility"}-${index}`}>{assignedRole.name}<small>{assignedRole.department ?? "Facility-wide"} · {assignedRole.status}</small></span>) : <span className="hint">No active roles</span>}</td><td><strong>{!item.is_active ? "Login inactive" : item.must_change_password ? "Setup required" : "Active"}</strong><small>Profile: {item.status.replaceAll("_", " ")}</small></td><td><button className="staff-action-trigger" type="button" aria-label={`Actions for ${item.full_name}`} aria-expanded={menuTarget?.staff_code === item.staff_code} onClick={(event) => toggleRowMenu(item, event.currentTarget)}>•••</button></td></tr>)}</tbody></table></div> : <div className="staff-empty-state"><h3>{query ? "No staff match this search" : "No staff accounts yet"}</h3><p>{query ? "Try a name, username, email, or staff code." : "Create a staff login to start assigning facility roles."}</p>{!query && <Button type="button" onClick={() => navigate(routes.staffCreate)}>Add first staff member</Button>}</div>}
    </Card>

    {assignTarget && <Modal title={`Assign role · ${assignTarget.full_name}`} onClose={() => setAssignTarget(null)}><p className="hint">This adds access to the existing staff account; it does not create another person or login.</p><form className="form-grid staff-modal-form" onSubmit={(event) => void submitRole(event)}><label>Role<SelectInput required value={assignmentRole} onChange={(event) => setAssignmentRole(event.target.value)}>{roles.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</SelectInput></label><label>Department (optional)<SelectInput value={assignmentDepartment} onChange={(event) => setAssignmentDepartment(event.target.value)}><option value="">Facility-wide</option>{departments.map((item) => <option key={item.code} value={item.code}>{item.name} · {item.code}</option>)}</SelectInput></label><label>Valid from<TextInput type="date" value={validFrom} onChange={(event) => setValidFrom(event.target.value)} /></label><label>Expiry date (optional)<TextInput type="date" value={validTo} onChange={(event) => setValidTo(event.target.value)} /></label><div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setAssignTarget(null)}>Cancel</Button><Button disabled={busy}>{busy ? "Assigning…" : "Assign role"}</Button></div></form></Modal>}
    {menuTarget && <div className="staff-action-backdrop" onMouseDown={() => setMenuTarget(null)}><div className="staff-action-popover" style={{ top: menuPosition.top, left: menuPosition.left }} role="menu" aria-label={`Actions for ${menuTarget.full_name}`} onMouseDown={(event) => event.stopPropagation()}><div className="staff-action-popover-title">{menuTarget.full_name}</div><Link role="menuitem" to={`${routes.staff}/${encodeURIComponent(menuTarget.staff_code)}`} onClick={() => setMenuTarget(null)}>View profile</Link><button role="menuitem" type="button" onClick={() => { setAssignTarget(menuTarget); setAssignmentDepartment(menuTarget.department ?? ""); setMenuTarget(null); }}>Assign role</button><button role="menuitem" type="button" onClick={() => { openEdit(menuTarget); setMenuTarget(null); }}>Edit profile</button><button role="menuitem" type="button" onClick={() => { setResetTarget(menuTarget); setMenuTarget(null); }}>{menuTarget.must_change_password ? "Resend setup link" : "Password reset link"}</button><button role="menuitem" type="button" className={menuTarget.is_active ? "staff-action-danger" : ""} onClick={() => { setConfirmAction({ kind: "status", staff: menuTarget }); setMenuTarget(null); }}>{menuTarget.is_active ? "Deactivate login…" : "Reactivate login…"}</button></div></div>}
    {editTarget && <Modal title={`Edit profile · ${editTarget.full_name}`} onClose={() => setEditTarget(null)}><form className="form-grid staff-modal-form" onSubmit={(event) => void saveProfile(event)}><label>Full name<TextInput required value={fullName} onChange={(event) => setFullName(event.target.value)} /></label><label>Email<TextInput type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label><label>Designation<TextInput value={designation} onChange={(event) => setDesignation(event.target.value)} /></label><label>Phone<TextInput value={editTarget.phone} onChange={(event) => setEditTarget({ ...editTarget, phone: event.target.value })} /></label><div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setEditTarget(null)}>Cancel</Button><Button disabled={busy}>{busy ? "Saving…" : "Save profile"}</Button></div></form></Modal>}
    <ConfirmDialog open={Boolean(confirmAction)} title={confirmAction?.kind === "revoke" ? "Revoke this role assignment?" : confirmAction?.staff.is_active ? "Deactivate this staff login?" : "Reactivate this staff login?"} description={confirmAction?.kind === "revoke" ? `This ends ${confirmAction.assignment.role} access for ${confirmAction.assignment.staff_name}. The assignment remains in audit history.` : confirmAction ? `${confirmAction.staff.is_active ? "The staff member will no longer be able to sign in." : "The staff member will be able to sign in again."} Their profile and audit history are retained.` : undefined} confirmLabel={confirmAction?.kind === "revoke" ? "Revoke role" : confirmAction?.staff.is_active ? "Deactivate login" : "Reactivate login"} onConfirm={() => void confirmSensitiveAction()} onCancel={() => setConfirmAction(null)} />
    {resetTarget && <Modal title="Password link" onClose={() => setResetTarget(null)}><p>Generate a secure one-time password link for {resetTarget.full_name}?</p><div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setResetTarget(null)}>Cancel</Button><Button type="button" onClick={() => { void issuePasswordLink(resetTarget); setResetTarget(null); }}>Generate link</Button></div></Modal>}
  </div>;
}
