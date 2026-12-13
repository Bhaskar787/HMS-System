import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import {
  fetchMatrix,
  fetchMe,
  fetchModules,
  fetchAssignments,
  fetchDepartments,
  fetchPermissionCodes,
  fetchRoles,
  fetchStaff,
  assignRole,
  getFacility,
  isLoggedIn,
  login,
  logout,
  revokeRole,
  registerPatient,
  saveRolePermissions,
  toggleModule,
  type DepartmentChoice,
  type Me,
  type ModuleFlag,
  type RoleAssignment,
  type RoleName,
  type RoleRow,
  type StaffChoice,
} from "./api";
import "./App.css";

const DOMAIN_LABEL: Record<string, string> = {
  patient_access: "Patient access",
  clinical: "Clinical care",
  diagnostics: "Diagnostics",
  pharmacy_supply: "Pharmacy & supply",
  revenue: "Revenue",
  finance_people: "Finance & people",
  support: "Support services",
  governance: "Governance",
};

function actionLetter(code: string): "R" | "W" | "A" | "" {
  if (code.endsWith(".approve")) return "A";
  if (code.endsWith(".write")) return "W";
  if (code.endsWith(".read")) return "R";
  return "";
}

function cellFor(permissions: string[], module: string): string {
  const set = new Set(permissions);
  if (set.has(`${module}.approve`)) return "A";
  if (set.has(`${module}.write`)) return "W";
  if (set.has(`${module}.read`)) return "R";
  return "–";
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [modules, setModules] = useState<ModuleFlag[]>([]);
  const [matrix, setMatrix] = useState<RoleRow[] | null>(null);
  const [tab, setTab] = useState<"modules" | "matrix" | "staff" | "access" | "register">("modules");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [facility, setFacilityField] = useState(getFacility());
  const [staff, setStaff] = useState<StaffChoice[]>([]);
  const [departments, setDepartments] = useState<DepartmentChoice[]>([]);
  const [assignments, setAssignments] = useState<RoleAssignment[]>([]);
  const [roles, setRoles] = useState<RoleName[]>([]);
  const [permissionCodes, setPermissionCodes] = useState<string[]>([]);
  const [selectedRole, setSelectedRole] = useState("");
  const [editedPermissions, setEditedPermissions] = useState<string[]>([]);
  const [staffCode, setStaffCode] = useState("");
  const [assignmentRole, setAssignmentRole] = useState("");
  const [assignmentDepartment, setAssignmentDepartment] = useState("");
  const [validFrom, setValidFrom] = useState("");
  const [validTo, setValidTo] = useState("");
  const [patientName, setPatientName] = useState("");
  const [patientSex, setPatientSex] = useState<"M" | "F" | "O">("F");
  const [patientDob, setPatientDob] = useState("");
  const [patientContact, setPatientContact] = useState("");
  const [patientContactKind, setPatientContactKind] = useState<"mobile" | "email">("mobile");
  const [patientStreet, setPatientStreet] = useState("");
  const [recordConsent, setRecordConsent] = useState(false);
  const [registeredUhid, setRegisteredUhid] = useState("");

  const canAdmin = Boolean(me?.permissions.includes("admin.write"));
  const canRegisterPatient = Boolean(
    me?.permissions.includes("registration.write") && modules.some((row) => row.code === "registration" && row.is_enabled),
  );

  async function load() {
    const profile = await fetchMe();
    setMe(profile);
    setModules(profile.modules.length ? profile.modules : await fetchModules());
    if (profile.permissions.includes("admin.read")) {
      try {
        const [rows, staffRows, departmentRows, assignmentRows, roleRows, codes] = await Promise.all([
          fetchMatrix(), fetchStaff(), fetchDepartments(), fetchAssignments(), fetchRoles(), fetchPermissionCodes(),
        ]);
        setMatrix(rows);
        setStaff(staffRows);
        setDepartments(departmentRows);
        setAssignments(assignmentRows);
        setRoles(roleRows);
        setPermissionCodes(codes);
        const firstRole = roleRows[0]?.name ?? "";
        const roleToEdit = roleRows.find((role) => role.name === selectedRole)?.name ?? firstRole;
        setSelectedRole(roleToEdit);
        setAssignmentRole((current) => current || firstRole);
        setEditedPermissions(rows.find((r) => r.role === roleToEdit)?.permissions ?? []);
      } catch {
        setMatrix(null);
      }
    } else {
      setMatrix(null);
    }
  }

  function onRoleSelect(role: string) {
    setSelectedRole(role);
    setEditedPermissions(matrix?.find((row) => row.role === role)?.permissions ?? []);
  }

  function toggleRolePermission(code: string, enabled: boolean) {
    const [module, action] = code.split(".");
    setEditedPermissions((current) => {
      const next = new Set(current);
      if (enabled) {
        next.add(code);
        if (action !== "read") next.add(`${module}.read`);
      } else {
        next.delete(code);
        if (action === "read") {
          next.delete(`${module}.write`);
          next.delete(`${module}.approve`);
        }
      }
      return [...next].sort();
    });
  }

  async function onSaveRolePermissions() {
    setError(null);
    try {
      await saveRolePermissions(selectedRole, editedPermissions);
      const rows = await fetchMatrix();
      setMatrix(rows);
      setNotice(`Permissions saved for ${selectedRole}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save role permissions");
    }
  }

  async function onAssign(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await assignRole({
        staff_code: staffCode,
        role: assignmentRole,
        ...(assignmentDepartment ? { department: assignmentDepartment } : {}),
        ...(validFrom ? { valid_from: validFrom } : {}),
        valid_to: validTo || null,
      });
      setAssignments(await fetchAssignments());
      setNotice(`Assigned ${assignmentRole} to ${staff.find((row) => row.staff_code === staffCode)?.full_name ?? staffCode}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not assign role");
    }
  }

  async function onRegisterPatient(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setRegisteredUhid("");
    try {
      const result = await registerPatient({
        name: patientName,
        sex: patientSex,
        dob: patientDob,
        ...(patientContact ? { contacts: [{ kind: patientContactKind, value: patientContact, is_primary: true }] } : {}),
        ...(patientStreet ? { addresses: [{ kind: "permanent", street: patientStreet }] } : {}),
        ...(recordConsent ? { consents: [{ kind: "treatment_and_data", text_version: "1.0" }] } : {}),
      });
      setRegisteredUhid(result.uhid);
      setNotice(`Patient registered at ${result.registered_facility}.`);
      setPatientName("");
      setPatientDob("");
      setPatientContact("");
      setPatientStreet("");
      setRecordConsent(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not register patient");
    }
  }

  async function onRevoke(assignment: RoleAssignment) {
    setError(null);
    try {
      await revokeRole(assignment.id);
      setAssignments(await fetchAssignments());
      setNotice(`Revoked ${assignment.role} from ${assignment.staff_name}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not revoke role");
    }
  }

  useEffect(() => {
    if (!isLoggedIn()) return;
    load().catch((e: Error) => setError(e.message));
  }, []);

  async function onLogin(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(username, password, facility);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  async function onToggle(mod: ModuleFlag, is_enabled: boolean) {
    setError(null);
    setNotice(null);
    try {
      const updated = await toggleModule(mod.code, is_enabled);
      setModules((rows) => rows.map((row) => (row.code === updated.code ? updated : row)));
      const profile = await fetchMe();
      setMe(profile);
      setNotice(
        is_enabled
          ? `${updated.name} is on. Staff with that role can use it again.`
          : `${updated.name} is off. Permissions for this module are hidden until you turn it back on.`,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update module");
    }
  }

  const grouped = useMemo(() => {
    const map = new Map<string, ModuleFlag[]>();
    for (const row of modules) {
      const list = map.get(row.domain) ?? [];
      list.push(row);
      map.set(row.domain, list);
    }
    return [...map.entries()];
  }, [modules]);

  const moduleCodes = useMemo(() => modules.map((m) => m.code), [modules]);

  if (!me) {
    return (
      <main className="shell">
        <header className="hero">
          <p className="eyebrow">Hospital Management System · Day 4</p>
          <h1>Access &amp; modules</h1>
          <p>
            Sign in to turn hospital features on or off per facility, and to see the
            role–permission matrix from the architecture report (section 7.3).
          </p>
        </header>
        <form className="card login" onSubmit={onLogin}>
          <label>
            Facility
            <input value={facility} onChange={(e) => setFacilityField(e.target.value)} />
          </label>
          <label>
            Username
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
          </label>
          <label>
            Password
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
            />
          </label>
          {error && <p className="error">{error}</p>}
          <button type="submit" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </main>
    );
  }

  return (
    <main className="shell">
      <header className="bar">
        <div>
          <p className="eyebrow">Facility {me.facility ?? facility}</p>
          <h1>Access &amp; modules</h1>
        </div>
        <div className="who">
          <strong>{me.username}</strong>
          <span>{me.roles.map((r) => r.role).join(", ") || "no role"}</span>
          <button
            type="button"
            className="ghost"
            onClick={() => {
              logout();
              setMe(null);
              setModules([]);
              setMatrix(null);
            }}
          >
            Sign out
          </button>
        </div>
      </header>

      <nav className="tabs">
        <button type="button" className={tab === "modules" ? "on" : ""} onClick={() => setTab("modules")}>
          Feature modules
        </button>
        {matrix && (
          <button type="button" className={tab === "matrix" ? "on" : ""} onClick={() => setTab("matrix")}>
            Roles &amp; permissions
          </button>
        )}
        {canAdmin && (
          <button type="button" className={tab === "staff" ? "on" : ""} onClick={() => setTab("staff")}>
            Staff role assignments
          </button>
        )}
        {canRegisterPatient && (
          <button type="button" className={tab === "register" ? "on" : ""} onClick={() => setTab("register")}>
            Patient registration
          </button>
        )}
        <button type="button" className={tab === "access" ? "on" : ""} onClick={() => setTab("access")}>
          My permissions
        </button>
      </nav>

      {error && <p className="error">{error}</p>}
      {notice && <p className="notice">{notice}</p>}

      {tab === "modules" && (
        <section>
          <p className="lead">
            Each row is a product area from the architecture report. Phase 1 modules start
            on; later phases start off. Turning a module off removes its permissions for
            everyone at this facility. The admin module cannot be switched off.
          </p>
          {!canAdmin && (
            <p className="hint">You can view the catalogue. Only IT / hospital admin can change switches.</p>
          )}
          {grouped.map(([domain, rows]) => (
            <article key={domain} className="card">
              <h2>{DOMAIN_LABEL[domain] ?? domain}</h2>
              <ul className="module-list">
                {rows.map((mod) => (
                  <li key={mod.code}>
                    <div>
                      <strong>{mod.name}</strong>
                      <span className="meta">
                        {mod.code} · {mod.phase}
                        {mod.always_on ? " · always on" : ""}
                      </span>
                    </div>
                    <label className="switch">
                      <input
                        type="checkbox"
                        checked={mod.is_enabled}
                        disabled={!canAdmin || mod.always_on}
                        onChange={(e) => void onToggle(mod, e.target.checked)}
                      />
                      <span>{mod.is_enabled ? "On" : "Off"}</span>
                    </label>
                  </li>
                ))}
              </ul>
            </article>
          ))}
        </section>
      )}

      {tab === "matrix" && matrix && (
        <section>
        <article className="card table-wrap">
          <p className="lead">
            W = create and update, A = approve, R = read, – = no access. Scope (facility /
            department) still applies on top of this matrix.
          </p>
          <table>
            <thead>
              <tr>
                <th>Role</th>
                {moduleCodes.map((code) => (
                  <th key={code} title={code}>
                    {code.replaceAll("_", " ")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {matrix.map((row) => (
                <tr key={row.role}>
                  <th>{row.role}</th>
                  {moduleCodes.map((code) => {
                    const letter = cellFor(row.permissions, code);
                    return (
                      <td key={code} className={letter === "–" ? "empty" : "grant"}>
                        {letter}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </article>
        {canAdmin && (
          <article className="card">
            <h2>Edit role permissions</h2>
            <label className="form-field">Role
              <select value={selectedRole} onChange={(event) => onRoleSelect(event.target.value)}>
                {roles.map((role) => <option key={role.name} value={role.name}>{role.name}</option>)}
              </select>
            </label>
            <p className="hint">Write and approve automatically include read. These role grants are global across facilities and apply to every current and future role holder on the next API request.</p>
            <div className="permission-editor">
              {modules.map((module) => {
                const options = permissionCodes.filter((code) => code.startsWith(`${module.code}.`));
                if (!options.length) return null;
                return <fieldset key={module.code}>
                  <legend>{module.name}</legend>
                  {options.map((code) => <label key={code} className="check-option">
                    <input type="checkbox" checked={editedPermissions.includes(code)} onChange={(event) => toggleRolePermission(code, event.target.checked)} />
                    {code.split(".")[1]}
                  </label>)}
                </fieldset>;
              })}
            </div>
            <button type="button" onClick={() => void onSaveRolePermissions()}>Save permissions</button>
          </article>
        )}
        </section>
      )}

      {tab === "staff" && canAdmin && (
        <section>
          <form className="card assignment-form" onSubmit={(event) => void onAssign(event)}>
            <h2>Assign a role to staff</h2>
            <p className="lead">Facility scope is {me.facility ?? facility}. Department is optional; leave it blank for a facility-wide assignment.</p>
            <label>Staff member
              <select required value={staffCode} onChange={(event) => setStaffCode(event.target.value)}>
                <option value="">Select staff with an active account</option>
                {staff.map((row) => <option key={row.staff_code} value={row.staff_code}>{row.full_name} · {row.staff_code} · {row.designation}</option>)}
              </select>
            </label>
            <label>Role
              <select required value={assignmentRole} onChange={(event) => setAssignmentRole(event.target.value)}>
                {roles.map((role) => <option key={role.name} value={role.name}>{role.name}</option>)}
              </select>
            </label>
            <label>Department (optional)
              <select value={assignmentDepartment} onChange={(event) => setAssignmentDepartment(event.target.value)}>
                <option value="">Facility-wide</option>
                {departments.map((department) => <option key={department.id} value={department.code}>{department.name} · {department.code}</option>)}
              </select>
            </label>
            <label>Valid from <input type="date" value={validFrom} onChange={(event) => setValidFrom(event.target.value)} /></label>
            <label>Expiry date (optional) <input type="date" value={validTo} onChange={(event) => setValidTo(event.target.value)} /></label>
            <button type="submit">Assign role</button>
          </form>
          <article className="card table-wrap">
            <h2>Role assignments</h2>
            {assignments.length === 0 ? <p className="hint">No assignments for this facility.</p> : <table>
              <thead><tr><th>Staff</th><th>Role</th><th>Department</th><th>Valid from</th><th>Expires</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>{assignments.map((assignment) => <tr key={assignment.id}>
                <td>{assignment.staff_name}<br /><span className="meta">{assignment.staff_code} · {assignment.username}</span></td>
                <td>{assignment.role}</td><td>{assignment.department_code ?? "Facility-wide"}</td>
                <td>{assignment.valid_from}</td><td>{assignment.valid_to ?? "No expiry"}</td>
                <td>{assignment.revoked_at ? "Revoked" : "Active / scheduled"}</td>
                <td>{!assignment.revoked_at && <button type="button" className="danger" onClick={() => void onRevoke(assignment)}>Revoke</button>}</td>
              </tr>)}</tbody>
            </table>}
          </article>
        </section>
      )}

      {tab === "register" && canRegisterPatient && (
        <section>
          <form className="card registration-form" onSubmit={(event) => void onRegisterPatient(event)}>
            <h2>Register a patient</h2>
            <p className="lead">New patient record for facility {me.facility ?? facility}. The API checks duplicates across this facility group.</p>
            <label>Patient name
              <input required maxLength={200} value={patientName} onChange={(event) => setPatientName(event.target.value)} autoComplete="name" />
            </label>
            <div className="registration-row">
              <label>Sex
                <select value={patientSex} onChange={(event) => setPatientSex(event.target.value as "M" | "F" | "O")}>
                  <option value="F">Female</option><option value="M">Male</option><option value="O">Other</option>
                </select>
              </label>
              <label>Date of birth
                <input required type="date" value={patientDob} onChange={(event) => setPatientDob(event.target.value)} />
              </label>
            </div>
            <label>Primary contact (optional)
              <div className="registration-row">
                <select aria-label="Contact type" value={patientContactKind} onChange={(event) => setPatientContactKind(event.target.value as "mobile" | "email")}>
                  <option value="mobile">Mobile</option><option value="email">Email</option>
                </select>
                <input type={patientContactKind === "email" ? "email" : "tel"} value={patientContact} onChange={(event) => setPatientContact(event.target.value)} autoComplete={patientContactKind === "email" ? "email" : "tel"} />
              </div>
            </label>
            <label>Permanent street address (optional)
              <input maxLength={200} value={patientStreet} onChange={(event) => setPatientStreet(event.target.value)} autoComplete="street-address" />
            </label>
            <label className="check-option consent-choice">
              <input type="checkbox" checked={recordConsent} onChange={(event) => setRecordConsent(event.target.checked)} />
              Treatment and data consent was granted and documented (version 1.0)
            </label>
            <button type="submit">Register patient</button>
            {registeredUhid && <p className="notice" role="status">UHID: <strong>{registeredUhid}</strong></p>}
          </form>
        </section>
      )}

      {tab === "access" && (
        <section className="card">
          <p className="lead">
            Effective permissions at this facility after role assignment and module switches.
            Disabled modules do not appear here even if the role would normally grant them.
          </p>
          <ul className="perms">
            {me.permissions.length === 0 && <li>No module permissions in this facility.</li>}
            {me.permissions.map((code) => (
              <li key={code}>
                <span className="badge">{actionLetter(code)}</span>
                {code}
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
