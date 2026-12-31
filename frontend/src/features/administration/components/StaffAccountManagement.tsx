import { staffLifecycleMenu } from "../../../shared/components/lifecyclePresentation";
import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { useAuth } from "../../auth/AuthProvider";
import { staffAccountLabel } from "../../auth/credentialPresentation";
import { routes } from "../../../app/routePaths";
import {
  assignRole, createDepartment, createStaffAccount, createStaffPasswordResetLink,
  fetchAssignments, fetchDepartments, fetchRoles, fetchStaffAccounts, resendStaffSetupLink,
  revokeRole, revokeStaffSessions, updateStaffProfile,
  type DepartmentChoice, type RoleAssignment, type RoleName, type StaffAccount, type LifecycleTarget,
} from "../api";
import type { useAdministration } from "../useAdministration";
import { ProfessionalRegistration, professions, type ClinicalRole } from "./ProfessionalRegistration";
import { LifecycleActionDialog } from "./LifecycleActionDialog";
import { DepartmentLifecyclePanel } from "./DepartmentLifecyclePanel";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { ApiError } from "../../../shared/api/session";
import { Button, Card, ConfirmDialog, SelectInput, TextInput } from "../../../shared/components/ui";

type Admin = ReturnType<typeof useAdministration>;
const NO_ROLES: string[] = [];
type Props = { admin: Admin };
type ConfirmAction = { kind: "revoke"; assignment: RoleAssignment } | null;

function needsReset(item: StaffAccount) { return !item.must_change_password || item.delivery_purpose === "reset"; }

