import { useCallback, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Badge, Button, Card, EmptyState, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { acknowledgeHandover, fetchHandovers, writeHandover, type Handover, type WardOption, type WorklistRow } from "./api";

/** The outgoing nurse writes; an incoming nurse acknowledges under their own sign-in. */
export default function HandoversPanel({ ward, wards, patients }: { ward: string; wards: WardOption[]; patients: WorklistRow[] }) {
  const { user } = useAuth();
  const fetcher = useCallback(() => fetchHandovers(ward), [ward]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load handovers.", true);
  const canWrite = hasPermission(user, "nursing.write");
  return <div className="er-stack">
    {canWrite && <WriteForm key={ward} ward={ward} wards={wards} patients={patients} onSaved={reload} />}
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading handovers…" />
    {data?.length === 0 && <EmptyState title="No handovers yet" description="The outgoing nurse writes the first one." />}
    {data?.map((row) => <HandoverCard key={row.id} row={row} canAcknowledge={canWrite && !row.is_mine && !row.acknowledgement} onChanged={reload} />)}
  </div>;
}

function WriteForm({ ward, wards, patients, onSaved }: { ward: string; wards: WardOption[]; patients: WorklistRow[]; onSaved: () => void }) {
  const [form, setForm] = useState({ ward, shift: "", summary: "" });
  const [notes, setNotes] = useState<Record<string, string>>({});
  const { busy, save, error } = useSave();
  const here = patients.filter((row) => row.bed.ward_id === form.ward);
  function submit(event: FormEvent) {
    event.preventDefault();
    const items = here.filter((row) => notes[row.id]?.trim()).map((row) => ({ admission_id: row.id, note: notes[row.id] }));
    void save(() => writeHandover({ ward_id: form.ward, shift: form.shift, summary: form.summary, items }))
      .then((done) => { if (done) { toast.success("Handover saved."); setForm({ ward, shift: "", summary: "" }); setNotes({}); onSaved(); } });
  }
  return <Card className="er-stack"><h2>Write a handover</h2><form className="er-stack" onSubmit={submit}>
    <div className="er-inline-form"><label>Ward<SelectInput required value={form.ward} onChange={(event) => setForm({ ...form, ward: event.target.value })}><option value="">Choose</option>
      {wards.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>
    <label>Shift<TextInput required maxLength={60} placeholder="e.g. morning to evening" value={form.shift} onChange={(event) => setForm({ ...form, shift: event.target.value })} /></label></div>
    <label className="er-field">The ward in general<textarea className="text-input" required rows={3} maxLength={5000} value={form.summary} onChange={(event) => setForm({ ...form, summary: event.target.value })} /></label>
    {here.map((row) => <label key={row.id} className="er-field">Bed {row.bed.room}/{row.bed.code}, {row.patient.name} (optional)<TextInput maxLength={2000} value={notes[row.id] ?? ""} onChange={(event) => setNotes({ ...notes, [row.id]: event.target.value })} /></label>)}
    {error}
    <div><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save handover"}</Button></div>
  </form></Card>;
}

function HandoverCard({ row, canAcknowledge, onChanged }: { row: Handover; canAcknowledge: boolean; onChanged: () => void }) {
  const [note, setNote] = useState("");
  const { busy, save, error } = useSave();
  return <Card className="er-stack">
    <div className="ipd-bar"><div className="er-who"><strong>{row.ward_name}, {row.shift}</strong><span>{row.written_by_name}, {formatHospitalDateTime(row.created_at)}</span></div>
      <Badge tone={row.acknowledgement ? "success" : "warning"}>{row.acknowledgement ? "Acknowledged" : "Not acknowledged"}</Badge></div>
    <p className="er-who">{row.summary}</p>
    {row.items.length > 0 && <dl className="er-facts">{row.items.map((item) => <div key={item.admission_id}><dt>{item.patient_name}</dt><dd>{item.note}</dd></div>)}</dl>}
    {row.hidden_count > 0 && <p className="field-help">{row.hidden_count} patient note{row.hidden_count === 1 ? " is" : "s are"} not shown: your access does not include the record.</p>}
    {row.acknowledgement && <p className="field-help">{row.acknowledgement.recorded_by_name}, {formatHospitalDateTime(row.acknowledgement.created_at)}{row.acknowledgement.note && `: ${row.acknowledgement.note}`}</p>}
    {error}
    {canAcknowledge && <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); void save(() => acknowledgeHandover(row.id, note)).then((done) => { if (done) { toast.success("Handover acknowledged."); onChanged(); } }); }}>
      <label>Note (optional)<TextInput maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} /></label>
      <Button type="submit" disabled={busy}>I have taken over</Button></form>}
  </Card>;
}
