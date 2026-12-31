import { useEffect, useState, type FormEvent } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { MoreHorizontal } from "lucide-react";
import "./patient-access.css";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError } from "../../../shared/api/session";
import { useAuth } from "../../auth/AuthProvider";
import { canManagePatientAccess, hasFacilityPermission, hasPermission } from "../../auth/access";
import { LifecycleConfirmationDialog } from "../../../shared/components/LifecycleConfirmationDialog";
import { Button, Card, PageHeader } from "../../../shared/components/ui";
import { PatientReferenceLabel, PatientReferencePicker } from "../components/PatientReferencePicker";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { accessDepartments, accessGrants, accessRequests, applyAccess, previewAccess,
  purposes, decisions, revocations, type AccessGrant, type AccessRequest, type DepartmentChoice } from "../accessApi";

type PendingAction = { title: string; resource: string; path: string; body: object; reason: string; options: { value: string; label: string }[]; dependencies: string[] };
const dateText = (value: string) => new Date(value).toLocaleString();

export default function PatientAccessPage() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const canRequest = hasPermission(user, "registration.read") && hasPermission(user, "registration.write");
  const canDecide = hasFacilityPermission(user, "registration.read") && hasFacilityPermission(user, "registration.grant_patient_access");
  const canRevoke = hasFacilityPermission(user, "registration.read") && hasFacilityPermission(user, "registration.revoke_patient_access");
  const [requests, setRequests] = useState<AccessRequest[]>([]);
  const [grants, setGrants] = useState<AccessGrant[]>([]);
  const [departments, setDepartments] = useState<DepartmentChoice[]>([]);
  const [patient, setPatient] = useState(params.get("patient") ?? "");
  const [department, setDepartment] = useState("");
  const [purpose, setPurpose] = useState(purposes[0].value);
  const [expiry, setExpiry] = useState("");
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [revision, setRevision] = useState(0);
  const [requestPage, setRequestPage] = useState(1);
  const [grantPage, setGrantPage] = useState(1);
  const [moreRequests, setMoreRequests] = useState(false);
  const [moreGrants, setMoreGrants] = useState(false);
  const allowed = canManagePatientAccess(user);
  const loadKey = JSON.stringify([user?.id, user?.facility, user?.staff?.department, requestPage, grantPage, revision]);
  const [loadResult, setLoadResult] = useState<{ key: string; state: "ready" | "denied" | "error" } | null>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!allowed) return;
    let active = true;
    void Promise.all([accessRequests(requestPage), accessGrants(grantPage), accessDepartments()]).then(([r, g, d]) => {
      if (active) { setRequests(r.results); setGrants(g.results); setMoreRequests(Boolean(r.next)); setMoreGrants(Boolean(g.next)); setDepartments(d); setLoadResult({ key: loadKey, state: "ready" }); }
    }).catch((e: unknown) => {
      if (active) {
        setRequests([]); setGrants([]); setDepartments([]);
        setLoadResult({ key: loadKey, state: e instanceof ApiError && (e.status === 403 || e.status === 401) ? "denied" : "error" });
      }
    });
    return () => { active = false; };
  }, [allowed, loadKey, requestPage, grantPage]);

  async function prepare(title: string, resource: string, previewPath: string, path: string, body: object,
    options: { value: string; label: string }[], selected: string) {
    setError(""); setNotice(""); setBusy(true);
    try {
      const preview = await previewAccess(previewPath, body);
      if (!preview.confirmation || preview.blockers.length) throw new Error(preview.blockers.join(" ") || "Review is unavailable.");
      setPending({ title, resource, path, body: { ...body, confirmation: preview.confirmation }, options,
        reason: selected, dependencies: preview.dependencies });
    } catch (e) { setError(e instanceof Error ? e.message : "Could not prepare this action."); }
    finally { setBusy(false); }
  }

  function requestAccess(event: FormEvent) {
    event.preventDefault();
    if (!expiry || !department) return;
    const body = { patient: patient.trim(), department: Number(department), purpose, expires_at: new Date(expiry).toISOString() };
    void prepare("Request department access", "Patient access request", "/requests/preview/", "/requests/create/", body, purposes, purpose);
  }
  function decide(row: AccessRequest, action: "approve" | "reject", reason: string) {
    const path = "/requests/" + row.id;
    void prepare(action === "approve" ? "Approve access" : "Reject access", "Request " + row.id,
      path + "/preview/", path + "/decide/", { action, reason }, decisions.filter(r => action === "approve"
        ? r.value === "appropriate_access" : r.value !== "appropriate_access"), reason);
  }
  function revoke(row: AccessGrant, revokeReason: string) {
    const path = "/grants/" + row.id;
    void prepare("Revoke department access", "Grant " + row.id, path + "/preview/", path + "/revoke/",
      { reason: revokeReason }, revocations, revokeReason);
  }
  if (!allowed || (loadResult?.key === loadKey && loadResult.state === "denied"))
    return <FeedbackMessage kind="error">Department access requires an active staff profile in this facility and the appropriate registration permissions. Contact your hospital administrator.</FeedbackMessage>;
  if (!loadResult || loadResult.key !== loadKey)
    return <p role="status">Loading department access…</p>;
  if (loadResult.state === "error")
    return <FeedbackMessage kind="error">Department access could not be loaded. <Button variant="secondary" onClick={() => setRevision(v => v + 1)}>Retry</Button></FeedbackMessage>;
  const departmentName = (id: number) => departments.find(d => d.id === id)?.name ?? "Department " + id;

  return <div className="page-stack">
    <PageHeader eyebrow="Patient authorization" title="Department access" description="Request, independently approve and revoke time-limited access to patient records." />
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
    {canRequest && <Card><h2>Request access</h2><p className="text-slate-600">Find a patient, choose the department and purpose, then review the request.</p>
      <form className="form-grid" onSubmit={requestAccess}>
        <div className="col-span-full"><PatientReferencePicker value={patient} onChange={setPatient} /></div>
        <label>Department<select required value={department} onChange={e => setDepartment(e.target.value)}><option value="">Select department</option>
          {departments.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label>Purpose<select value={purpose} onChange={e => setPurpose(e.target.value)}>{purposes.map(p => <option key={p.value} value={p.value}>{p.label}</option>)}</select></label>
        <label>Access expires<input type="datetime-local" required value={expiry} onChange={e => setExpiry(e.target.value)} /></label>
        <Button disabled={busy || !patient}>Review request</Button>
      </form></Card>}
    <Card>
      <h2>Access requests</h2>
      <p className="text-sm text-slate-600">Review requests and their decisions. Use the Actions menu to review a pending request.</p>
      {!requests.length ? <p>No visible requests.</p> : <div className="mt-4 overflow-x-auto" role="region" aria-label="Access requests table" tabIndex={0}>
        <table className="patient-access-table">
          <thead className="bg-slate-100 text-slate-700"><tr>
            {["Patient", "Department", "Purpose", "Status", "Requested", "Access expires", "Decision / actions"].map(h => <th key={h} scope="col" className="border-b border-slate-200 px-3 py-3">{h}</th>)}
          </tr></thead>
          <tbody>{requests.map(row => {
            const actionable = canDecide && row.status === "pending" && row.requester_id !== user?.id
              && user?.staff?.department !== departments.find(d => d.id === row.department_id)?.code;
            return <tr key={row.id} className="border-b border-slate-200 align-top">
              <td className="px-3 py-4 font-medium"><PatientReferenceLabel id={row.patient_id} /></td>
              <td className="px-3 py-4">{departmentName(row.department_id)}</td>
              <td className="px-3 py-4">{purposes.find(p => p.value === row.purpose)?.label ?? row.purpose.replaceAll("_", " ")}</td>
              <td className="px-3 py-4"><span className={`inline-block rounded-full px-2 py-1 font-medium ${row.status === "pending" ? "bg-amber-100 text-amber-900" : row.status === "approved" ? "bg-emerald-100 text-emerald-900" : "bg-slate-100 text-slate-700"}`}>{row.status}</span></td>
              <td className="px-3 py-4">{dateText(row.created_at)}<div className="text-xs text-slate-600">Staff #{row.requester_id}</div></td>
              <td className="px-3 py-4">{dateText(row.requested_expires_at)}</td>
              <td className="min-w-48 px-3 py-4">
                {actionable ? <ActionMenu>
                  <DropdownMenu.Item className="access-menu-item" onSelect={() => decide(row, "approve", "appropriate_access")}>Approve access</DropdownMenu.Item>
                  <ReasonMenu label="Reject access" options={decisions.filter(r => r.value !== "appropriate_access")} onSelect={reason => decide(row, "reject", reason)} />
                </ActionMenu> : <>
                  <div>{row.decision_reason ? decisions.find(r => r.value === row.decision_reason)?.label ?? row.decision_reason.replaceAll("_", " ") : "—"}</div>
                  {row.decided_by_id && <div className="text-xs text-slate-600">Staff #{row.decided_by_id}{row.decided_at && ` · ${dateText(row.decided_at)}`}</div>}
                </>}
              </td>
            </tr>;
          })}</tbody>
        </table>
      </div>}
      <div className="patient-profile-actions"><Button variant="secondary" disabled={requestPage === 1} onClick={() => setRequestPage(p => p - 1)}>Previous requests</Button>
        <Button variant="secondary" disabled={!moreRequests} onClick={() => setRequestPage(p => p + 1)}>Next requests</Button></div>
    </Card>
    <Card>
      <h2>Grants and history</h2>
      <p className="text-sm text-slate-600">Current and past access grants, including expiry and closure details.</p>
      {!grants.length ? <p>No visible grants.</p> : <div className="mt-4 overflow-x-auto" role="region" aria-label="Grants and history table" tabIndex={0}>
        <table className="patient-access-table">
          <thead className="bg-slate-100 text-slate-700"><tr>
            {["Patient", "Department", "Purpose", "Status", "Issued", "Expires / closed", "Actions"].map(h => <th key={h} scope="col" className="border-b border-slate-200 px-3 py-3">{h}</th>)}
          </tr></thead>
          <tbody>{grants.map(row => {
            const active = !row.closed_at && new Date(row.expires_at).getTime() > now;
            return <tr key={row.id} className="border-b border-slate-200 align-top">
              <td className="px-3 py-4 font-medium"><PatientReferenceLabel id={row.patient_id} /></td>
              <td className="px-3 py-4">{departmentName(row.department_id)}</td>
              <td className="px-3 py-4">{purposes.find(p => p.value === row.purpose)?.label ?? row.purpose.replaceAll("_", " ")}</td>
              <td className="px-3 py-4"><span className={`inline-block rounded-full px-2 py-1 font-medium ${active ? "bg-emerald-100 text-emerald-900" : "bg-slate-100 text-slate-700"}`}>{active ? "Active" : (row.closure || "Expired").replaceAll("_", " ")}</span>
                {row.closure_reason && <div className="text-xs text-slate-600">{row.closure_reason.replaceAll("_", " ")}</div>}
              </td>
              <td className="px-3 py-4">{dateText(row.issued_at)}<div className="text-xs text-slate-600">Staff #{row.issued_by_id}</div></td>
              <td className="px-3 py-4">{dateText(row.expires_at)}
                {row.closed_at && <div className="text-xs text-slate-600">Closed {dateText(row.closed_at)}{row.closed_by_id && ` · Staff #${row.closed_by_id}`}</div>}
              </td>
              <td className="px-3 py-4">
                <ActionMenu>
                  <DropdownMenu.Item asChild className="access-menu-item"><Link to={`/patients/${row.patient_id}`}>Open patient</Link></DropdownMenu.Item>
                  {canRequest && <DropdownMenu.Item className="access-menu-item" onSelect={() => {
                    setPatient(row.patient_id); setDepartment(String(row.department_id)); setPurpose(row.purpose); setExpiry("");
                    setParams({ patient: row.patient_id }, { replace: true }); window.scrollTo({ top: 0, behavior: "smooth" });
                  }}>Request renewal</DropdownMenu.Item>}
                  {active && canRevoke && <><DropdownMenu.Separator className="access-menu-separator" />
                    <ReasonMenu label="Revoke access" options={revocations} onSelect={reason => revoke(row, reason)} /></>}
                </ActionMenu>
              </td>
            </tr>;
          })}</tbody>
        </table>
      </div>}
      <div className="patient-profile-actions"><Button variant="secondary" disabled={grantPage === 1} onClick={() => setGrantPage(p => p - 1)}>Previous grants</Button>
        <Button variant="secondary" disabled={!moreGrants} onClick={() => setGrantPage(p => p + 1)}>Next grants</Button></div>
    </Card>
    {pending && <LifecycleConfirmationDialog open onOpenChange={open => { if (!open) setPending(null); }}
      title={pending.title} resource={pending.resource} dependencies={pending.dependencies} requiresPassword
      initialReason={pending.reason}
      reasonOptions={pending.options.filter(r => r.value === pending.reason)}
      onConfirm={async (selected, _, password) => {
        const body = pending.body as Record<string, unknown>;
        // A different decision reason requires a fresh preview.
        if ((pending.title === "Approve access" || pending.title === "Reject access" || pending.title === "Revoke department access") && selected !== pending.reason)
          throw new Error("Choose the reason before reviewing this action.");
        await applyAccess(pending.path, { ...body, password, confirmed: true });
        setNotice("Action completed."); setRevision(v => v + 1);
      }}/>}
  </div>;
}

function ActionMenu({ children }: { children: React.ReactNode }) {
  return <DropdownMenu.Root>
    <DropdownMenu.Trigger className="access-menu-trigger" aria-label="Record actions"><MoreHorizontal size={18} /></DropdownMenu.Trigger>
    <DropdownMenu.Portal><DropdownMenu.Content className="access-menu-content" align="end" sideOffset={5}>
      {children}
    </DropdownMenu.Content></DropdownMenu.Portal>
  </DropdownMenu.Root>;
}

function ReasonMenu({ label, options, onSelect }: { label: string; options: { value: string; label: string }[]; onSelect: (reason: string) => void }) {
  return <DropdownMenu.Sub>
    <DropdownMenu.SubTrigger className="access-menu-item">{label}<span className="access-menu-arrow">›</span></DropdownMenu.SubTrigger>
    <DropdownMenu.Portal><DropdownMenu.SubContent className="access-menu-content" sideOffset={4}>
      <DropdownMenu.Label className="access-menu-label">Choose a reason</DropdownMenu.Label>
      {options.map(option => <DropdownMenu.Item key={option.value} className="access-menu-item" onSelect={() => onSelect(option.value)}>{option.label}</DropdownMenu.Item>)}
    </DropdownMenu.SubContent></DropdownMenu.Portal>
  </DropdownMenu.Sub>;
}
