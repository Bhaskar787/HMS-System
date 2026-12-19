import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../../auth/AuthProvider";
import { createFacility, fetchFacilities, type FacilityRow } from "../api";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { Button, Card, PageHeader, TextInput } from "../../../shared/components/ui";

export default function FacilityManagementPage() {
  const { switchFacility, facility } = useAuth();
  const [rows, setRows] = useState<FacilityRow[]>([]);
  const [code, setCode] = useState(""); const [name, setName] = useState(""); const [groupCode, setGroupCode] = useState("");
  const [error, setError] = useState(""); const [notice, setNotice] = useState(""); const [busy, setBusy] = useState(false);
  async function load() { setRows(await fetchFacilities()); }
  useEffect(() => { void Promise.resolve().then(load).catch((reason: Error) => setError(reason.message)); }, []);
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try { const created = await createFacility({ code: code.trim().toUpperCase(), name: name.trim(), group_code: groupCode.trim().toUpperCase() }); setRows((current) => [...current, created]); setCode(""); setName(""); setGroupCode(""); setNotice(`${created.name} is ready. Select it to load its administration context.`); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Could not create facility"); }
    finally { setBusy(false); }
  }
  async function select(codeValue: string) { try { await switchFacility(codeValue); setNotice(`Facility context changed to ${codeValue}.`); } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not switch facility"); } }
  return <div className="page-stack"><PageHeader eyebrow="System administration" title="Hospital facilities" description="Create hospital branches and choose the facility context used by administration." />{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}{notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
    <Card><h2>Create facility</h2><form className="form-grid" onSubmit={(event) => void submit(event)}><label>Facility code<TextInput required maxLength={10} value={code} onChange={(event) => setCode(event.target.value.toUpperCase())} /></label><label>Facility name<TextInput required maxLength={200} value={name} onChange={(event) => setName(event.target.value)} /></label><label>UHID group code<TextInput required maxLength={10} pattern="[A-Z][0-9]{2}" placeholder="A01" value={groupCode} onChange={(event) => setGroupCode(event.target.value.toUpperCase())} /></label><div><Button disabled={busy}>{busy ? "Creating…" : "Create facility"}</Button></div></form><p className="hint">Use the same group code for branches that share a UHID sequence.</p></Card>
    <Card><h2>Available facilities</h2>{rows.length ? <div className="table-wrap"><table className="data-table"><thead><tr><th>Facility</th><th>UHID group</th><th>Context</th><th /></tr></thead><tbody>{rows.map((row) => <tr key={row.code}><td><strong>{row.name}</strong><small>{row.code}</small></td><td>{row.group_code}</td><td>{facility === row.code ? "Selected" : "Available"}</td><td><Button type="button" variant="secondary" disabled={facility === row.code} onClick={() => void select(row.code)}>Use facility</Button></td></tr>)}</tbody></table></div> : <p>No active facilities are configured.</p>}</Card>
  </div>;
}
