import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { patientDate } from "../patients/patientFormatting";
import { useSave } from "../ipd/hooks";
import { recordImplant, searchBatches, type Implant, type ImplantBatch } from "./api";
import type { PanelProps } from "./OperationPage";

const EMPTY = { name: "", manufacturer: "", batch_no: "", serial_no: "", expiry_date: "", body_site: "", quantity: "1", note: "" };

/** What stays in the patient, with the numbers a recall needs. */
export default function ImplantsPanel({ data, onChange, canRecord }: PanelProps & { canRecord: boolean }) {
  const [form, setForm] = useState(EMPTY);
  const [batch, setBatch] = useState<ImplantBatch | null>(null);
  const [correcting, setCorrecting] = useState<Implant | null>(null);
  const { busy, save, error } = useSave();
  const set = (change: Partial<typeof EMPTY>) => setForm({ ...form, ...change });
  const stop = () => { setForm(EMPTY); setBatch(null); setCorrecting(null); };
  function pick(row: ImplantBatch) { setBatch(row); set({ name: row.name, batch_no: row.batch_no, serial_no: row.serial_no, expiry_date: row.expiry_date ?? "" }); }
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(async () => onChange(await recordImplant(data.id, {
      ...form, quantity: Number(form.quantity), expiry_date: form.expiry_date || null, batch_id: batch?.id ?? null, ...(correcting ? { corrects_id: correcting.id } : {}),
    }))).then((done) => { if (done) { toast.success(correcting ? "Correction saved. The earlier record is kept and marked." : "Implant recorded."); stop(); } });
  }
  function correct(row: Implant) {
    setBatch(null); setCorrecting(row);
    setForm({ name: row.name, manufacturer: row.manufacturer, batch_no: row.batch_no, serial_no: row.serial_no, expiry_date: row.expiry_date ?? "", body_site: row.body_site, quantity: String(row.quantity), note: "" });
  }
  return <Card className="er-stack"><h2>Implants</h2>
    {canRecord && <>
      {correcting ? <p className="field-help">Correcting {correcting.name}. Set the number to 0 to withdraw the record.</p> : <BatchSearch chosen={batch} onPick={pick} onClear={() => { setBatch(null); setForm(EMPTY); }} />}
      <form className="er-stack" onSubmit={submit}>
        <div className="form-grid">
          <label>Implant<TextInput required maxLength={200} readOnly={Boolean(batch)} value={form.name} onChange={(event) => set({ name: event.target.value })} /></label>
          <label>Manufacturer (optional)<TextInput maxLength={200} value={form.manufacturer} onChange={(event) => set({ manufacturer: event.target.value })} /></label>
          <label>Batch number<TextInput required={!form.serial_no.trim()} maxLength={64} readOnly={Boolean(batch)} value={form.batch_no} onChange={(event) => set({ batch_no: event.target.value })} /></label>
          <label>Serial number<TextInput required={!form.batch_no.trim()} maxLength={80} readOnly={Boolean(batch?.serial_no)} value={form.serial_no} onChange={(event) => set({ serial_no: event.target.value })} /></label>
          <label>Expiry date, if printed<TextInput type="date" readOnly={Boolean(batch?.expiry_date)} value={form.expiry_date} onChange={(event) => set({ expiry_date: event.target.value })} /></label>
          <label>Where in the body<TextInput required maxLength={200} value={form.body_site} onChange={(event) => set({ body_site: event.target.value })} /></label>
          <label>How many<TextInput type="number" required min={correcting ? 0 : 1} max={100} value={form.quantity} onChange={(event) => set({ quantity: event.target.value })} /></label>
          <label>{correcting ? "What was wrong" : "Note (optional)"}<TextInput required={Boolean(correcting)} maxLength={300} value={form.note} onChange={(event) => set({ note: event.target.value })} /></label>
        </div>
        <p className="field-help">Enter the batch or the serial number, so that the implant can be found in a recall.</p>
        {error}
        <div className="ipd-actions"><Button type="submit" disabled={busy}>{correcting ? "Save correction" : "Record implant"}</Button>{correcting && <Button type="button" variant="quiet" onClick={stop}>Cancel</Button>}</div>
      </form></>}
    {data.implants.length === 0 ? <p className="field-help">No implants recorded.</p>
      : <ul className="er-history">{data.implants.map((row) => <li key={row.id} className={row.corrected ? "ipd-corrected" : ""}>
        <span>{row.quantity ? `${row.quantity} × ` : "Withdrawn: "}{row.name}{row.manufacturer && `, ${row.manufacturer}`}, {row.body_site}</span>
        <span>{[row.batch_no && `Batch ${row.batch_no}`, row.serial_no && `Serial ${row.serial_no}`, row.expiry_date && `Expires ${patientDate(row.expiry_date)}`].filter(Boolean).join(", ")}</span>
        {row.note && <span>{row.note}</span>}
        <span className="field-help">{row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}</span>
        <span className="ipd-actions">{row.from_stores && <Badge>From stores</Badge>}{row.corrected && <Badge tone="warning">Corrected</Badge>}{row.corrects_id && <Badge tone="info">Correction</Badge>}
          {canRecord && !row.corrected && row.quantity > 0 && <Button type="button" variant="quiet" className="button-sm" disabled={busy} onClick={() => correct(row)}>Correct</Button>}</span></li>)}</ul>}
  </Card>;
}

function BatchSearch({ chosen, onPick, onClear }: { chosen: ImplantBatch | null; onPick: (row: ImplantBatch) => void; onClear: () => void }) {
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<ImplantBatch[] | null>(null);
  const { busy, save, error } = useSave();
  if (chosen) return <div className="ipd-bar"><p>From stores: {chosen.name}, batch {chosen.batch_no}. No stock is taken out yet.</p><Button type="button" variant="quiet" onClick={onClear}>Type it instead</Button></div>;
  return <div className="er-stack"><form className="er-search" onSubmit={(event) => { event.preventDefault(); void save(async () => setRows(await searchBatches(query.trim()))); }}>
    <label>Find in stores (optional)<TextInput required minLength={2} maxLength={80} value={query} onChange={(event) => setQuery(event.target.value)} /></label><Button type="submit" variant="secondary" disabled={busy}>Search</Button></form>
    {error}
    {rows && (rows.length === 0 ? <p className="field-help">No implant batch matches. Type the details from the label.</p>
      : <ul className="er-results">{rows.map((row) => <li key={row.id}><span><strong>{row.name}</strong> Batch {row.batch_no}{row.serial_no && `, serial ${row.serial_no}`}{row.expiry_date && `, expires ${patientDate(row.expiry_date)}`}</span>
        <Button type="button" variant="secondary" className="button-sm" onClick={() => { onPick(row); setRows(null); }}>Choose</Button></li>)}</ul>)}</div>;
}
