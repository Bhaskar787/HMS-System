import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Badge, Button, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { errorText, fetchVitals, recordVitals, type Vitals, type VitalsInput } from "./api";

type Field = keyof Omit<VitalsInput, "note" | "corrects">;

const FIELDS: { key: Field; label: string; unit: string; step?: string }[] = [
  { key: "bp_systolic", label: "BP upper", unit: "mmHg" },
  { key: "bp_diastolic", label: "BP lower", unit: "mmHg" },
  { key: "pulse", label: "Pulse", unit: "/min" },
  { key: "respiratory_rate", label: "Breaths", unit: "/min" },
  { key: "temperature_c", label: "Temp", unit: "°C", step: "0.1" },
  { key: "spo2", label: "SpO2", unit: "%" },
  { key: "weight_kg", label: "Weight", unit: "kg", step: "0.01" },
  { key: "height_cm", label: "Height", unit: "cm", step: "0.1" },
];

function summary(v: Vitals): string {
  const parts = [
    v.bp_systolic !== null ? `BP ${v.bp_systolic}/${v.bp_diastolic}` : "",
    v.pulse !== null ? `Pulse ${v.pulse}` : "",
    v.respiratory_rate !== null ? `RR ${v.respiratory_rate}` : "",
    v.temperature_c !== null ? `Temp ${v.temperature_c} °C` : "",
    v.spo2 !== null ? `SpO2 ${v.spo2}%` : "",
    v.weight_kg !== null ? `Wt ${v.weight_kg} kg` : "",
    v.height_cm !== null ? `Ht ${v.height_cm} cm` : "",
    v.bmi !== null ? `BMI ${v.bmi}` : "",
  ];
  return parts.filter(Boolean).join(" · ");
}

/**
 * Vitals for this visit. A set is never edited: "Correct" records a new set
 * that replaces the wrong one, and the wrong one stays in the list, struck through.
 */
export default function VitalsPanel({ encounterId, canRecord, path }: { encounterId: number; canRecord: boolean; path?: string }) {
  const when = path ? formatHospitalDateTime : formatHospitalTime; // those stays can last past midnight
  const [rows, setRows] = useState<Vitals[]>([]);
  const [form, setForm] = useState<VitalsInput>({});
  const [correcting, setCorrecting] = useState<Vitals | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchVitals(encounterId, path)
      .then((data) => { if (!cancelled) setRows(data); })
      .catch((reason) => { if (!cancelled) setProblem(errorText(reason, "Could not load vitals")); });
    return () => { cancelled = true; };
  }, [encounterId, path]);

  function startCorrection(row: Vitals) {
    setCorrecting(row);
    const values: VitalsInput = {};
    for (const field of FIELDS) {
      const value = row[field.key];
      if (value !== null) values[field.key] = String(value);
    }
    setForm(values);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await recordVitals(encounterId, { ...form, ...(correcting ? { corrects: correcting.id } : {}) }, path);
      toast.success(correcting ? "Correction saved. The earlier set is kept and marked." : "Vitals saved.");
      setForm({});
      setCorrecting(null);
      setRows(await fetchVitals(encounterId, path));
      setProblem("");
    } catch (reason) {
      toast.error(errorText(reason, "Could not save vitals"));
    } finally {
      setBusy(false);
    }
  }

  return <section className="card emr-panel" aria-labelledby="vitals-heading">
    <div className="emr-panel-heading"><h2 id="vitals-heading">Vitals</h2></div>
    {problem && <p className="error" role="alert">{problem}</p>}

    {rows.length === 0 ? <p className="field-help">No vitals recorded for this visit yet.</p>
      : <ul className="emr-vitals-list">{rows.map((row) => <li key={row.id} className={row.corrected ? "emr-corrected" : ""}>
        <span className="emr-time">{when(row.taken_at)}</span>
        <span>{summary(row)}{row.note ? ` · ${row.note}` : ""}</span>
        <span className="field-help">{row.recorded_by_name}</span>
        {row.corrected && <Badge tone="warning">Corrected</Badge>}
        {row.corrects_id && <Badge tone="info">Correction</Badge>}
        {canRecord && !row.corrected && <Button type="button" variant="quiet" className="button-sm" disabled={busy}
          onClick={() => startCorrection(row)}>Correct</Button>}
      </li>)}</ul>}

    {canRecord && <form className="emr-vitals-form" onSubmit={(event) => void submit(event)}>
      {correcting && <p className="field-help emr-correcting">Correcting the set taken at {when(correcting.taken_at)}.
        {" "}<Button type="button" variant="quiet" className="button-sm" onClick={() => { setCorrecting(null); setForm({}); }}>Cancel</Button></p>}
      <div className="emr-vitals-grid">{FIELDS.map((field) => <label key={field.key}>
        <span>{field.label} <small>{field.unit}</small></span>
        <TextInput type="number" inputMode="decimal" step={field.step ?? "1"} value={form[field.key] ?? ""}
          onChange={(event) => setForm({ ...form, [field.key]: event.target.value })} />
      </label>)}</div>
      <label className="emr-wide">Note (optional)<TextInput maxLength={200} value={form.note ?? ""}
        onChange={(event) => setForm({ ...form, note: event.target.value })} placeholder="e.g. taken after rest" /></label>
      <div><Button type="submit" disabled={busy}>{busy ? "Saving…" : correcting ? "Save correction" : "Save vitals"}</Button></div>
    </form>}
  </section>;
}