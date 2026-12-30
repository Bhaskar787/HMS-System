import { useCallback, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { addFluid, fetchFluids, type Fluid, type FluidDirection } from "./api";
import { FLUID_KINDS, fluidLabel } from "./presentation";

const EMPTY = { direction: "in" as FluidDirection, kind: "oral", volume: "", at: "", note: "" };

/** Intake and output, in millilitres. A wrong entry is corrected or withdrawn, never edited. */
export default function FluidsPanel({ admissionId, canRecord, isOpen }: { admissionId: string; canRecord: boolean; isOpen: boolean }) {
  const fetcher = useCallback(() => fetchFluids(admissionId), [admissionId]);
  const { data, setData, problem, reload } = useLoad(fetcher, "Could not load intake and output.");
  const [form, setForm] = useState(EMPTY);
  const [correcting, setCorrecting] = useState<Fluid | null>(null);
  const { busy, save, error } = useSave();
  const stop = () => { setCorrecting(null); setForm(EMPTY); };
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(async () => setData(await addFluid(admissionId, {
      direction: form.direction, kind: form.kind, volume_ml: form.volume ? Number(form.volume) : null, at: hospitalTimeToIso(form.at) ?? correcting?.at ?? null,
      note: form.note, ...(correcting ? { corrects_id: correcting.id } : {}),
    }))).then((done) => { if (done) { toast.success(correcting ? "Correction saved." : "Entry saved."); stop(); } });
  }
  return <Card className="er-stack"><h2>Intake and output</h2>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading the chart…" />
    {data && <dl className="er-facts er-facts-row">{([["Last 24 hours", data.last_24_hours], ["Whole stay", data.whole_stay]] as const).map(([label, total]) => <div key={label}>
      <dt>{label}</dt><dd>In {total.intake} ml, out {total.output} ml, balance {total.balance > 0 && "+"}{total.balance} ml</dd></div>)}</dl>}
    {canRecord && (isOpen || correcting) && <form className="er-stack" onSubmit={submit}>
      {correcting && <p className="field-help">Correcting {fluidLabel(correcting.direction, correcting.kind).toLowerCase()} of {formatHospitalDateTime(correcting.at)}. Leave the amount empty to withdraw the entry.</p>}
      <div className="er-inline-form">
        <label>Direction<SelectInput value={form.direction} onChange={(event) => { const direction = event.target.value as FluidDirection; setForm({ ...form, direction, kind: FLUID_KINDS[direction][0][0] }); }}>
          <option value="in">Intake</option><option value="out">Output</option></SelectInput></label>
        <label>Kind<SelectInput value={form.kind} onChange={(event) => setForm({ ...form, kind: event.target.value })}>
          {FLUID_KINDS[form.direction].map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
        <label>Amount (ml)<TextInput type="number" inputMode="numeric" min={1} max={20000} required={!correcting} value={form.volume} onChange={(event) => setForm({ ...form, volume: event.target.value })} /></label>
        <label>Time, if not {correcting ? "the same" : "now"}<TextInput type="datetime-local" value={form.at} onChange={(event) => setForm({ ...form, at: event.target.value })} /></label>
        <label>{correcting ? "Reason" : "Note (optional)"}<TextInput maxLength={300} required={Boolean(correcting)} value={form.note} onChange={(event) => setForm({ ...form, note: event.target.value })} /></label>
        <Button type="submit" disabled={busy}>{correcting ? "Save correction" : "Add"}</Button>
        {correcting && <Button type="button" variant="quiet" onClick={stop}>Cancel</Button>}
      </div>{error}
    </form>}
    {data?.entries.length === 0 && <p className="field-help">Nothing recorded yet.</p>}
    {data && data.entries.length > 0 && <ul className="er-history">{data.entries.map((row) => <li key={row.id} className={row.corrected ? "ipd-corrected" : ""}>
      <span>{row.direction === "in" ? "In" : "Out"}: {fluidLabel(row.direction, row.kind)}, {row.volume_ml ? `${row.volume_ml} ml` : "withdrawn"}{row.note && ` (${row.note})`}</span>
      <span className="field-help">{row.recorded_by_name}, {formatHospitalDateTime(row.at)}</span>
      <span className="ipd-actions">{row.corrected && <Badge tone="warning">Corrected</Badge>}{row.corrects_id && <Badge tone="info">Correction</Badge>}
        {canRecord && !row.corrected && row.volume_ml !== null && <Button type="button" variant="quiet" className="button-sm" disabled={busy}
          onClick={() => { setCorrecting(row); setForm({ direction: row.direction, kind: row.kind, volume: String(row.volume_ml), at: "", note: "" }); }}>Correct</Button>}</span>
    </li>)}</ul>}
  </Card>;
}
