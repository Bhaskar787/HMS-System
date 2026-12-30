import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError } from "../../../shared/api/session";
import { useAuth } from "../../auth/AuthProvider";
import { canManagePatientAccess, hasFacilityPermission, hasPermission } from "../../auth/access";
import { LifecycleConfirmationDialog } from "../../../shared/components/LifecycleConfirmationDialog";
import { Button, Card, PageHeader } from "../../../shared/components/ui";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { accessDepartments, accessGrants, accessRequests, applyAccess, previewAccess,
  purposes, decisions, revocations, type AccessGrant, type AccessRequest, type DepartmentChoice } from "../accessApi";
import { patientDateTime } from "../patientFormatting";

type PendingAction = { title: string; resource: string; path: string; body: object; reason: string; options: { value: string; label: string }[]; dependencies: string[] };
const dateText = (value: string) => patientDateTime(value);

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
  const [reason, setReason] = useState("appropriate_access");
  const [revokeReason, setRevokeReason] = useState("security_concern");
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
  function decide(row: AccessRequest, action: "approve" | "reject") {
    const path = "/requests/" + row.id;
    const effectiveReason = action === "approve"
      ? "appropriate_access"
      : (reason === "appropriate_access" ? (decisions.find(r => r.value !== "appropriate_access")?.value ?? reason) : reason);
    void prepare(action === "approve" ? "Approve access" : "Reject access", "Request " + row.id,
      path + "/preview/", path + "/decide/", { action, reason: effectiveReason }, decisions.filter(r => action === "approve"
        ? r.value === "appropriate_access" : r.value !== "appropriate_access"), effectiveReason);
  }
  function revoke(row: AccessGrant) {
    const path = "/grants/" + row.id;
    void prepare("Revoke department access", "Grant " + row.id, path + "/preview/", path + "/revoke/",
      { reason: revokeReason }, revocations, revokeReason);
  }
  if (!allowed || (loadResult?.key === loadKey && loadResult.state === "denied"))
    return <FeedbackMessage kind="error">Department access requires an active staff profile in this facility and the appropriate registration permissions. Contact your hospital administrator.</FeedbackMessage>;
  if (!loadResult)
    return <p role="status">Loading department access…</p>;
  if (loadResult.state === "error")
    return <FeedbackMessage kind="error">Department access could not be loaded. <Button variant="secondary" onClick={() => setRevision(v => v + 1)}>Retry</Button></FeedbackMessage>;
  const departmentName = (id: number) => departments.find(d => d.id === id)?.name ?? "Department " + id;
  const pageRefreshing = loadResult.key !== loadKey;

  return <div className="page-stack">
    <PageHeader eyebrow="Patient authorization" title="Department access" description="Request, independently approve and revoke time-limited access to patient records." />
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
    {canRequest && <Card><h2>Request access</h2><p>Use an already authorized patient reference. If you cannot find the patient, contact central registration.</p>
      <form className="form-grid" onSubmit={requestAccess}>
        <label>Patient reference (UUID) *<input required value={patient} onChange={e => setPatient(e.target.value)} /></label>
        <label>Department *<select required value={department} onChange={e => setDepartment(e.target.value)}><option value="">Select department</option>
          {departments.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label>Purpose<select value={purpose} onChange={e => setPurpose(e.target.value)}>{purposes.map(p => <option key={p.value} value={p.value}>{p.label}</option>)}</select></label>
        <label>Access expires *<input type="datetime-local" required value={expiry} onChange={e => setExpiry(e.target.value)} /></label>
        <Button disabled={busy}>Review request</Button>
      </form></Card>}
    <Card><h2>Access requests</h2>{canDecide && <label>Rejection reason<select value={reason === "appropriate_access" ? (decisions.find(r => r.value !== "appropriate_access")?.value ?? "") : reason} onChange={e => setReason(e.target.value)}>
      {decisions.filter(r => r.value !== "appropriate_access").map(r => <option key={r.value} value={r.value}>{r.label}</option>)}</select></label>}
      {!requests.length && <p>No visible requests.</p>}
      {requests.map(row => <div className="patient-section-help" key={row.id}>
        <p>{departmentName(row.department_id)} · {row.status} · {row.purpose.replaceAll("_", " ")}</p>
        <p>Patient reference {row.patient_id} · Until {dateText(row.requested_expires_at)}</p>
        <p>Requested by staff #{row.requester_id} · {dateText(row.created_at)}{row.decision_reason && ` · ${row.decision_reason.replaceAll("_", " ")}`}</p>
        {canDecide && row.status === "pending" && row.requester_id !== user?.id
          && user?.staff?.department !== departments.find(d => d.id === row.department_id)?.code && <div className="patient-profile-actions">
          <Button disabled={busy || pageRefreshing} onClick={() => decide(row, "approve")}>Approve</Button>
          <Button variant="secondary" disabled={busy || pageRefreshing} onClick={() => decide(row, "reject")}>Reject</Button></div>}
      </div>)}
      <div className="patient-profile-actions"><Button variant="secondary" disabled={pageRefreshing || requestPage === 1} onClick={() => setRequestPage(p => p - 1)}>Previous requests</Button>
        <Button variant="secondary" disabled={pageRefreshing || !moreRequests} onClick={() => setRequestPage(p => p + 1)}>Next requests</Button></div></Card>
    <Card><h2>Grants and history</h2>{canRevoke && <label>Revocation reason<select value={revokeReason} onChange={e => setRevokeReason(e.target.value)}>
      {revocations.map(r => <option key={r.value} value={r.value}>{r.label}</option>)}</select></label>}{!grants.length && <p>No visible grants.</p>}
      {grants.map(row => {
        const active = !row.closed_at && new Date(row.expires_at).getTime() > now;
        return <div className="patient-section-help" key={row.id}>
          <p>{departmentName(row.department_id)} · {active ? "Active" : row.closure || "Expired"} · Until {dateText(row.expires_at)}</p>
          <p>Patient reference {row.patient_id}</p>
          <p>Issued by staff #{row.issued_by_id} · {dateText(row.issued_at)}{row.closed_at && ` · Closed ${dateText(row.closed_at)}`}</p>
          {row.closure_reason && <p>Reason {row.closure_reason.replaceAll("_", " ")}{row.closed_by_id && ` · Staff #${row.closed_by_id}`}</p>}
          <div className="patient-profile-actions">
            {active && canRevoke && <Button variant="secondary" disabled={busy} onClick={() => revoke(row)}>Revoke</Button>}
            {canRequest && <Button variant="secondary" onClick={() => { setPatient(row.patient_id); setDepartment(String(row.department_id)); setPurpose(row.purpose); setExpiry(""); setParams({ patient: row.patient_id }, { replace: true }); window.scrollTo({ top: 0 }); }}>Request renewal</Button>}
            <Link to={`/patients/${row.patient_id}`}>Open patient if authorized</Link>
          </div>
        </div>;
      })}
      <div className="patient-profile-actions"><Button variant="secondary" disabled={grantPage === 1} onClick={() => setGrantPage(p => p - 1)}>Previous grants</Button>
        <Button variant="secondary" disabled={!moreGrants} onClick={() => setGrantPage(p => p + 1)}>Next grants</Button></div></Card>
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
