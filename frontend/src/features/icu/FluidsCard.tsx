import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import { useSave } from "../ipd/hooks";
import type { Fluid, FluidDirection } from "../nursing/api";
import { FLUID_KINDS, fluidLabel } from "../nursing/presentation";
import { addFluid, type Flowsheet } from "./api";
import { signed } from "./presentation";

const EMPTY = { direction: "in" as FluidDirection, kind: "iv", volume: "", at: "", note: "" };

/** The ward's own intake and output, for the day on the chart. */
export default function FluidsCard({ id, sheet, canWrite, isOpen, onSaved }: { id: string; sheet: Flowsheet; canWrite: boolean; isOpen: boolean; onSaved: () => void }) {
  const [form, setForm] = useState(EMPTY);
  const [correcting, setCorrecting] = useState<Fluid | null>(null);
  const { busy, save, error } = useSave();
  const stop = () => { setForm(EMPTY); setCorrecting(null); };
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(() => addFluid(id, {
      direction: form.direction, kind: form.kind, volume_ml: form.volume ? Number(form.volume) : null, at: hospitalTimeToIso(form.at) ?? correcting?.at ?? null, note: form.note,
      ...(correcting ? { corrects_id: correcting.id } : {}),
    })).then((done) => { if (done) { toast.success(correcting ? "Correction saved." : "Entry saved."); stop(); onSaved(); } });
  }
  return <Card className="er-stack"><h2>Fluid balance</h2>
    <p>In {sheet.day_total.intake} ml, out {sheet.day_total.output} ml, balance {signed(sheet.day_total.balance)} ml on this day.</p>
    {canWrite && (isOpen || correcting) && <form className="er-stack" onSubmit={submit}>
      {correcting && <p className="field-help">Correcting {fluidLabel(correcting.direction, correcting.kind).toLowerCase()} of {formatHospitalDateTime(correcting.at)}. Leave the amount empty to withdraw the entry.</p>}
      <div className="er-inline-form">
        <label>Direction<SelectInput value={form.direction} onChange={(event) => { const direction = event.target.value as FluidDirection; setForm({ ...form, direction, kind: FLUID_KINDS[direction][0][0] }); }}><option value="in">Intake</option><option value="out">Output</option></SelectInput></label>
        <label>Kind<SelectInput value={form.kind} onChange={(event) => setForm({ ...form, kind: event.target.value })}>{FLUID_KINDS[form.direction].map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
        <label>Amount (ml)<TextInput type="number" inputMode="numeric" min={1} max={20000} required={!correcting} value={form.volume} onChange={(event) => setForm({ ...form, volume: event.target.value })} /></label>
        <label>Time, if not {correcting ? "the same" : "now"}<TextInput type="datetime-local" value={form.at} onChange={(event) => setForm({ ...form, at: event.target.value })} /></label>
        <label>{correcting ? "Reason" : "Note (optional)"}<TextInput maxLength={300} required={Boolean(correcting)} value={form.note} onChange={(event) => setForm({ ...form, note: event.target.value })} /></label>
        <Button type="submit" disabled={busy}>{correcting ? "Save correction" : "Add"}</Button>{correcting && <Button type="button" variant="quiet" onClick={stop}>Cancel</Button>}
      </div>{error}</form>}
    {sheet.fluids.length === 0 ? <p className="field-help">Nothing recorded on this day.</p> : <ul className="er-history">{sheet.fluids.map((row) => <li key={row.id} className={row.corrected ? "ipd-corrected" : ""}>
      <span>{row.direction === "in" ? "In" : "Out"}: {fluidLabel(row.direction, row.kind)}, {row.volume_ml ? `${row.volume_ml} ml` : "withdrawn"}{row.note && ` (${row.note})`}</span>
      <span className="field-help">{formatHospitalDateTime(row.at)}, {row.recorded_by_name}</span>
      <span className="ipd-actions">{row.corrected && <Badge tone="warning">Corrected</Badge>}{row.corrects_id && <Badge tone="info">Correction</Badge>}
        {canWrite && !row.corrected && row.volume_ml !== null && <Button type="button" variant="quiet" className="button-sm" disabled={busy}
          onClick={() => { setCorrecting(row); setForm({ direction: row.direction, kind: row.kind, volume: String(row.volume_ml), at: "", note: "" }); }}>Correct</Button>}</span></li>)}</ul>}
  </Card>;
}
