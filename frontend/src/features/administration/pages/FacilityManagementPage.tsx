import { matchesLifecycleFilter } from "../../../shared/components/lifecyclePresentation";
import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../../auth/AuthProvider";
import { toast } from "sonner";
import { createFacility, fetchFacilities, type FacilityRow, type LifecycleTarget } from "../api";
import { LifecycleActionDialog } from "../components/LifecycleActionDialog";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { Button, Card, PageHeader, TextInput } from "../../../shared/components/ui";

export default function FacilityManagementPage() {
  const { switchFacility, facility } = useAuth();
  const [target, setTarget] = useState<LifecycleTarget | null>(null);
  const [filter, setFilter] = useState("all");
  const [rows, setRows] = useState<FacilityRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [code, setCode] = useState(""); const [name, setName] = useState(""); const [groupCode, setGroupCode] = useState("");
  const [error, setError] = useState(""); const [notice, setNotice] = useState(""); const [busy, setBusy] = useState(false);
  async function load() {
    setLoading(true);
    try { setRows(await fetchFacilities()); }
    finally { setLoading(false); }
  }
  useEffect(() => { void Promise.resolve().then(load).catch((reason: Error) => setError(reason.message)); }, []);
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try { const created = await createFacility({ code: code.trim().toUpperCase(), name: name.trim(), group_code: groupCode.trim().toUpperCase() }); setRows((current) => [...current, created]); setCode(""); setName(""); setGroupCode(""); setNotice(`${created.name} is ready. Select it to load its administration context.`); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Could not create facility"); }
    finally { setBusy(false); }
  }
  async function select(codeValue: string) {
    try { await switchFacility(codeValue); toast.success(`Facility context changed to ${codeValue}.`); }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not switch facility"); }
  }
  const visibleRows = rows.filter(row => matchesLifecycleFilter(row.is_active, filter));
  return <div className="page-stack"><PageHeader eyebrow="System administration" title="Hospital facilities" description="Create hospital branches and choose the facility context used by administration." />{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}{notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
    <Card><h2>Create facility</h2><form className="form-grid" onSubmit={(event) => void submit(event)}><label>Facility code *<TextInput required maxLength={10} value={code} onChange={(event) => setCode(event.target.value.toUpperCase())} /></label><label>Facility name *<TextInput required maxLength={200} value={name} onChange={(event) => setName(event.target.value)} /></label><label>UHID group code *<TextInput required maxLength={10} pattern="[A-Z][0-9]{2}" placeholder="A01" value={groupCode} onChange={(event) => setGroupCode(event.target.value.toUpperCase())} /></label><div><Button disabled={busy}>{busy ? "Creating…" : "Create facility"}</Button></div></form><p className="hint">Use the same group code for branches that share a UHID sequence.</p></Card>
    <Card><h2>Facilities</h2><label>Show facilities <select value={filter} onChange={event => setFilter(event.target.value)}><option value="all">All</option><option value="active">Active</option><option value="inactive">Inactive</option></select></label>{loading ? <p role="status">Loading facilities…</p> : visibleRows.length ? <div className="table-wrap"><table className="data-table"><thead><tr><th scope="col">Facility</th><th scope="col">UHID group</th><th scope="col">Status</th><th scope="col">Context</th><th scope="col">Actions</th></tr></thead><tbody>{visibleRows.map((row) => <tr key={row.code}><td><strong>{row.name}</strong><small>{row.code}</small></td><td>{row.group_code}</td><td>{row.is_active ? "Active" : "Inactive"}</td><td>{facility === row.code ? "Selected" : "Available"}</td><td><div className="dialog-actions">{row.is_active && <Button type="button" variant="secondary" disabled={facility === row.code} onClick={() => void select(row.code)}>Use facility</Button>}
      <Button type="button" variant="secondary" onClick={() => setTarget({kind: "facility", id: row.id, action: row.is_active ? "deactivate" : "restore", label: row.name})}>{row.is_active ? "Deactivate…" : "Restore…"}</Button></div></td></tr>)}</tbody></table></div> : <p>{rows.length ? "No facilities match this filter." : "No facilities are configured."}</p>}</Card>
    {target && <LifecycleActionDialog target={target} onClose={() => setTarget(null)} onComplete={async () => { await load(); setNotice("Facility lifecycle updated."); }} />}
  </div>;
}
