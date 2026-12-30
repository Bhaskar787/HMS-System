import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Badge, Button, SelectInput, TextInput } from "../../shared/components/ui";
import { hospitalTimeToIso } from "../emergency/presentation";
import { ROUTE_OPTIONS } from "../emr/api";
import { useSave } from "../ipd/hooks";
import { addOrder, searchDrugs, type DrugItem, type Schedule } from "./api";
import { parseTimes } from "./presentation";

const EMPTY = { drug: "", strength: "", dose: "", route: "", schedule: "" as Schedule | "", times: "", instructions: "", alert: false, controlled: false, starts: "", ends: "" };

/** An inpatient medicine order. Times and instructions are the doctor's own; none are suggested. */
export default function OrderForm({ admissionId, onClose, onSaved }: { admissionId: string; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState(EMPTY);
  const [item, setItem] = useState<DrugItem | null>(null);
  const [found, setFound] = useState<DrugItem[] | null>(null);
  const [timesProblem, setTimesProblem] = useState("");
  const { busy, save, error } = useSave();
  const set = (change: Partial<typeof EMPTY>) => setForm({ ...form, ...change });
  function submit(event: FormEvent) {
    event.preventDefault();
    const times = form.schedule === "times" ? parseTimes(form.times) : [];
    setTimesProblem(times ? "" : "Write the times as hours and minutes, for example 08:00, 20:00.");
    if (!times || !form.schedule) return;
    void save(() => addOrder(admissionId, {
      item_id: item?.id ?? null, drug_name: form.drug, strength: form.strength, dose: form.dose, route: form.route, schedule: form.schedule as Schedule, dose_times: times,
      instructions: form.instructions, is_high_alert: form.alert, is_controlled: form.controlled, starts_at: hospitalTimeToIso(form.starts), ends_at: hospitalTimeToIso(form.ends),
    })).then((done) => { if (done) { toast.success("Medicine ordered."); onSaved(); } });
  }
  return <form className="ipd-dose-form" onSubmit={submit}>
    <div className="er-inline-form">
      <label>Medicine<TextInput required maxLength={200} value={form.drug} onChange={(event) => { set({ drug: event.target.value }); setItem(null); setFound(null); }} /></label>
      <Button type="button" variant="secondary" disabled={busy || form.drug.trim().length < 2} onClick={() => void save(async () => setFound(await searchDrugs(form.drug.trim())))}>Find in the stock list</Button>
    </div>
    {item && <p className="field-help">Linked to the stock list. {item.is_high_alert && <Badge tone="warning">High alert</Badge>} {item.is_narcotic && <Badge tone="warning">Controlled</Badge>}</p>}
    {found && !item && (found.length === 0 ? <p className="field-help">Not on the stock list. You can still order it by name.</p>
      : <ul className="er-results">{found.map((row) => <li key={row.id}><span>{row.name} {row.generic_name && `(${row.generic_name})`}</span>
        <Button type="button" variant="quiet" className="button-sm" onClick={() => { setItem(row); set({ drug: row.name }); }}>Use</Button></li>)}</ul>)}
    <div className="er-inline-form">
      <label>Strength (optional)<TextInput maxLength={50} value={form.strength} onChange={(event) => set({ strength: event.target.value })} /></label>
      <label>Dose<TextInput required maxLength={50} placeholder="e.g. 1 tablet" value={form.dose} onChange={(event) => set({ dose: event.target.value })} /></label>
      <label>Route<SelectInput required value={form.route} onChange={(event) => set({ route: event.target.value })}><option value="">Choose</option>
        {ROUTE_OPTIONS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
      <label>When<SelectInput required value={form.schedule} onChange={(event) => set({ schedule: event.target.value as Schedule | "" })}><option value="">Choose</option>
        <option value="times">Every day at fixed times</option><option value="as_needed">As needed</option><option value="once">Once only</option></SelectInput></label>
      {form.schedule === "times" && <label>Times (24-hour)<TextInput required placeholder="08:00, 20:00" value={form.times} onChange={(event) => set({ times: event.target.value })} /></label>}
    </div>
    {timesProblem && <p className="error" role="alert">{timesProblem}</p>}
    <label className="er-field">{form.schedule === "as_needed" ? "When it may be given, and how often at most" : "Instructions (optional)"}
      <TextInput required={form.schedule === "as_needed"} maxLength={300} value={form.instructions} onChange={(event) => set({ instructions: event.target.value })} /></label>
    <div className="er-inline-form">
      <label>Start, if not now<TextInput type="datetime-local" value={form.starts} onChange={(event) => set({ starts: event.target.value })} /></label>
      <label>End (optional)<TextInput type="datetime-local" value={form.ends} onChange={(event) => set({ ends: event.target.value })} /></label>
    </div>
    <div><label className="check-option"><input type="checkbox" checked={form.alert} onChange={(event) => set({ alert: event.target.checked })} />High alert: a second nurse must verify each dose</label>
      <label className="check-option"><input type="checkbox" checked={form.controlled} onChange={(event) => set({ controlled: event.target.checked })} />Controlled medicine</label></div>
    {error}
    <div className="ipd-actions"><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Order"}</Button><Button type="button" variant="quiet" disabled={busy} onClick={onClose}>Close</Button></div>
  </form>;
}
