import { useState, type FormEvent } from "react";
import { Button, Card } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { fetchAllergies, recordAllergy, retireAllergy, type PatientAllergies } from "./api";
import { errorText } from "./helpers";
import RetireButton from "./RetireButton";
import { CheckLine, Messages, PatientLine } from "./shared";

const EMPTY = { substance: "", reaction: "", severity: "unknown" };

export default function AllergiesTab() {
  const [uhid, setUhid] = useState("");
  const [data, setData] = useState<PatientAllergies | null>(null);
  const [form, setForm] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(task: () => Promise<PatientAllergies>, clear = false) {
    setBusy(true); setError(null);
    try { setData(await task()); setForm(EMPTY); }
    catch (reason) { setError(errorText(reason)); if (clear) setData(null); }
    finally { setBusy(false); }
  }
  const known = data?.allergies.filter((row) => !row.none_known) ?? [];
  return <>
    <Card>
      <h2>Patient allergies</h2>
      <form className="form-grid" onSubmit={(event: FormEvent) => { event.preventDefault(); void run(() => fetchAllergies(uhid.trim()), true); }}>
        <label>Scan the patient's QR code or type the UHID<input required value={uhid} placeholder="A01-0000012-3" onChange={(event) => setUhid(event.target.value)} /></label>
        <div className="rx-actions"><Button type="submit" disabled={busy}>Find patient</Button></div>
      </form>
    </Card>
    <Messages error={error} />
    {data && <Card>
      <div className="rx-patient"><PatientLine patient={data.patient} /></div>
      <ul className="rx-checks"><CheckLine label="Allergies" check={data.check} /></ul>
      <ul className="rx-list">{data.allergies.map((row) => <li key={row.id}>
        <strong>{row.none_known ? "No known allergies" : row.substance}</strong>
        <small>{!row.none_known && `${row.severity === "unknown" ? "Severity not known" : row.severity}${row.reaction ? `, ${row.reaction}` : ""} · `}{row.created_by ?? "system"}, {formatHospitalDateTime(row.created_at)}</small>
        <RetireButton label="Remove" onRetire={(reason) => run(() => retireAllergy(row.id, reason))} />
      </li>)}</ul>
      <form className="rx-form" onSubmit={(event: FormEvent) => { event.preventDefault(); void run(() => recordAllergy({ uhid: data.patient.uhid, none_known: false, ...form })); }}>
        <h3>Add an allergy</h3>
        <div className="form-grid">
          <label>Medicine or substance<input required maxLength={120} value={form.substance} onChange={(event) => setForm({ ...form, substance: event.target.value })} /></label>
          <label>Reaction<input maxLength={250} value={form.reaction} onChange={(event) => setForm({ ...form, reaction: event.target.value })} /></label>
          <label>Severity<select value={form.severity} onChange={(event) => setForm({ ...form, severity: event.target.value })}><option value="unknown">Not known</option><option value="mild">Mild</option><option value="moderate">Moderate</option><option value="severe">Severe</option></select></label>
        </div>
        <div className="rx-actions"><Button type="submit" disabled={busy}>Add allergy</Button>
          {data.check.status === "not_recorded" && !known.length && <Button type="button" variant="secondary" disabled={busy} onClick={() => void run(() => recordAllergy({ uhid: data.patient.uhid, none_known: true }))}>Asked: no known allergies</Button>}</div>
      </form>
    </Card>}
  </>;
}
