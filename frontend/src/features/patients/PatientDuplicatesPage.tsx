import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { api } from "../../shared/api/client";
import { searchPatients } from "./api";
import { patientDate, patientDateTime, patientIdentifierLabel, patientSexLabel } from "./patientFormatting";
import { beginSubmission, canReviewDuplicates } from "./mergePresentation";
import { Button, Card, PageHeader } from "../../shared/components/ui";
import FeedbackMessage from "../../shared/components/FeedbackMessage";

type Person = { id: string; uhid: string; name: string; dob?: string | null; sex?: string;
  contacts?: { kind: string; current: boolean; masked: string }[];
  identifiers?: { kind: string; last4: string; active: boolean }[] };
type Preview = { source: Person; canonical: Person; counts: Record<string, number>;
  dependencies_by_patient?: Record<string, { appointments: Record<string, number>; consents: { kind: string; withdrawn: boolean }[]; portal_account: boolean }>;
  warnings: string[]; blockers: string[]; confirmation: string | null; reason?: string; requester?: string };
type Pending = { id: string; source: string; canonical: string; requester: string; expires_at: string };
type History = { id: number; source_id: string; source: string; canonical_id: string; canonical: string;
  requester: string; approver: string; merged_at: string; reason: string };
type HistoricalLookup = { source_id: string; source: string; canonical_id: string; canonical: string; status: string };


const countLabels: Record<string, string> = {
  appointments: "Appointments",
  consents: "Consents",
  contacts: "Contacts",
  identifiers: "Identifiers",
  addresses: "Addresses",
  relationships: "Relationships",
  incoming_relationships: "Linked patient relationships",
  account_users: "Portal login accounts",
  provenance: "Verification records",
  challenges: "Pending verification codes",
};

function Comparison({ person, title }: { person: Person; title: string }) {
  return <section className="patient-profile-section"><h3>{title}</h3><strong>{person.name}</strong>
    <p>{person.uhid}</p><p>{patientDate(person.dob ?? null)} · {patientSexLabel(person.sex ?? "U")}</p>
    {person.contacts?.map((c, i) => <p key={i}>{c.kind === "mobile" ? "Mobile" : "Email"} · {c.masked} · {c.current ? "Current" : "Historical"}</p>)}
    {person.identifiers?.map((c, i) => <p key={i}>{patientIdentifierLabel(c.kind)} · ••••{c.last4} · {c.active ? "Active" : "Historical"}</p>)}
  </section>;
}

