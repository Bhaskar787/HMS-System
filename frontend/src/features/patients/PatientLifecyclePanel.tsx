import * as Dialog from "@radix-ui/react-dialog";
import { useEffect, useState } from "react";
import { api, facilityApi } from "../../shared/api/client";
import { LifecycleConfirmationDialog } from "../../shared/components/LifecycleConfirmationDialog";
import { Button } from "../../shared/components/ui";
import { patientDate } from "./patientFormatting";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { useAuth } from "../auth/AuthProvider";
import { portalActions, canRecordConsent, canWithdrawConsent } from "./patientLifecyclePresentation";

type Account = { id: number | null; state: string; actions: string[] };
type Consent = { id: number; kind: string; text_version: string; granted_at: string; withdrawn_at: string | null };
type Preview = { dependencies: string[]; blockers: string[]; confirmation: string | null };
type Action = { path: string; label: string; resource: string; facilityWide?: boolean };

const labels: Record<string, string> = {
  active: "Portal active", suspended: "Portal suspended", unavailable: "Portal unavailable",
  verification_required: "Verification required", consent_required: "Consent required",
  portal_link: "Portal linking", treatment_and_data: "Treatment and data",
};
const reasons = [
  { value: "security_concern", label: "Security concern" },
  { value: "patient_request", label: "Patient request" },
  { value: "administrative_correction", label: "Administrative correction" },
  { value: "consent_withdrawal", label: "Consent withdrawal" },
];

function LifecycleReview({ action, onClose, onDone }: {
  action: Action; onClose: () => void; onDone: () => Promise<void>;
}) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let current = true;
    const request = action.facilityWide ? facilityApi : api;
    void request<Preview>(action.path).then(data => { if (current) setPreview(data); })
      .catch(() => { if (current) setError("Could not review this action."); });
    return () => { current = false; };
  }, [action, revision]);
  if (!preview) return <Dialog.Root open onOpenChange={open => { if (!open) onClose(); }}>
    <Dialog.Portal>
      <Dialog.Overlay className="dialog-backdrop" />
      <Dialog.Content className="dialog" aria-label="Review action">
        <Dialog.Title asChild><h2>Review action</h2></Dialog.Title>
        <p role={error ? "alert" : "status"}>{error || "Reviewing dependencies…"}</p>
        <div className="dialog-actions">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          {error && <Button type="button" onClick={() => { setError(""); setRevision(n => n + 1); }}>Retry</Button>}
        </div>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
  return <LifecycleConfirmationDialog key={revision} open onOpenChange={open => { if (!open) onClose(); }}
    title={action.label} resource={action.resource} dependencies={[...preview.dependencies, ...preview.blockers]}
    reasonOptions={reasons} requiresPassword blocked={!preview.confirmation || !!preview.blockers.length}
    onRefresh={() => { setPreview(null); setError(""); setRevision(n => n + 1); }}
    onConfirm={async (reason, _typed, password) => {
      if (!preview.confirmation) throw new Error("Review this action again.");
      const request = action.facilityWide ? facilityApi : api;
      await request(action.path, { method: "POST", body: JSON.stringify({
        confirmation: preview.confirmation, reason, password, confirmed: true,
      }) });
      onClose();
      await onDone();
    }} />;
}

export function PatientLifecyclePanel({ patientId }: { patientId: string }) {
  const { user } = useAuth();
  const portal = hasPermission(user, "portal.manage_account_status") && isModuleEnabled(user, "portal");
  const consent = hasPermission(user, "registration.manage_consent") &&
    hasPermission(user, "registration.write") && isModuleEnabled(user, "registration");
  const [account, setAccount] = useState<Account | null>(null);
  const [history, setHistory] = useState<Consent[]>([]);
  const [action, setAction] = useState<Action | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [recordKind, setRecordKind] = useState("");
  const [attested, setAttested] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let current = true;
    const load = async () => {
      const [accountRes, consentRes] = await Promise.allSettled([
        portal ? facilityApi<Account>(`/api/v1/portal/patients/${encodeURIComponent(patientId)}/account-status/`) : Promise.resolve(null),
        consent ? api<Consent[]>(`/api/v1/portal/patients/${encodeURIComponent(patientId)}/consents/`) : Promise.resolve([] as Consent[]),
      ]);
      if (!current) return;
      const errors: string[] = [];
      if (accountRes.status === "fulfilled") setAccount(accountRes.value);
      else if (portal) { setAccount(null); errors.push("Portal status is unavailable for this scope."); }
      if (consentRes.status === "fulfilled") setHistory(consentRes.value);
      else if (consent) { setHistory([]); errors.push("Consent history is unavailable for this scope."); }
      setError(errors.join(" "));
    };
    void load();
    return () => { current = false; };
  }, [patientId, portal, consent, revision]);
  async function record() {
    if (!canRecordConsent(recordKind, attested, busy)) return;
    setBusy(true); setError("");
    try {
      await api(`/api/v1/portal/patients/${encodeURIComponent(patientId)}/consents/`, {
        method: "POST", body: JSON.stringify({ kind: recordKind, attested }),
      });
      setRecordKind(""); setAttested(false); setRevision(n => n + 1);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Could not record consent."); }
    finally { setBusy(false); }
  }
  if (!portal && !consent) return null;
  return <section className="card patient-profile-section">
    <h2>Portal access and consent</h2>
    {error && <p role="alert">{error}</p>}
    {portal && account && <div className="patient-record-entry">
      <strong>{labels[account.state] || account.state}</strong>
      <div className="dialog-actions">{portalActions(account.actions).map(value => <button key={value} type="button"
        className="button button-secondary" onClick={() => setAction({
          path: `/api/v1/portal/accounts/${account.id}/lifecycle/${value}/`,
          facilityWide: true,
          resource: `Portal account #${account.id}`,
          label: value === "suspend" ? "Suspend portal account" : "Restore portal account",
        })}>{value === "suspend" ? "Suspend portal" : "Restore portal"}</button>)}</div>
    </div>}
    {consent && <>
      <h3>Consent history</h3>
      {!history.length && <p>No consent records available.</p>}
      {history.map(item => <div key={item.id} className="patient-record-entry">
        <strong>{labels[item.kind] || item.kind}</strong>
        <p>{item.withdrawn_at ? "Withdrawn" : "Active"} · Version {item.text_version} · {patientDate(item.granted_at)}</p>
        {canWithdrawConsent(item.withdrawn_at) && <Button type="button" variant="secondary"
          onClick={() => setAction({ path: `/api/v1/portal/consents/${item.id}/withdraw/`, label: "Withdraw consent", resource: `Consent #${item.id}` })}>Withdraw</Button>}
      </div>)}
      <form onSubmit={event => { event.preventDefault(); void record(); }}>
        <label>Consent type <select value={recordKind} onChange={event => setRecordKind(event.target.value)} disabled={busy}>
          <option value="">Select consent</option><option value="treatment_and_data">Treatment and data</option>
          <option value="portal_link">Portal linking</option>
        </select></label>
        <label><input type="checkbox" checked={attested} onChange={event => setAttested(event.target.checked)} disabled={busy}/>
          Patient consent was obtained and documented</label>
        <button className="button button-secondary" disabled={!canRecordConsent(recordKind, attested, busy)}>Record consent</button>
      </form>
    </>}
    {action && <LifecycleReview action={action} onClose={() => setAction(null)}
      onDone={async () => { setRevision(n => n + 1); }}/>}
  </section>;
}