function accountLabel(item: StaffAccount) {
  return staffAccountLabel(item.account_state, item.is_active, item.must_change_password);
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
  const { user } = useAuth();
  const allowedRoles = user?.administration?.delegatable_roles ?? NO_ROLES;
  const managedDepartment = user?.administration?.department;
  const { staffCode } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const [rows, setRows] = useState<StaffAccount[]>([]);
  const [roles, setRoles] = useState<RoleName[]>([]);
  const [departments, setDepartments] = useState<DepartmentChoice[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [assignTarget, setAssignTarget] = useState<StaffAccount | null>(null);
  const [menuTarget, setMenuTarget] = useState<StaffAccount | null>(null);
  const [menuPosition, setMenuPosition] = useState({ top: 0, left: 0 });
  const [editTarget, setEditTarget] = useState<StaffAccount | null>(null);
  const [confirmAction, setConfirmAction] = useState<ConfirmAction>(null);
  const [lifecycleTarget, setLifecycleTarget] = useState<LifecycleTarget | null>(null);
  const [resetTarget, setResetTarget] = useState<StaffAccount | null>(null);
  const [retryUntil, setRetryUntil] = useState(0);
  const [now, setNow] = useState(Date.now);
  const [emailConfirmed, setEmailConfirmed] = useState(false);
  const [identityVerified, setIdentityVerified] = useState(false);
  const [sessionTarget, setSessionTarget] = useState<StaffAccount | null>(null);
  const [busy, setBusy] = useState(false);
  const waitSeconds = Math.max(0, Math.ceil((retryUntil - now) / 1000));
  useEffect(() => {
    if (!resetTarget) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [resetTarget]);
  const [staffCodeInput, setStaffCodeInput] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [designation, setDesignation] = useState("");
  const [phone, setPhone] = useState("");
  const [department, setDepartment] = useState(managedDepartment ?? "");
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
      setRole((current) => current || roleRows.find((item) => allowedRoles.includes(item.name))?.name || "");
      setAssignmentRole((current) => current || roleRows.find((item) => allowedRoles.includes(item.name))?.name || "");
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not load facility staff.");
    } finally { setLoading(false); }
  }, [allowedRoles]);
  useEffect(() => {
    const timer = window.setTimeout(() => { void load(); }, 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  const currentStaff = useMemo(() => rows.find((item) => item.staff_code === staffCode), [rows, staffCode]);
  const visibleRows = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    return rows.filter(row => (statusFilter === "all" || row.status === statusFilter) &&
      (!normalized || [row.full_name, row.staff_code, row.username, row.email, row.designation]
        .some(value => value?.toLocaleLowerCase().includes(normalized))));
  }, [query, rows, statusFilter]);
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
      const result = await createStaffAccount({ staff_code: staffCodeInput.trim(), username: username.trim(), email: email.trim(), email_confirmed: emailConfirmed, full_name: fullName.trim(), designation: designation.trim(), phone: phone.trim(), department, role });

      navigate(routes.staff, { replace: true });
      setStaffCodeInput(""); setUsername(""); setEmail(""); setFullName(""); setDesignation(""); setPhone(""); setDepartment("");
      await load();
      setEmailConfirmed(false);
      if (result.delivery_status === "sent") toast.success("Staff account created and invitation sent");
      else toast.warning("Staff account created. Email delivery failed; use resend after checking configuration.");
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
    setBusy(true);
    try {
      const result = needsReset(item) ? await createStaffPasswordResetLink(item.staff_code) : await resendStaffSetupLink(item.staff_code);
      await load();
      if (result.delivery_status === "sent") toast.success("Email sent");
      else toast.warning("Email delivery failed. Check configuration before retrying.");
      setResetTarget(null);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 429 && reason.retryAfter) {
        const current = Date.now();
        setNow(current); setRetryUntil(current + reason.retryAfter * 1000);
      } else toast.error(reason instanceof Error ? reason.message : "Could not send email");
    } finally { setBusy(false); }
  }

  async function confirmSensitiveAction() {
    if (!confirmAction) return; setBusy(true);
    try {
      {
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
        <div className="staff-profile-heading"><div className="staff-avatar">{currentStaff.full_name.slice(0, 1).toUpperCase()}</div><div><p className="page-eyebrow">STAFF PROFILE · {currentStaff.staff_code}</p><h2>{currentStaff.full_name}</h2><p>{currentStaff.designation || "Staff member"} · {currentStaff.department_name ?? currentStaff.department ?? "Facility-wide"}</p></div>{currentStaff.can_manage && <Button type="button" variant="secondary" onClick={() => openEdit(currentStaff)}>Edit profile</Button>}</div>
        <div className="staff-profile-details"><div><span>Username</span><strong>{currentStaff.username}</strong></div><div><span>Email</span><strong>{currentStaff.email || "Not recorded"}</strong></div><div><span>Phone</span><strong>{currentStaff.phone || "Not recorded"}</strong></div><div><span>Account</span><strong>{accountLabel(currentStaff)}</strong></div><div><span>Staff record</span><strong>{currentStaff.status.replaceAll("_", " ")}</strong></div></div>
      </Card>
      <Card>
        <div className="staff-section-heading"><div><h2>Facility roles</h2><p>Role assignments belong to this staff account and are facility-scoped.</p></div>{currentStaff.can_manage && currentStaff.status === "active" && <Button type="button" onClick={() => { setAssignTarget(currentStaff); setAssignmentDepartment(currentStaff.department ?? ""); }}>Assign role</Button>}</div>
        {staffAssignments.length ? <div className="table-wrap"><table className="data-table"><thead><tr><th>Role</th><th>Department</th><th>Valid from</th><th>Expires</th><th>Status</th><th>Action</th></tr></thead><tbody>{staffAssignments.map((item) => <tr key={item.id}><td>{item.role}</td><td>{item.department_code ?? "Facility-wide"}</td><td>{item.valid_from}</td><td>{item.valid_to ?? "No expiry"}</td><td>{item.revoked_at ? "Revoked" : "Active / scheduled"}</td><td>{currentStaff.can_manage && !item.revoked_at && <Button type="button" variant="danger" onClick={() => setConfirmAction({ kind: "revoke", assignment: item })}>Revoke</Button>}</td></tr>)}</tbody></table></div> : <p className="hint">No role assignment history is available for this staff account.</p>}
      </Card>
      {currentStaff.can_manage && currentStaff.status === "active" &&
        (Object.keys(professions) as ClinicalRole[]).filter(role =>
          staffAssignments.some(item => item.role === role && !item.revoked_at))
          .map(role => <ProfessionalRegistration key={currentStaff.staff_code + ":" + role} staffCode={currentStaff.staff_code} role={role} />)}
      <Card><h2>Clinical setup</h2><p>A Doctor role provides access permissions. Appointment booking additionally requires professional registration and a clinic schedule.</p><Link to={routes.doctors}>Open doctor setup</Link></Card>
      {assignTarget && <Modal title={`Assign a role · ${assignTarget.full_name}`} onClose={() => setAssignTarget(null)}><p className="hint">This creates a facility-scoped role assignment for the existing staff account. It does not create another person or login.</p><form className="form-grid staff-modal-form" onSubmit={(event) => void submitRole(event)}><label>Role<SelectInput required value={assignmentRole} onChange={(event) => setAssignmentRole(event.target.value)}>{roles.filter((item) => allowedRoles.includes(item.name)).map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</SelectInput></label><label>Department (optional)<SelectInput value={assignmentDepartment} onChange={(event) => setAssignmentDepartment(event.target.value)}>{!managedDepartment && <option value="">Facility-wide</option>}{departments.map((item) => <option key={item.code} value={item.code}>{item.name} · {item.code}</option>)}</SelectInput></label><label>Valid from<TextInput type="date" value={validFrom} onChange={(event) => setValidFrom(event.target.value)} /></label><label>Expiry date (optional)<TextInput type="date" value={validTo} onChange={(event) => setValidTo(event.target.value)} /></label><div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setAssignTarget(null)}>Cancel</Button><Button disabled={busy}>{busy ? "Assigning…" : "Assign role"}</Button></div></form></Modal>}
      {editTarget && <Modal title={`Edit profile · ${editTarget.full_name}`} onClose={() => setEditTarget(null)}><form className="form-grid staff-modal-form" onSubmit={(event) => void saveProfile(event)}><label>Full name<TextInput required value={fullName} onChange={(event) => setFullName(event.target.value)} /></label><label>Email<TextInput type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label><label>Designation<TextInput value={designation} onChange={(event) => setDesignation(event.target.value)} /></label><div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setEditTarget(null)}>Cancel</Button><Button disabled={busy}>{busy ? "Saving…" : "Save profile"}</Button></div></form></Modal>}
      {lifecycleTarget && <LifecycleActionDialog target={lifecycleTarget} onClose={() => setLifecycleTarget(null)}
      onComplete={async () => { await load(); await admin.refreshAccess?.(); toast.success("Staff lifecycle updated"); }} />}
    {user?.administration && !managedDepartment && !staffCode && <DepartmentLifecyclePanel />}
    <ConfirmDialog open={Boolean(confirmAction)} title="Revoke this role assignment?" description={confirmAction ? `This ends ${confirmAction.assignment.role} access for ${confirmAction.assignment.staff_name}. The assignment remains in the audit history.` : undefined} confirmLabel="Revoke role" onConfirm={() => void confirmSensitiveAction()} onCancel={() => setConfirmAction(null)} />
    </div>;
  }

  if (isCreateRoute) return <div className="page-stack">
    <div className="staff-profile-back"><Link to={routes.staff}>← Back to staff list</Link></div>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    <Card className="staff-create-page-card">
      <div className="staff-section-heading"><div><h2>Staff account details</h2><p>Enter the person’s login and facility details. You can add more information to this form as your staff profile grows.</p></div></div>
      <div className="staff-create-guidance"><strong>One staff identity, one login</strong><span>A full name does not need to be unique. HMS prevents reused staff codes, usernames, and email addresses.</span></div>
      {!managedDepartment && <details className="department-create"><summary>Add a department to this facility</summary><form className="form-grid" onSubmit={(event) => void addDepartment(event)}><label>Department code<TextInput required maxLength={20} value={departmentCode} onChange={(event) => setDepartmentCode(event.target.value.toUpperCase())} /></label><label>Department name<TextInput required maxLength={200} value={departmentName} onChange={(event) => setDepartmentName(event.target.value)} /></label><Button type="submit">Add department</Button></form></details>}
      <form className="form-grid staff-create-form" onSubmit={(event) => void createAccount(event)}>
        <fieldset className="staff-form-section"><legend>Staff profile</legend><div className="staff-form-grid"><label>Full name<TextInput required autoComplete="name" value={fullName} onChange={(event) => setFullName(event.target.value)} placeholder="e.g. Suman Budha" /></label><label>Staff code<TextInput required value={staffCodeInput} onChange={(event) => setStaffCodeInput(event.target.value)} placeholder="Unique staff code" /></label><label>Designation<TextInput value={designation} onChange={(event) => setDesignation(event.target.value)} placeholder="e.g. Medical Officer" /></label><label>Phone<TextInput autoComplete="tel" value={phone} onChange={(event) => setPhone(event.target.value)} placeholder="Optional contact number" /></label><label>Department<SelectInput value={department} onChange={(event) => setDepartment(event.target.value)}>{!managedDepartment && <option value="">Facility-wide / no department</option>}{departments.map((item) => <option key={item.code} value={item.code}>{item.name} · {item.code}</option>)}</SelectInput></label></div></fieldset>
        <fieldset className="staff-form-section"><legend>Account access</legend><div className="staff-form-grid"><label>Username<TextInput required autoComplete="off" value={username} onChange={(event) => setUsername(event.target.value)} placeholder="Login username" /></label><label>Email<TextInput required type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@hospital.org" /></label><label>Initial role<SelectInput required value={role} onChange={(event) => setRole(event.target.value)}>{roles.filter((item) => allowedRoles.includes(item.name)).map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</SelectInput></label></div></fieldset>
        {role === "Doctor" && <p className="clinical-role-help">The Doctor role grants system permissions. To appear in appointment booking, complete professional registration and weekly clinic setup after creating the account.</p>}
        <label><input type="checkbox" checked={emailConfirmed} onChange={(event) => setEmailConfirmed(event.target.checked)} required /> I have confirmed this staff member’s work email.</label>
        <div className="staff-create-actions"><Button type="button" variant="secondary" onClick={() => navigate(routes.staff)}>Cancel</Button><Button disabled={busy || !role}>{busy ? "Creating staff…" : "Create and send invitation"}</Button></div>
      </form>
    </Card>
  </div>;

  return <div className="page-stack">
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    <Card>
      <div className="staff-section-heading"><div><h2>Facility staff</h2><p>One row per staff login. Roles are grouped on the profile so a person is never repeated for each role.</p></div><Button type="button" onClick={() => navigate(routes.staffCreate)}>Add staff</Button></div>
      <div className="staff-list-toolbar"><label className="staff-search-label">Search staff<TextInput value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Name, staff code, username, email" /></label><label>Staff status <SelectInput value={statusFilter} onChange={event => setStatusFilter(event.target.value)}><option value="all">All statuses</option><option value="active">Active</option><option value="suspended">Suspended</option><option value="on_leave">On leave</option><option value="left">Left</option></SelectInput></label><span>{visibleRows.length} {visibleRows.length === 1 ? "staff member" : "staff members"}</span></div>
      {loading ? <p>Loading staff accounts…</p> : visibleRows.length ? <div className="table-wrap"><table className="data-table staff-list-table"><thead><tr><th>Staff</th><th>Login and contact</th><th>Roles</th><th>Account</th><th>Actions</th></tr></thead><tbody>{visibleRows.map((item) => <tr key={item.staff_code}><td><strong>{item.full_name}</strong><small>{item.designation || "Staff member"}</small><small>{item.department_name ?? item.department ?? "Facility-wide"} · {item.staff_code}</small></td><td><strong>{item.username}</strong><small>{item.email || "No email recorded"}</small><small>{item.phone || "No phone recorded"}</small></td><td>{item.roles.filter((assignedRole) => assignedRole.status !== "revoked").length ? item.roles.filter((assignedRole) => assignedRole.status !== "revoked").map((assignedRole, index) => <span className="staff-role-chip" key={`${assignedRole.name}-${assignedRole.department ?? "facility"}-${index}`}>{assignedRole.name}<small>{assignedRole.department ?? "Facility-wide"} · {assignedRole.status}</small></span>) : <span className="hint">No active roles</span>}</td><td><strong>{accountLabel(item)}</strong><small>Profile: {item.status.replaceAll("_", " ")}</small></td><td><button className="staff-action-trigger" type="button" aria-label={`Actions for ${item.full_name}`} aria-expanded={menuTarget?.staff_code === item.staff_code} onClick={(event) => toggleRowMenu(item, event.currentTarget)}>•••</button></td></tr>)}</tbody></table></div> : <div className="staff-empty-state"><h3>{query || statusFilter !== "all" ? "No staff match these filters" : "No staff accounts yet"}</h3><p>{query || statusFilter !== "all" ? "Change the search or status filter." : "Create a staff login to start assigning facility roles."}</p>{!query && statusFilter === "all" && <Button type="button" onClick={() => navigate(routes.staffCreate)}>Add first staff member</Button>}</div>}
    </Card>

    {assignTarget && <Modal title={`Assign role · ${assignTarget.full_name}`} onClose={() => setAssignTarget(null)}><p className="hint">This adds access to the existing staff account; it does not create another person or login.</p><form className="form-grid staff-modal-form" onSubmit={(event) => void submitRole(event)}><label>Role<SelectInput required value={assignmentRole} onChange={(event) => setAssignmentRole(event.target.value)}>{roles.filter((item) => allowedRoles.includes(item.name)).map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</SelectInput></label><label>Department (optional)<SelectInput value={assignmentDepartment} onChange={(event) => setAssignmentDepartment(event.target.value)}>{!managedDepartment && <option value="">Facility-wide</option>}{departments.map((item) => <option key={item.code} value={item.code}>{item.name} · {item.code}</option>)}</SelectInput></label><label>Valid from<TextInput type="date" value={validFrom} onChange={(event) => setValidFrom(event.target.value)} /></label><label>Expiry date (optional)<TextInput type="date" value={validTo} onChange={(event) => setValidTo(event.target.value)} /></label><div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setAssignTarget(null)}>Cancel</Button><Button disabled={busy}>{busy ? "Assigning…" : "Assign role"}</Button></div></form></Modal>}
    {menuTarget && <div className="staff-action-backdrop" onMouseDown={() => setMenuTarget(null)}><div className="staff-action-popover" style={{ top: menuPosition.top, left: menuPosition.left }} role="menu" aria-label={`Actions for ${menuTarget.full_name}`} onMouseDown={(event) => event.stopPropagation()}><div className="staff-action-popover-title">{menuTarget.full_name}</div><Link role="menuitem" to={`${routes.staff}/${encodeURIComponent(menuTarget.staff_code)}`} onClick={() => setMenuTarget(null)}>View profile</Link>{menuTarget.can_manage && <>{menuTarget.status === "active" && <button role="menuitem" type="button" onClick={() => { setAssignTarget(menuTarget); setAssignmentDepartment(menuTarget.department ?? ""); setMenuTarget(null); }}>Assign role</button>}<button role="menuitem" type="button" onClick={() => { openEdit(menuTarget); setMenuTarget(null); }}>Edit profile</button>{menuTarget.status === "active" && <button role="menuitem" type="button" onClick={() => { setNow(Date.now()); setRetryUntil(menuTarget.resend_available_at ? Date.parse(menuTarget.resend_available_at) : 0); setResetTarget(menuTarget); setEmailConfirmed(false); setIdentityVerified(false); setMenuTarget(null); }}>{needsReset(menuTarget) ? "Send password reset" : "Resend invitation"}</button>}<button role="menuitem" type="button" onClick={() => { setSessionTarget(menuTarget); setMenuTarget(null); }}>Revoke sessions</button>{staffLifecycleMenu(menuTarget.lifecycle_actions).map(action => <button key={action} role="menuitem" type="button" className={action === "reactivate" ? "" : "staff-action-danger"} onClick={() => { setLifecycleTarget({kind: "staff", id: menuTarget.staff_code, action, label: menuTarget.full_name}); setMenuTarget(null); }}>{action === "depart" ? "Record departure…" : action === "suspend" ? "Suspend access…" : "Reactivate access…"}</button>)}</>}</div></div>}
    {editTarget && <Modal title={`Edit profile · ${editTarget.full_name}`} onClose={() => setEditTarget(null)}><form className="form-grid staff-modal-form" onSubmit={(event) => void saveProfile(event)}><label>Full name<TextInput required value={fullName} onChange={(event) => setFullName(event.target.value)} /></label><label>Email<TextInput type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label><label>Designation<TextInput value={designation} onChange={(event) => setDesignation(event.target.value)} /></label><label>Phone<TextInput value={editTarget.phone} onChange={(event) => setEditTarget({ ...editTarget, phone: event.target.value })} /></label><div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setEditTarget(null)}>Cancel</Button><Button disabled={busy}>{busy ? "Saving…" : "Save profile"}</Button></div></form></Modal>}
    {lifecycleTarget && <LifecycleActionDialog target={lifecycleTarget} onClose={() => setLifecycleTarget(null)}
      onComplete={async () => { await load(); await admin.refreshAccess?.(); toast.success("Staff lifecycle updated"); }} />}
    {user?.administration && !managedDepartment && !staffCode && <DepartmentLifecyclePanel />}
    <ConfirmDialog open={Boolean(confirmAction)} title="Revoke this role assignment?" description={confirmAction ? `This ends ${confirmAction.assignment.role} access for ${confirmAction.assignment.staff_name}. The assignment remains in the audit history.` : undefined} confirmLabel="Revoke role" onConfirm={() => void confirmSensitiveAction()} onCancel={() => setConfirmAction(null)} />
    {resetTarget && <Modal title={needsReset(resetTarget) ? "Send password reset" : "Resend invitation"} onClose={() => setResetTarget(null)}>
      <p>Send instructions to the confirmed work email for {resetTarget.full_name}.</p>
      {waitSeconds > 0 && <p className="hint" role="status">A staff email was recently sent or attempted. Please wait {waitSeconds} seconds before sending again.</p>}
      <label><input type="checkbox" checked={emailConfirmed} onChange={(event) => setEmailConfirmed(event.target.checked)} /> I confirmed the work email.</label>
      {needsReset(resetTarget) && <label><input type="checkbox" checked={identityVerified} onChange={(event) => setIdentityVerified(event.target.checked)} /> I verified the staff member’s identity.</label>}
      <div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setResetTarget(null)}>Cancel</Button>
      <Button type="button" disabled={busy || waitSeconds > 0 || !emailConfirmed || (needsReset(resetTarget) && !identityVerified)} onClick={() => void issuePasswordLink(resetTarget)}>{busy ? "Sending…" : waitSeconds > 0 ? `Send in ${waitSeconds}s` : "Send email"}</Button></div>
    </Modal>}
    {sessionTarget && <Modal title="Revoke staff sessions" onClose={() => setSessionTarget(null)}>
      <p>Sign {sessionTarget.full_name} out of all sessions?</p>
      <div className="staff-modal-actions"><Button type="button" variant="secondary" onClick={() => setSessionTarget(null)}>Cancel</Button>
      <Button type="button" onClick={() => { void revokeStaffSessions(sessionTarget.staff_code).then(() => toast.success("Sessions revoked")).catch((reason: unknown) => toast.error(reason instanceof Error ? reason.message : "Could not revoke sessions")); setSessionTarget(null); }}>Revoke sessions</Button></div>
    </Modal>}
  </div>;
}
