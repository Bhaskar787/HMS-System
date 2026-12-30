import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, ConfirmDialog, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { errorText } from "../emr/api";
import { addCaseAddendum, fetchCase, lockCase, saveCase, type CaseFields, type MedicoLegalCase } from "./api";
import { hospitalTimeToIso, INCIDENT_TYPES, isoToHospitalTime } from "./presentation";

const EMPTY: CaseFields = {
  incident_type: "", incident_at: "", incident_place: "", description: "", injuries: "", brought_by: "",
  police_informed_at: "", police_station: "", police_officer: "", police_reference: "",
};

/** Restricted record. It loads only when someone asks for it, because every view is audited. */
export default function MedicoLegalPanel({ visitId, canWrite }: { visitId: string; canWrite: boolean }) {
  const [opened, setOpened] = useState(false);
  const [record, setRecord] = useState<MedicoLegalCase | null>(null);
  const [form, setForm] = useState<CaseFields>(EMPTY);
  const [editing, setEditing] = useState(false);
  const [locking, setLocking] = useState(false);
  const [addendum, setAddendum] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const set = (change: Partial<CaseFields>) => setForm({ ...form, ...change });

  function show(data: MedicoLegalCase | null) {
    setRecord(data); setOpened(true); setEditing(false); setProblem("");
    const current = data?.versions[0];
    setForm(current ? { ...current, incident_at: isoToHospitalTime(current.incident_at), police_informed_at: isoToHospitalTime(current.police_informed_at) } : EMPTY);
  }

  async function run(task: () => Promise<{ case: MedicoLegalCase | null }>, message = "") {
    setBusy(true);
    try { show((await task()).case); if (message) toast.success(message); return true; }
    catch (reason) { setProblem(errorText(reason, "Could not complete this.")); return false; }
    finally { setBusy(false); }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const fields = Object.fromEntries((Object.keys(EMPTY) as (keyof CaseFields)[]).map((key) => [key, form[key]])) as CaseFields;
    void run(() => saveCase(visitId, record?.version ?? 0, {
      ...fields, incident_at: hospitalTimeToIso(form.incident_at ?? ""), police_informed_at: hospitalTimeToIso(form.police_informed_at ?? ""),
    }), "Medico-legal record saved.");
  }

  const current = record?.versions[0];
  const text = (key: keyof CaseFields, label: string, maxLength: number) =>
    <label>{label}<TextInput maxLength={maxLength} value={form[key] ?? ""} onChange={(event) => set({ [key]: event.target.value })} /></label>;

  return <section className="card er-stack er-mlc" aria-labelledby="mlc-heading">
    <div className="er-heading"><h2 id="mlc-heading">Medico-legal record</h2><Badge tone="warning">Restricted</Badge></div>
    {problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage>}
    {!opened && <><p className="field-help">Opening this record is logged with your name.</p>
      <div><Button type="button" variant="secondary" disabled={busy} onClick={() => void run(() => fetchCase(visitId))}>Open restricted record</Button></div></>}

    {opened && !record && !editing && <><p className="field-help">No medico-legal case is recorded for this visit.</p>
      {canWrite && <div><Button type="button" variant="secondary" onClick={() => setEditing(true)}>Start a medico-legal case</Button></div>}</>}

    {opened && record && current && !editing && <>
      <p><strong>{record.number}</strong> · version {record.version}, {current.recorded_by_name}, {formatHospitalDateTime(current.created_at)}{" "}
        {record.locked_at && <Badge tone="info">Locked by {record.locked_by_name}, {formatHospitalDateTime(record.locked_at)}</Badge>}</p>
      <CaseFacts fields={current} />
      {record.versions.length > 1 && <details><summary>Earlier versions ({record.versions.length - 1})</summary>
        {record.versions.slice(1).map((row) => <div key={row.version} className="er-version"><p>Version {row.version}, {row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}</p><CaseFacts fields={row} /></div>)}</details>}
      {record.addenda.length > 0 && <div><h3>Addenda</h3><ul className="er-history">{record.addenda.map((row) => <li key={row.id}>{row.text}<span className="field-help">{row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}</span></li>)}</ul></div>}
      {canWrite && !record.locked_at && <div className="er-choices">
        <Button type="button" variant="secondary" onClick={() => setEditing(true)}>Edit</Button>
        <Button type="button" onClick={() => setLocking(true)}>Lock record</Button></div>}
      {canWrite && record.locked_at && <form className="er-stack" onSubmit={(event) => { event.preventDefault(); void run(() => addCaseAddendum(visitId, addendum), "Addendum added.").then((saved) => { if (saved) setAddendum(""); }); }}>
        <label className="er-field">Add an addendum<textarea className="text-input" required rows={2} maxLength={5000} value={addendum} onChange={(event) => setAddendum(event.target.value)} /></label>
        <div><Button type="submit" variant="secondary" disabled={busy}>Add addendum</Button></div></form>}
    </>}

    {opened && editing && <form className="er-stack" onSubmit={submit}>
      <div className="form-grid">
        <label>Type of incident<SelectInput required value={form.incident_type} onChange={(event) => set({ incident_type: event.target.value })}>
          <option value="">Choose</option>{Object.entries(INCIDENT_TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
        <label>When it happened<TextInput type="datetime-local" value={form.incident_at ?? ""} onChange={(event) => set({ incident_at: event.target.value })} /></label>
        {text("incident_place", "Where it happened", 300)}
        {text("brought_by", "Brought by", 200)}
        <label>Police informed at<TextInput type="datetime-local" value={form.police_informed_at ?? ""} onChange={(event) => set({ police_informed_at: event.target.value })} /></label>
        <label>Police station<TextInput maxLength={200} required={Boolean(form.police_informed_at)} value={form.police_station} onChange={(event) => set({ police_station: event.target.value })} /></label>
        {text("police_officer", "Police officer", 200)}
        {text("police_reference", "Police reference number", 100)}
      </div>
      <label className="er-field">What happened, and who said so<textarea className="text-input" required rows={4} value={form.description} onChange={(event) => set({ description: event.target.value })} /></label>
      <label className="er-field">Injuries seen<textarea className="text-input" rows={3} value={form.injuries} onChange={(event) => set({ injuries: event.target.value })} /></label>
      <div className="er-choices"><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save record"}</Button>
        <Button type="button" variant="secondary" onClick={() => show(record)}>Cancel</Button></div>
    </form>}

    <ConfirmDialog open={locking} title="Lock this medico-legal record?" description="It can never be edited again. Later information is added as addenda."
      confirmLabel="Lock record" confirmDisabled={busy} onCancel={() => setLocking(false)}
      onConfirm={() => { setLocking(false); if (record) void run(() => lockCase(visitId, record.version), "Record locked."); }} />
  </section>;
}

function CaseFacts({ fields }: { fields: CaseFields }) {
  const facts: [string, string][] = [
    ["Type of incident", INCIDENT_TYPES[fields.incident_type as keyof typeof INCIDENT_TYPES] ?? fields.incident_type],
    ["When it happened", fields.incident_at ? formatHospitalDateTime(fields.incident_at) : ""], ["Where", fields.incident_place],
    ["What happened", fields.description], ["Injuries seen", fields.injuries], ["Brought by", fields.brought_by],
    ["Police informed", fields.police_informed_at ? formatHospitalDateTime(fields.police_informed_at) : "Not recorded"],
    ["Police station", fields.police_station], ["Police officer", fields.police_officer], ["Police reference", fields.police_reference],
  ];
  return <dl className="er-facts">{facts.filter(([, value]) => value).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}
