import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, PageHeader } from "../../shared/components/ui";
import {
  approvePayRun, assignDutyRoster, calculatePayRun, cancelDutyRoster, completeClearance,
  createCredential, createPayRun, createShiftTemplate, fetchAttendanceLogs,
  fetchClearances, fetchCredentialAlerts, fetchCredentials, fetchDutyRosters,
  fetchHrDepartments, fetchHrStaff, fetchPayRuns, fetchPayStructures, fetchPayrollConfig,
  fetchPrivileges, fetchShiftTemplates, finalisePayRun, grantPrivilege, ingestAttendance,
  initiateClearance, revokePrivilege, savePayStructure, savePayrollConfig,
  updateClearance, verifyCredential,
  type AttendanceLogRecord, type ClinicalPrivilegeRecord, type CredentialExpiryAlerts,
  type CredentialRecord, type DepartmentOption, type DutyRosterRecord, type HrStaffSummary,
  type PayRunRecord, type PayStructureRecord, type PayrollConfigRecord,
  type ShiftTemplateRecord, type StaffClearanceRecord,
} from "./api";
import {
  clearanceReady, credentialAlertCounts, formatPayPeriod, payrunTone,
} from "./presentation";

type Tab = "credentials" | "rosters" | "payroll" | "clearance";

export default function HrPage() {
  const { user, facility } = useAuth();
  const canWrite = hasPermission(user, "hr.write");
  const canConfig = hasPermission(user, "hr.configure") || canWrite;
  const canRoster = hasPermission(user, "hr.roster") || canWrite;
  const canAttend = hasPermission(user, "hr.attendance_ingest") || canWrite;
  const canPayRun = hasPermission(user, "hr.payroll_run") || canWrite;
  const canPayApprove = hasPermission(user, "hr.payroll_approve") || hasPermission(user, "hr.approve");

  const [tab, setTab] = useState<Tab>(canPayRun && !canWrite ? "payroll" : "credentials");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [staffList, setStaffList] = useState<HrStaffSummary[]>([]);
  const [departments, setDepartments] = useState<DepartmentOption[]>([]);
  const [credentials, setCredentials] = useState<CredentialRecord[]>([]);
  const [credAlerts, setCredAlerts] = useState<CredentialExpiryAlerts>({ expired: [], days_30: [], days_60: [], days_90: [] });
  const [privileges, setPrivileges] = useState<ClinicalPrivilegeRecord[]>([]);
  const [shifts, setShifts] = useState<ShiftTemplateRecord[]>([]);
  const [rosters, setRosters] = useState<DutyRosterRecord[]>([]);
  const [attendance, setAttendance] = useState<AttendanceLogRecord[]>([]);
  const [payrollCfg, setPayrollCfg] = useState<PayrollConfigRecord>({
    currency: "NPR", ssf_base: "basic", ssf_employee_percent: "0.000",
    ssf_employer_percent: "0.000", tax_brackets: [], allowance_components: [],
  });
  const [structures, setStructures] = useState<PayStructureRecord[]>([]);
  const [payruns, setPayruns] = useState<PayRunRecord[]>([]);
  const [clearances, setClearances] = useState<StaffClearanceRecord[]>([]);

  const [credForm, setCredForm] = useState({ staff_id: "", council: "NMC", registration_number: "", issued_date: "", expiry_date: "" });
  const [privForm, setPrivForm] = useState({ staff_id: "", privilege_code: "", scope: "", valid_from: "", valid_to: "" });
  const [shiftForm, setShiftForm] = useState({ code: "", name: "", start_time: "08:00:00", end_time: "16:00:00" });
  const [rosterForm, setRosterForm] = useState({ staff_id: "", department_id: "", shift_id: "", roster_date: "", on_call: false });
  const [punchForm, setPunchForm] = useState({ staff_id: "", biometric_id: "", punch_at: "", direction: "in", source_device: "GATE-1", idempotency_key: "" });
  const [structForm, setStructForm] = useState({ staff_id: "", effective_from: "", basic_salary: "", allowance_code: "HRA", allowance_amt: "0", deduction_code: "", deduction_amt: "0" });
  const [runForm, setRunForm] = useState({ period_year: String(new Date().getFullYear()), period_month: String(new Date().getMonth() + 1) });
  const [clrForm, setClrForm] = useState({ staff_id: "", notes: "" });

  const loadAll = useCallback(async () => {
    try {
      const [st, depts, creds, alerts, privs, sh, ros, att, cfg, structs, runs, clrs] = await Promise.all([
        fetchHrStaff(), fetchHrDepartments(), fetchCredentials(), fetchCredentialAlerts(),
        fetchPrivileges(), fetchShiftTemplates(), fetchDutyRosters(), fetchAttendanceLogs(),
        fetchPayrollConfig(), fetchPayStructures(), fetchPayRuns(), fetchClearances(),
      ]);
      setStaffList(st); setDepartments(depts); setCredentials(creds); setCredAlerts(alerts);
      setPrivileges(privs); setShifts(sh); setRosters(ros); setAttendance(att);
      setPayrollCfg(cfg); setStructures(structs); setPayruns(runs); setClearances(clrs);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load HR workspace.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void Promise.all([
      fetchHrStaff(), fetchHrDepartments(), fetchCredentials(), fetchCredentialAlerts(),
      fetchPrivileges(), fetchShiftTemplates(), fetchDutyRosters(), fetchAttendanceLogs(),
      fetchPayrollConfig(), fetchPayStructures(), fetchPayRuns(), fetchClearances(),
    ])
      .then(([st, depts, creds, alerts, privs, sh, ros, att, cfg, structs, runs, clrs]) => {
        if (!active) return;
        setStaffList(st); setDepartments(depts); setCredentials(creds); setCredAlerts(alerts);
        setPrivileges(privs); setShifts(sh); setRosters(ros); setAttendance(att);
        setPayrollCfg(cfg); setStructures(structs); setPayruns(runs); setClearances(clrs);
        setError(null);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Could not load HR workspace.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [facility]);

  async function runAction(task: () => Promise<void>, okMsg: string) {
    setError(null); setNotice(null);
    try {
      await task();
      setNotice(okMsg);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Operation failed.");
    }
  }

  const alertCounts = credentialAlertCounts(credAlerts);

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="FINANCE & PEOPLE · HR"
        title="HR, credentials, rosters & payroll"
        description="Manage council credentials, clinical privileges, duty rosters, biometric attendance, Decimal payroll, and leaver clearance."
      />
      <div className="rbac-tabs" role="tablist" aria-label="HR sections">
        {([
          ["credentials", `Credentials & privileges (${alertCounts.total})`],
          ["rosters", "Rosters & attendance"],
          ["payroll", "Payroll"],
          ["clearance", "Offboarding clearance"],
        ] as const).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key}
            className={`rbac-tab ${tab === key ? "active" : ""}`} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>

      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
      {loading && <Card><p className="loading-state" role="status">Loading HR workspace…</p></Card>}

      {!loading && tab === "credentials" && (
        <div className="page-stack">
          <div className="portal-form-grid">
            <Card>
              <h2>Expiring ≤ 30 days / expired</h2>
              <p className="hint">Expired: {alertCounts.expired} · ≤30d: {alertCounts.days_30} · ≤60d: {alertCounts.days_60} · ≤90d: {alertCounts.days_90}</p>
              <ul className="perms">
                {[...credAlerts.expired, ...credAlerts.days_30].map((a) => (
                  <li key={a.id}><strong>{a.staff_code}</strong> {a.full_name} ({a.council} {a.registration_number}) — exp {a.expiry_date}</li>
                ))}
              </ul>
            </Card>
          </div>
          {canWrite && (
            <Card>
              <h2>Record council credential</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => createCredential({
                  ...credForm, staff_id: Number(credForm.staff_id), expiry_date: credForm.expiry_date || null,
                }).then(() => setCredForm({ staff_id: "", council: "NMC", registration_number: "", issued_date: "", expiry_date: "" })), "Credential recorded.");
              }}>
                <label>Staff<select required value={credForm.staff_id} onChange={(e) => setCredForm({ ...credForm, staff_id: e.target.value })}><option value="">Select staff</option>{staffList.map((s) => <option key={s.id} value={s.id}>{s.staff_code} · {s.full_name}</option>)}</select></label>
                <label>Council<select value={credForm.council} onChange={(e) => setCredForm({ ...credForm, council: e.target.value })}><option value="NMC">NMC</option><option value="NNC">NNC</option><option value="NHPC">NHPC</option><option value="NPC">NPC</option><option value="other">Other</option></select></label>
                <label>Registration #<input required value={credForm.registration_number} onChange={(e) => setCredForm({ ...credForm, registration_number: e.target.value })} /></label>
                <label>Issued date<input type="date" required value={credForm.issued_date} onChange={(e) => setCredForm({ ...credForm, issued_date: e.target.value })} /></label>
                <label>Expiry date<input type="date" value={credForm.expiry_date} onChange={(e) => setCredForm({ ...credForm, expiry_date: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Save credential</Button></div>
              </form>
            </Card>
          )}
          <Card>
            <h2>Credentials</h2>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Staff</th><th>Council</th><th>Reg #</th><th>Expiry</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {credentials.length ? credentials.map((c) => (
                    <tr key={c.id}>
                      <td>{c.staff_code} · {c.staff_name}</td><td>{c.council}</td><td>{c.registration_number}</td>
                      <td>{c.expiry_date ?? "—"}</td>
                      <td><Badge tone={c.verification_status === "verified" ? "success" : "warning"}>{c.verification_status}</Badge></td>
                      <td>{canWrite && c.verification_status === "pending" ? <Button type="button" variant="secondary" onClick={() => void runAction(() => verifyCredential(c.id, "verified").then(() => undefined), "Credential verified.")}>Verify</Button> : "—"}</td>
                    </tr>
                  )) : <tr><td colSpan={6} className="empty">No credentials recorded.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>

          {canConfig && (
            <Card>
              <h2>Grant clinical privilege</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => grantPrivilege({
                  ...privForm, staff_id: Number(privForm.staff_id), valid_to: privForm.valid_to || null,
                }).then(() => setPrivForm({ staff_id: "", privilege_code: "", scope: "", valid_from: "", valid_to: "" })), "Clinical privilege granted.");
              }}>
                <label>Staff<select required value={privForm.staff_id} onChange={(e) => setPrivForm({ ...privForm, staff_id: e.target.value })}><option value="">Select staff</option>{staffList.map((s) => <option key={s.id} value={s.id}>{s.staff_code} · {s.full_name}</option>)}</select></label>
                <label>Privilege code<input required value={privForm.privilege_code} onChange={(e) => setPrivForm({ ...privForm, privilege_code: e.target.value.toUpperCase() })} placeholder="ICU" /></label>
                <label>Scope<input required value={privForm.scope} onChange={(e) => setPrivForm({ ...privForm, scope: e.target.value })} placeholder="ICU attending" /></label>
                <label>Valid from<input type="date" required value={privForm.valid_from} onChange={(e) => setPrivForm({ ...privForm, valid_from: e.target.value })} /></label>
                <label>Valid to<input type="date" value={privForm.valid_to} onChange={(e) => setPrivForm({ ...privForm, valid_to: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Grant privilege</Button></div>
              </form>
            </Card>
          )}
          <Card>
            <h2>Clinical privileges</h2>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Staff</th><th>Code</th><th>Scope</th><th>Valid</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {privileges.length ? privileges.map((p) => (
                    <tr key={p.id}>
                      <td>{p.staff_code} · {p.staff_name}</td><td><strong>{p.privilege_code}</strong></td><td>{p.scope}</td>
                      <td>{p.valid_from} → {p.valid_to ?? "Open"}</td>
                      <td><Badge tone={p.status === "active" ? "success" : "warning"}>{p.status}</Badge></td>
                      <td>{canConfig && p.status === "active" ? <Button type="button" variant="danger" onClick={() => void runAction(() => revokePrivilege(p.id, "Administrative revocation").then(() => undefined), "Privilege revoked.")}>Revoke</Button> : "—"}</td>
                    </tr>
                  )) : <tr><td colSpan={6} className="empty">No clinical privileges granted.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {!loading && tab === "rosters" && (
        <div className="page-stack">
          {canConfig && (
            <Card>
              <h2>Add shift template</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => createShiftTemplate(shiftForm).then(() => setShiftForm({ code: "", name: "", start_time: "08:00:00", end_time: "16:00:00" })), "Shift template saved.");
              }}>
                <label>Code<input required value={shiftForm.code} onChange={(e) => setShiftForm({ ...shiftForm, code: e.target.value.toUpperCase() })} placeholder="DAY" /></label>
                <label>Name<input required value={shiftForm.name} onChange={(e) => setShiftForm({ ...shiftForm, name: e.target.value })} placeholder="Day Shift" /></label>
                <label>Start time<input type="time" step="1" required value={shiftForm.start_time} onChange={(e) => setShiftForm({ ...shiftForm, start_time: e.target.value })} /></label>
                <label>End time<input type="time" step="1" required value={shiftForm.end_time} onChange={(e) => setShiftForm({ ...shiftForm, end_time: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Add shift</Button></div>
              </form>
            </Card>
          )}
          {canRoster && (
            <Card>
              <h2>Assign duty roster</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => assignDutyRoster({
                  ...rosterForm, staff_id: Number(rosterForm.staff_id), department_id: Number(rosterForm.department_id),
                }).then(() => undefined), "Roster shift assigned.");
              }}>
                <label>Staff<select required value={rosterForm.staff_id} onChange={(e) => setRosterForm({ ...rosterForm, staff_id: e.target.value })}><option value="">Select staff</option>{staffList.map((s) => <option key={s.id} value={s.id}>{s.staff_code} · {s.full_name}</option>)}</select></label>
                <label>Department<select required value={rosterForm.department_id} onChange={(e) => setRosterForm({ ...rosterForm, department_id: e.target.value })}><option value="">Select department</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.code} · {d.name}</option>)}</select></label>
                <label>Shift<select required value={rosterForm.shift_id} onChange={(e) => setRosterForm({ ...rosterForm, shift_id: e.target.value })}><option value="">Select shift</option>{shifts.map((s) => <option key={s.id} value={s.id}>{s.code} ({s.start_time}–{s.end_time})</option>)}</select></label>
                <label>Date<input type="date" required value={rosterForm.roster_date} onChange={(e) => setRosterForm({ ...rosterForm, roster_date: e.target.value })} /></label>
                <label className="check-option"><input type="checkbox" checked={rosterForm.on_call} onChange={(e) => setRosterForm({ ...rosterForm, on_call: e.target.checked })} />On-call duty</label>
                <div className="form-actions"><Button type="submit">Assign shift</Button></div>
              </form>
            </Card>
          )}
          <Card>
            <h2>Duty roster</h2>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Date</th><th>Staff</th><th>Department</th><th>Shift</th><th>On call</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {rosters.length ? rosters.map((r) => (
                    <tr key={r.id}>
                      <td>{r.roster_date}</td><td>{r.staff_code} · {r.staff_name}</td><td>{r.department_code}</td>
                      <td>{r.shift_code} ({r.start_time}–{r.end_time})</td><td>{r.on_call ? "Yes" : "No"}</td>
                      <td><Badge tone={r.status === "scheduled" ? "success" : "warning"}>{r.status}</Badge></td>
                      <td>{canRoster && r.status === "scheduled" ? <Button type="button" variant="secondary" onClick={() => void runAction(() => cancelDutyRoster(r.id).then(() => undefined), "Roster cancelled.")}>Cancel</Button> : "—"}</td>
                    </tr>
                  )) : <tr><td colSpan={7} className="empty">No duty rosters assigned.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>

          {canAttend && (
            <Card>
              <h2>Ingest attendance punch (idempotent)</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => ingestAttendance({
                  ...punchForm, staff_id: punchForm.staff_id ? Number(punchForm.staff_id) : null,
                  punch_at: new Date(punchForm.punch_at).toISOString(),
                }).then(() => undefined), "Attendance punch ingested.");
              }}>
                <label>Staff<select required value={punchForm.staff_id} onChange={(e) => setPunchForm({ ...punchForm, staff_id: e.target.value })}><option value="">Select staff</option>{staffList.map((s) => <option key={s.id} value={s.id}>{s.staff_code} · {s.full_name}</option>)}</select></label>
                <label>Punch time<input type="datetime-local" required value={punchForm.punch_at} onChange={(e) => setPunchForm({ ...punchForm, punch_at: e.target.value })} /></label>
                <label>Direction<select value={punchForm.direction} onChange={(e) => setPunchForm({ ...punchForm, direction: e.target.value })}><option value="in">In</option><option value="out">Out</option></select></label>
                <label>Device<input required value={punchForm.source_device} onChange={(e) => setPunchForm({ ...punchForm, source_device: e.target.value })} /></label>
                <label>Idempotency key<input value={punchForm.idempotency_key} onChange={(e) => setPunchForm({ ...punchForm, idempotency_key: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Log punch</Button></div>
              </form>
              {!!attendance.length && (
                <ul className="perms" style={{ marginTop: 10 }}>
                  {attendance.slice(0, 10).map((a) => <li key={a.id}>{a.staff_code} · {a.direction.toUpperCase()} at {a.punch_at} ({a.source_device})</li>)}
                </ul>
              )}
            </Card>
          )}
        </div>
      )}

      {!loading && tab === "payroll" && (
        <div className="page-stack">
          {canConfig && (
            <>
              <Card>
                <h2>Facility payroll rules (no hardcoded statutory rates)</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => savePayrollConfig(payrollCfg).then(() => undefined), "Payroll configuration saved.");
                }}>
                  <label>Currency<input value={payrollCfg.currency} onChange={(e) => setPayrollCfg({ ...payrollCfg, currency: e.target.value.toUpperCase() })} /></label>
                  <label>SSF base<select value={payrollCfg.ssf_base} onChange={(e) => setPayrollCfg({ ...payrollCfg, ssf_base: e.target.value as "basic" | "gross" })}><option value="basic">Basic salary</option><option value="gross">Gross pay</option></select></label>
                  <label>SSF employee %<input value={payrollCfg.ssf_employee_percent} onChange={(e) => setPayrollCfg({ ...payrollCfg, ssf_employee_percent: e.target.value })} /></label>
                  <label>SSF employer %<input value={payrollCfg.ssf_employer_percent} onChange={(e) => setPayrollCfg({ ...payrollCfg, ssf_employer_percent: e.target.value })} /></label>
                  <div className="form-actions"><Button type="submit">Save payroll config</Button></div>
                </form>
              </Card>
              <Card>
                <h2>Staff pay structure</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  const allowances = structForm.allowance_code && Number(structForm.allowance_amt) > 0
                    ? { [structForm.allowance_code]: structForm.allowance_amt } : {};
                  const deductions = structForm.deduction_code && Number(structForm.deduction_amt) > 0
                    ? { [structForm.deduction_code]: structForm.deduction_amt } : {};
                  void runAction(() => savePayStructure({
                    staff_id: Number(structForm.staff_id), effective_from: structForm.effective_from,
                    basic_salary: structForm.basic_salary, allowances, deductions,
                  }).then(() => undefined), "Pay structure saved.");
                }}>
                  <label>Staff<select required value={structForm.staff_id} onChange={(e) => setStructForm({ ...structForm, staff_id: e.target.value })}><option value="">Select staff</option>{staffList.map((s) => <option key={s.id} value={s.id}>{s.staff_code} · {s.full_name}</option>)}</select></label>
                  <label>Effective from<input type="date" required value={structForm.effective_from} onChange={(e) => setStructForm({ ...structForm, effective_from: e.target.value })} /></label>
                  <label>Basic salary<input required value={structForm.basic_salary} onChange={(e) => setStructForm({ ...structForm, basic_salary: e.target.value })} /></label>
                  <label>Allowance code<input value={structForm.allowance_code} onChange={(e) => setStructForm({ ...structForm, allowance_code: e.target.value.toUpperCase() })} /></label>
                  <label>Allowance amount<input value={structForm.allowance_amt} onChange={(e) => setStructForm({ ...structForm, allowance_amt: e.target.value })} /></label>
                  <div className="form-actions"><Button type="submit">Save structure</Button></div>
                </form>
                {!!structures.length && <p className="hint" style={{ marginTop: 8 }}>{structures.length} pay structure(s) configured.</p>}
              </Card>
            </>
          )}
          {canPayRun && (
            <Card>
              <h2>Create payroll run</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => createPayRun({
                  period_year: Number(runForm.period_year), period_month: Number(runForm.period_month),
                }).then(() => undefined), "Pay run created.");
              }}>
                <label>Year<input type="number" required value={runForm.period_year} onChange={(e) => setRunForm({ ...runForm, period_year: e.target.value })} /></label>
                <label>Month<input type="number" min="1" max="12" required value={runForm.period_month} onChange={(e) => setRunForm({ ...runForm, period_month: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Create pay run</Button></div>
              </form>
            </Card>
          )}
          <Card>
            <h2>Pay runs</h2>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Run #</th><th>Period</th><th>Gross</th><th>Deductions</th><th>Net</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>
                  {payruns.length ? payruns.map((run) => (
                    <tr key={run.id}>
                      <td><strong>{run.run_number}</strong></td>
                      <td>{formatPayPeriod(run.period_year, run.period_month)}</td>
                      <td>{payrollCfg.currency} {run.total_gross}</td>
                      <td>{payrollCfg.currency} {run.total_deductions}</td>
                      <td><strong>{payrollCfg.currency} {run.total_net}</strong></td>
                      <td><Badge tone={payrunTone(run.status)}>{run.status}</Badge></td>
                      <td>
                        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                          {canPayRun && (run.status === "draft" || run.status === "calculated") && (
                            <Button type="button" variant="secondary" onClick={() => void runAction(() => calculatePayRun(run.id).then(() => undefined), `Calculated ${run.run_number}.`)}>Calculate</Button>
                          )}
                          {canPayApprove && run.status === "calculated" && (
                            <Button type="button" variant="secondary" onClick={() => void runAction(() => approvePayRun(run.id).then(() => undefined), `Approved ${run.run_number}.`)}>Approve</Button>
                          )}
                          {canPayApprove && (run.status === "calculated" || run.status === "approved") && (
                            <Button type="button" onClick={() => void runAction(() => finalisePayRun(run.id).then(() => undefined), `Finalised ${run.run_number} (immutable).`)}>Finalise</Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )) : <tr><td colSpan={7} className="empty">No payroll runs yet.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {!loading && tab === "clearance" && (
        <div className="page-stack">
          {canWrite && (
            <Card>
              <h2>Initiate staff offboarding clearance</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => initiateClearance({
                  staff_id: Number(clrForm.staff_id), notes: clrForm.notes,
                }).then(() => setClrForm({ staff_id: "", notes: "" })), "Offboarding clearance initiated.");
              }}>
                <label>Staff<select required value={clrForm.staff_id} onChange={(e) => setClrForm({ ...clrForm, staff_id: e.target.value })}><option value="">Select staff</option>{staffList.map((s) => <option key={s.id} value={s.id}>{s.staff_code} · {s.full_name}</option>)}</select></label>
                <label>Notes<input value={clrForm.notes} onChange={(e) => setClrForm({ ...clrForm, notes: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Start clearance</Button></div>
              </form>
            </Card>
          )}
          <Card>
            <h2>Clearance checklists</h2>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Staff</th><th>Active privileges</th><th>Checklist</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {clearances.length ? clearances.map((c) => (
                    <tr key={c.id}>
                      <td>{c.staff_code} · {c.staff_name}</td>
                      <td>{c.active_privilege_count}</td>
                      <td>
                        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                          {(["privileges_revoked", "handover_completed", "assets_returned", "accounts_settled"] as const).map((field) => (
                            <label key={field} className="check-option">
                              <input type="checkbox" disabled={!canWrite || c.status === "cleared"} checked={c[field]} onChange={(e) => {
                                void runAction(() => updateClearance(c.id, { [field]: e.target.checked }).then(() => undefined), "Checklist updated.");
                              }} />
                              {field.replaceAll("_", " ")}
                            </label>
                          ))}
                        </div>
                      </td>
                      <td><Badge tone={c.status === "cleared" ? "success" : "warning"}>{c.status.replaceAll("_", " ")}</Badge></td>
                      <td>{canWrite && clearanceReady(c) ? <Button type="button" onClick={() => void runAction(() => completeClearance(c.id).then(() => undefined), "Staff clearance completed.")}>Mark cleared</Button> : "—"}</td>
                    </tr>
                  )) : <tr><td colSpan={5} className="empty">No offboarding clearances initiated.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
