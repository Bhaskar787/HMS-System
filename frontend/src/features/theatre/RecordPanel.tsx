import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import { useSave } from "../ipd/hooks";
import { addEntry, type Entry, type EntryKind, type Reading } from "./api";
import type { PanelProps } from "./OperationPage";
import { ENTRY_KINDS, entryText, READINGS } from "./presentation";

const EMPTY = { text: "", dose: "", at: "", readings: {} as Partial<Record<Reading, string>> };

/** Timed lines of the anaesthesia or recovery record. A line is never edited, only corrected by a new one. */
export default function RecordPanel({ data, onChange, record, title, kinds, canAdd, isOpen }: PanelProps & {
  record: Entry["record"]; title: string; kinds: EntryKind[]; canAdd: boolean; isOpen: boolean;
}) {
  const [picked, setPicked] = useState<EntryKind>(kinds[0]);
  const [form, setForm] = useState(EMPTY);
  const [correcting, setCorrecting] = useState<Entry | null>(null);
  const { busy, save, error } = useSave();
  const choices: EntryKind[] = correcting ? (correcting.kind === "assessment" ? ["assessment"] : ["readings", "drug", "fluid", "event"]) : kinds;
  const kind = choices.includes(picked) ? picked : choices[0];
  const rows = data.entries.filter((row) => row.record === record);
  const stop = () => { setForm(EMPTY); setCorrecting(null); };
  const dosed = kind === "drug" || kind === "fluid";
  function submit(event: FormEvent) {
    event.preventDefault();
    const readings = kind === "readings" ? Object.fromEntries(Object.entries(form.readings).filter(([, value]) => value).map(([key, value]) => [key, Number(value)])) : {};
    void save(async () => onChange(await addEntry(data.id, record, {
      kind, at: hospitalTimeToIso(form.at), text: form.text, dose: dosed ? form.dose : "", ...readings, ...(correcting ? { corrects_id: correcting.id } : {}),
    }))).then((done) => { if (done) { toast.success(correcting ? "Correction saved. The earlier line is kept and marked." : "Saved."); stop(); } });
  }
  function correct(row: Entry) {
    setCorrecting(row); setPicked(row.kind);
    setForm({ text: row.kind === "readings" ? "" : row.text, dose: row.dose, at: "", readings: Object.fromEntries(READINGS.filter(({ key }) => row[key] !== null).map(({ key }) => [key, String(row[key])])) });
  }
  return <Card className="er-stack"><h2>{title}</h2>
    {canAdd && (isOpen || correcting) && <form className="er-stack" onSubmit={submit}>
      {correcting && <p className="field-help">Correcting the line of {formatHospitalDateTime(correcting.at)}. To withdraw it, choose "Event or note" and write why.</p>}
      <div className="er-inline-form">
        {choices.length > 1 && <label>What<SelectInput value={kind} onChange={(event) => setPicked(event.target.value as EntryKind)}>{choices.map((key) => <option key={key} value={key}>{ENTRY_KINDS[key]}</option>)}</SelectInput></label>}
        <label>Time, if not {correcting ? "the same" : "now"}<TextInput type="datetime-local" value={form.at} onChange={(event) => setForm({ ...form, at: event.target.value })} /></label>
      </div>
      {kind === "readings" && <div className="ot-readings">{READINGS.map(({ key, label, unit }) => <label key={key}>{label} ({unit})
        <TextInput type="number" inputMode="numeric" value={form.readings[key] ?? ""} onChange={(event) => setForm({ ...form, readings: { ...form.readings, [key]: event.target.value } })} /></label>)}</div>}
      <div className="er-inline-form">
        <label>{kind === "readings" ? (correcting ? "What was wrong" : "Note (optional)") : kind === "drug" ? "Medicine" : kind === "fluid" ? "Fluid or blood product" : ENTRY_KINDS[kind]}
          {kind === "assessment" || kind === "event" ? <textarea className="text-input" required rows={3} maxLength={1000} value={form.text} onChange={(event) => setForm({ ...form, text: event.target.value })} />
            : <TextInput required={kind !== "readings" || Boolean(correcting)} maxLength={1000} value={form.text} onChange={(event) => setForm({ ...form, text: event.target.value })} />}</label>
        {dosed && <label>{kind === "drug" ? "Dose and route" : "Volume"}<TextInput required maxLength={60} value={form.dose} onChange={(event) => setForm({ ...form, dose: event.target.value })} /></label>}
      </div>
      {error}
      <div className="ipd-actions"><Button type="submit" disabled={busy}>{busy ? "Saving…" : correcting ? "Save correction" : "Add"}</Button>
        {correcting && <Button type="button" variant="quiet" onClick={stop}>Cancel</Button>}</div>
    </form>}
    {rows.length === 0 ? <p className="field-help">Nothing recorded yet.</p>
      : <ul className="er-history">{rows.map((row) => <li key={row.id} className={row.corrected ? "ipd-corrected" : ""}>
        <span>{ENTRY_KINDS[row.kind]}: {entryText(row)}</span>
        <span className="field-help">{formatHospitalDateTime(row.at)}, {row.recorded_by_name}</span>
        <span className="ipd-actions">{row.corrected && <Badge tone="warning">Corrected</Badge>}{row.corrects_id && <Badge tone="info">Correction</Badge>}
          {canAdd && !row.corrected && <Button type="button" variant="quiet" className="button-sm" disabled={busy} onClick={() => correct(row)}>Correct</Button>}</span></li>)}</ul>}
  </Card>;
}
