import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import { useSave } from "../ipd/hooks";
import { leaveTheatre, returnPatient, type Destination } from "./api";
import type { PanelProps } from "./OperationPage";
import { DESTINATIONS } from "./presentation";

/** Out of the theatre, then out of recovery. */
export default function ReturnPanel({ data, onChange, canRecord }: PanelProps & { canRecord: boolean }) {
  const [form, setForm] = useState({ destination: "" as Destination | "", condition: "", handed_to: "", at: "" });
  const [at, setAt] = useState("");
  const { busy, save, error } = useSave();
  const gone = data.return_record;
  if (gone) return <Card className="er-stack"><h2>Left the theatre department</h2><dl className="er-facts er-facts-row">
    {([["Went", DESTINATIONS[gone.destination]], ["At", formatHospitalDateTime(gone.at)], ["Received by", gone.handed_to || "Not recorded"], ["Recorded by", gone.recorded_by_name], ["Condition and handover", gone.condition]] as const)
      .map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl></Card>;
  if (data.status === "signed_out") return <Card className="er-stack"><h2>Move to recovery</h2>
    <p>The theatre becomes free, and the procedure and theatre time go to billing.</p>
    {canRecord ? <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); void save(async () => onChange(await leaveTheatre(data.id, { at: hospitalTimeToIso(at) }))); }}>
      <label>Time, if not now<TextInput type="datetime-local" value={at} onChange={(event) => setAt(event.target.value)} /></label><Button type="submit" disabled={busy}>Patient has left the theatre</Button></form>
      : <p className="field-help">Theatre staff record this.</p>}{error}</Card>;
  if (data.status !== "recovery") return <Card><p className="field-help">Recovery starts after the sign-out checklist.</p></Card>;
  if (!canRecord) return <Card><p className="field-help">The patient is in recovery.</p></Card>;
  const choices = (Object.keys(DESTINATIONS) as Destination[]).filter((key) => key === "died" || (data.bed ? key === "ward" || key === "icu" : key === "home" || key === "emergency"));
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(async () => onChange(await returnPatient(data.id, { ...form, at: hospitalTimeToIso(form.at) }))).then((done) => { if (done) toast.success("Recorded."); });
  }
  return <Card className="er-stack"><h2>Hand the patient over</h2>
    <form className="er-stack" onSubmit={submit}>
      <div className="form-grid">
        <label>Where does the patient go?<SelectInput required value={form.destination} onChange={(event) => setForm({ ...form, destination: event.target.value as Destination })}><option value="">Choose</option>
          {choices.map((key) => <option key={key} value={key}>{DESTINATIONS[key]}</option>)}</SelectInput></label>
        {form.destination !== "died" && <label>Received by<TextInput required maxLength={200} value={form.handed_to} onChange={(event) => setForm({ ...form, handed_to: event.target.value })} /></label>}
        <label>Time, if not now<TextInput type="datetime-local" value={form.at} onChange={(event) => setForm({ ...form, at: event.target.value })} /></label>
      </div>
      <label className="er-field">Condition, and what the next team must know<textarea className="text-input" required rows={3} maxLength={5000} value={form.condition} onChange={(event) => setForm({ ...form, condition: event.target.value })} /></label>
      {form.destination === "icu" && <p className="field-help">Also move the patient to the new bed under Inpatients.</p>}
      {form.destination === "died" && <p className="field-help">The treating doctor also records the death under Inpatients or Emergency.</p>}
      {error}
      <div><Button type="submit" disabled={busy}>Hand over</Button></div>
    </form></Card>;
}