export default function PatientDuplicatesPage() {
  const { user } = useAuth();
  const permissions = user?.permissions ?? [];
  const canMerge = hasPermission(user, "registration.merge_patient");
  const canHistory = hasPermission(user, "registration.read_merge_history");
  const [params, setParams] = useSearchParams();
  const sourceId = params.get("source") ?? "";
  const historyId = params.get("history") ?? sourceId;
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<Person[]>([]);
  const [source, setSource] = useState<Person | null>(null);
  const [matches, setMatches] = useState<Person[]>([]);
  const [canonicalQuery, setCanonicalQuery] = useState("");
  const [canonicalMatches, setCanonicalMatches] = useState<Person[]>([]);
  const [canonical, setCanonical] = useState("");
  const [reason, setReason] = useState("");
  const [password, setPassword] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [approvalId, setApprovalId] = useState("");
  const [pending, setPending] = useState<Pending[]>([]);
  const [history, setHistory] = useState<History[]>([]);
  const [lookupUhid, setLookupUhid] = useState("");
  const [lookupResult, setLookupResult] = useState<HistoricalLookup | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) { setSource(null); setMatches([]); setCanonical(""); setHistory([]); setPreview(null); setApprovalId(""); setPassword(""); }
    });
    if (sourceId && hasPermission(user, "registration.review_duplicates")) {
      void api<{ source: Person; candidates: Person[] }>(`/api/v1/patients/${encodeURIComponent(sourceId)}/duplicates/`)
        .then(r => { if (active) { setSource(r.source); setMatches(r.candidates); } })
        .catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : "Review unavailable."); });
    }
    if (historyId && canHistory) {
      void api<{ merges: History[] }>(`/api/v1/patients/${encodeURIComponent(historyId)}/merge-history/`)
        .then(r => { if (active) setHistory(r.merges); })
        .catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : "Merge history unavailable."); });
    }
    return () => { active = false; };
  }, [sourceId, historyId, user, canHistory, revision]);

  useEffect(() => {
    let active = true;
    if (canMerge) void api<{ requests: Pending[] }>("/api/v1/patients/merge-requests/")
      .then(r => { if (active) setPending(r.requests); })
      .catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : "Requests unavailable."); });
    return () => { active = false; };
  }, [canMerge, revision]);

  async function perform(action: () => Promise<void>, keepPreview = false) {
    if (!beginSubmission(inFlight)) return;
    setBusy(true); setError(""); setMessage("");
    try { await action(); }
    catch (e) { setError(e instanceof Error ? e.message : "The operation could not be completed."); if (!keepPreview) setPreview(null); setPassword(""); }
    finally { inFlight.current = false; setBusy(false); }
  }
  function search(event: FormEvent) {
    event.preventDefault();
    void perform(async () => { const r = await searchPatients(query); setFound(r.results); });
  }
  function selectSource(id: string) {
    setError(""); setMessage(""); setFound([]); setReason(""); setCanonicalMatches([]); setParams({ source: id });
  }
  function searchCanonical(event: FormEvent) {
    event.preventDefault();
    void perform(async () => { const r = await searchPatients(canonicalQuery);
      setCanonicalMatches(r.results.filter(p => p.id !== sourceId)); });
  }
  function lookupHistory(event: FormEvent) {
    event.preventDefault();
    setLookupResult(null);
    void perform(async () => {
      const result = await api<HistoricalLookup>(`/api/v1/patients/merge-history/lookup/?uhid=${encodeURIComponent(lookupUhid.trim())}`);
      setLookupResult(result); setParams({ history: result.source_id });
    });
  }
  function requestPreview(event: FormEvent) {
    event.preventDefault();
    void perform(async () => {
      const p = await api<Preview>(`/api/v1/patients/${encodeURIComponent(sourceId)}/merge-preview/`, {
        method: "POST", body: JSON.stringify({ canonical_id: canonical, reason: reason.trim() }) });
      setApprovalId(""); setPreview(p);
    });
  }
  function approvePreview(id: string) {
    void perform(async () => {
      const p = await api<Preview>(`/api/v1/patients/merge-requests/${encodeURIComponent(id)}/preview/`, { method: "POST" });
      setApprovalId(id); setPreview(p);
    });
  }
  function confirm(event: FormEvent) {
    event.preventDefault();
    if (!preview?.confirmation) return;
    void perform(async () => {
      if (approvalId) {
        const result = await api<{ canonical_id: string }>(`/api/v1/patients/merge-requests/${encodeURIComponent(approvalId)}/approve/`, {
          method: "POST", body: JSON.stringify({ confirmation: preview.confirmation, password }) });
        setMessage("Merge approved. Historical records remain linked to their original patients.");
        setParams({ history: result.canonical_id });
      } else {
        await api(`/api/v1/patients/${encodeURIComponent(sourceId)}/merge-requests/`, { method: "POST",
          body: JSON.stringify({ canonical_id: canonical, reason: reason.trim(), confirmation: preview.confirmation, password }) });
        setMessage("Request submitted for independent approval.");
      }
      setPassword(""); setPreview(null); setApprovalId(""); setRevision(r => r + 1);
    }, true);
  }
  if (!canReviewDuplicates(permissions)) return <FeedbackMessage kind="error">Access unavailable.</FeedbackMessage>;
  return <div className="page-stack patient-profile-page">
    <Link to="/patients">Back to patient directory</Link>
    <PageHeader title="Duplicate patient review" description="Review possible matches. A match alone does not establish identity." />
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    {message && <FeedbackMessage kind="notice">{message}</FeedbackMessage>}
    {canHistory && <Card><h2>Look up a merged UHID</h2>
      <form onSubmit={lookupHistory}><label>Original UHID<input required maxLength={20} value={lookupUhid}
        onChange={e => setLookupUhid(e.target.value)}/></label><Button disabled={busy}>Look up history</Button></form>
      {lookupResult && <p>{lookupResult.source} · Merged into <Link to={`/patients/${lookupResult.canonical_id}`}>{lookupResult.canonical}</Link></p>}
    </Card>}
    {!sourceId && hasPermission(user, "registration.review_duplicates") && <Card>
      <form onSubmit={search}><label>Find source patient<input required minLength={3} value={query} onChange={e => setQuery(e.target.value)}/></label>
        <Button disabled={busy}>Search</Button></form>
      {found.map(p => <p key={p.id}><Button type="button" variant="secondary" onClick={() => selectSource(p.id)}>{p.uhid} · {p.name}</Button></p>)}
    </Card>}
    {source && <Card><h2>Source · {source.uhid}</h2><p>{source.name}</p>
      <h3>Possible matches</h3>{!matches.length && <p>No matching candidates found.</p>}
      {matches.map(p => <p key={p.id}>{p.uhid} · {p.name} · {patientDate(p.dob ?? null)} · {patientSexLabel(p.sex ?? "U")}</p>)}
      {canMerge && !preview && <form onSubmit={searchCanonical}>
        <label>Find another canonical patient<input required minLength={3} value={canonicalQuery} onChange={e => setCanonicalQuery(e.target.value)}/></label>
        <Button disabled={busy}>Search</Button></form>}
      {canMerge && !preview && <form onSubmit={requestPreview}>
        <label>Canonical patient<select required value={canonical} onChange={e => setCanonical(e.target.value)}>
          <option value="">Select a patient</option>{[...new Map([...matches, ...canonicalMatches].map(p => [p.id, p])).values()].map(p => <option key={p.id} value={p.id}>{p.uhid} · {p.name}</option>)}</select></label>
        <label>Reason<textarea required minLength={8} maxLength={500} value={reason} onChange={e => setReason(e.target.value)}/></label>
        <Button disabled={busy}>Review merge</Button></form>}
    </Card>}
    {canMerge && <Card><h2>Requests awaiting your approval</h2>
      {!pending.length && <p>No pending requests from other staff.</p>}
      {pending.map(r => <p key={r.id}>{r.source} → {r.canonical} · Requested by {r.requester} · Expires {patientDateTime(r.expires_at)}{" "}
        <Button type="button" variant="secondary" disabled={busy} onClick={() => approvePreview(r.id)}>Review request</Button></p>)}
    </Card>}
    {preview && <Card><h2>{approvalId ? "Independent approval" : "Review merge request"}</h2>
      <div className="patient-detail-grid"><Comparison title="Source" person={preview.source}/><Comparison title="Canonical" person={preview.canonical}/></div>
      {preview.requester && <p>Requested by {preview.requester}</p>}{preview.reason && <p>Reason: {preview.reason}</p>}
      <h3>Dependencies</h3>
      {Object.entries(preview.dependencies_by_patient ?? {}).map(([id, d]) => <section key={id}>
        <strong>{id === preview.source.id ? "Source" : "Canonical"}</strong>
        <p>Portal account: {d.portal_account ? "Present" : "None"}</p>
        <p>Appointments: {Object.entries(d.appointments).filter(([, n]) => n > 0).map(([k, n]) => `${k.replaceAll("_", " ")}: ${n}`).join(", ") || "None"}</p>
        <p>Consent: {d.consents.map(c => `${c.kind.replaceAll("_", " ")} (${c.withdrawn ? "withdrawn" : "active"})`).join(", ") || "None"}</p>
      </section>)}
      {Object.entries(preview.counts).map(([k,v]) => <p key={k}>{countLabels[k] ?? k.replaceAll("_", " ")}: {v}</p>)}
      {preview.warnings.map(w => <p key={w}>{w}</p>)}{preview.blockers.map(w => <p role="alert" key={w}>{w}</p>)}
      <form onSubmit={confirm}><label>Current password *<input type="password" autoComplete="current-password" required
        value={password} onChange={e => setPassword(e.target.value)}/></label>
        <div className="patient-profile-actions">
          <Button disabled={busy || !preview.confirmation || !password}>{approvalId ? "Approve merge" : "Submit for approval"}</Button>
          <Button type="button" variant="secondary" disabled={busy} onClick={() => { setPreview(null); setPassword(""); setError(""); }}>Cancel</Button>
        </div>
      </form></Card>}
    {canHistory && history.length > 0 && <Card><h2>Merge history</h2>{history.map(h => <div key={h.id}>
      <p>{h.source} → <Link to={`/patients/${h.canonical_id}`}>{h.canonical}</Link></p>
      <p>{h.reason} · {h.requester} / {h.approver} · {patientDateTime(h.merged_at)}</p></div>)}</Card>}
  </div>;
}
