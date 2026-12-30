import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import { useSave } from "../ipd/hooks";
import { addEntry, type Entry, type Flowsheet, type GcsField, type VentilatorField } from "./api";
import { currentVitals, GCS, VENTILATOR, VITALS, type VitalField } from "./presentation";

type Text<K extends string> = Partial<Record<K, string>>;
const filled = (values: Text<string>) => Object.fromEntries(Object.entries(values).filter(([, value]) => value !== "" && value !== undefined));
const numbers = (values: Text<string>) => Object.fromEntries(Object.entries(filled(values)).map(([key, value]) => [key, Number(value)]));
const given = <K extends string>(keys: { key: K }[], row: Partial<Record<K, unknown>> | null) =>
  Object.fromEntries(keys.flatMap(({ key }) => row && row[key] !== null && row[key] !== undefined ? [[key, String(row[key])]] : [])) as Text<K>;

/** One set of observations. Every part is optional; what is left empty is not recorded. */
export default function EntryForm({ id, sheet, correcting, onStop, onSaved }: { id: string; sheet: Flowsheet; correcting: Entry | null; onStop: () => void; onSaved: () => void }) {
  const [before] = useState(() => given<VitalField>(VITALS, correcting ? currentVitals(sheet, correcting.vitals_id) as Record<VitalField, unknown> | null : null));
  const [vitals, setVitals] = useState<Text<VitalField>>(before);
  const [settings, setSettings] = useState(() => given<VentilatorField>(VENTILATOR, correcting));
  const [mode, setMode] = useState(correcting?.ventilator_mode ?? "");
  const [gcs, setGcs] = useState(() => given<GcsField>(GCS, correcting));
  const [untestable, setUntestable] = useState(correcting?.verbal_not_testable ?? false);
  const [at, setAt] = useState("");
  const [note, setNote] = useState("");
  const { busy, save, error } = useSave();
  function submit(event: FormEvent) {
    event.preventDefault();
    const changed = JSON.stringify(filled(vitals)) !== JSON.stringify(before);
    void save(() => addEntry(id, {
      at: hospitalTimeToIso(at), vitals: changed ? filled(vitals) : null, ventilator_mode: mode, ...(mode.trim() ? numbers(settings) : {}), ...numbers(gcs), verbal_not_testable: untestable, note,
      ...(correcting ? { corrects_id: correcting.id } : {}),
    })).then((done) => {
      if (!done) return;
      toast.success(correcting ? "Correction saved. The earlier entry is kept and marked." : "Entry saved.");
      if (!correcting) { setVitals({}); setSettings({}); setMode(""); setGcs({}); setUntestable(false); setAt(""); setNote(""); }
      onSaved();
    });
  }
  return <Card className="er-stack"><h2>{correcting ? `Correct the entry of ${formatHospitalDateTime(correcting.at)}` : "New entry"}</h2>
    {correcting && <p className="field-help">Vitals you do not change stay as they are, at their time.</p>}
    <form className="er-stack" onSubmit={submit}>
      <fieldset className="icu-form"><legend>Vitals</legend><div className="ot-readings">{VITALS.map(({ key, label, unit, step }) => <label key={key}>{label} ({unit})
        <TextInput type="number" inputMode="decimal" step={step} value={vitals[key] ?? ""} onChange={(event) => setVitals({ ...vitals, [key]: event.target.value })} /></label>)}</div></fieldset>
      <fieldset className="icu-form"><legend>GCS</legend><div className="ot-readings">{GCS.map(({ key, label, max }) => <label key={key}>{label} (1 to {max})
        <SelectInput value={gcs[key] ?? ""} disabled={key === "gcs_verbal" && untestable} onChange={(event) => setGcs({ ...gcs, [key]: event.target.value })}><option value="">Not done</option>
          {Array.from({ length: max }, (_, index) => <option key={index} value={index + 1}>{index + 1}</option>)}</SelectInput></label>)}</div>
        <label className="check-option"><input type="checkbox" checked={untestable} onChange={(event) => { setUntestable(event.target.checked); setGcs({ ...gcs, gcs_verbal: "" }); }} /> Speech cannot be tested, for example with a breathing tube</label></fieldset>
      <fieldset className="icu-form"><legend>Ventilator</legend><div className="ot-readings"><label>Mode<TextInput maxLength={60} value={mode} onChange={(event) => setMode(event.target.value)} /></label>
        {VENTILATOR.map(({ key, label, unit }) => <label key={key}>{label} ({unit})<TextInput type="number" inputMode="numeric" disabled={!mode.trim()} value={settings[key] ?? ""} onChange={(event) => setSettings({ ...settings, [key]: event.target.value })} /></label>)}</div></fieldset>
      <div className="er-inline-form"><label>{correcting ? "What was wrong" : "Note (optional)"}<TextInput required={Boolean(correcting)} maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} /></label>
        <label>Time, if not {correcting ? "the same" : "now"}<TextInput type="datetime-local" value={at} onChange={(event) => setAt(event.target.value)} /></label></div>
      {error}
      <div className="ipd-actions"><Button type="submit" disabled={busy}>{busy ? "Saving…" : correcting ? "Save correction" : "Save entry"}</Button>{correcting && <Button type="button" variant="quiet" onClick={onStop}>Cancel</Button>}</div>
    </form></Card>;
}
