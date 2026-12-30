import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, EmptyState, LoadingState, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { errorText } from "../emr/api";
import { createBed, fetchBeds, updateBed, type Bed } from "./api";

/** The ER's own beds. The hospital-wide bed board comes with inpatients. */
export default function BedsPanel({ canConfigure }: { canConfigure: boolean }) {
  const [beds, setBeds] = useState<Bed[] | null>(null);
  const [problem, setProblem] = useState("");
  const [form, setForm] = useState({ code: "", name: "" });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    const load = () => fetchBeds()
      .then((rows) => { if (active) { setBeds(rows); setProblem(""); } })
      .catch((reason) => { if (active) setProblem(errorText(reason, "Could not load the beds.")); });
    void load();
    const poll = window.setInterval(() => { if (!document.hidden) void load(); }, 15_000);
    return () => { active = false; window.clearInterval(poll); };
  }, []);

  async function run(task: () => Promise<unknown>) {
    setBusy(true);
    try { await task(); setBeds(await fetchBeds()); setProblem(""); return true; }
    catch (reason) { setProblem(errorText(reason, "Could not save the bed.")); return false; }
    finally { setBusy(false); }
  }

  async function add(event: FormEvent) {
    event.preventDefault();
    if (await run(() => createBed(form))) setForm({ code: "", name: "" });
  }

  return <Card className="er-stack">
    <h2>Observation beds</h2>
    {problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage>}
    {!beds ? !problem && <LoadingState label="Loading beds…" />
      : beds.length === 0 ? <EmptyState title="No beds yet" description={canConfigure ? "Add the ER's beds and trolleys below." : "An administrator adds the ER's beds."} />
        : <ul className="er-beds">{beds.map((bed) => <li key={bed.id} className={bed.occupied ? "er-bed-taken" : ""}>
          <strong>{bed.code}</strong>{bed.name && <span>{bed.name}</span>}
          <Badge tone={bed.occupied ? "warning" : bed.is_active ? "success" : "neutral"}>{bed.occupied ? "Occupied" : bed.is_active ? "Available" : "Out of use"}</Badge>
          {bed.occupied && (bed.visit_id
            ? <Link to={`/emergency/visits/${bed.visit_id}`}>{bed.patient_name}</Link>
            : <span className="field-help">{canConfigure ? "Patient details are not shown here" : "Restricted patient record"}</span>)}
          {bed.since && <span className="field-help">Since {formatHospitalDateTime(bed.since)}</span>}
          {canConfigure && !bed.occupied && <Button type="button" variant="quiet" className="button-sm" disabled={busy}
            onClick={() => void run(() => updateBed(bed.id, { is_active: !bed.is_active }))}>{bed.is_active ? "Take out of use" : "Put back in use"}</Button>}
        </li>)}</ul>}
    {canConfigure && <form className="er-inline-form" onSubmit={(event) => void add(event)}>
      <label>Bed code<TextInput required maxLength={20} value={form.code} onChange={(event) => setForm({ ...form, code: event.target.value })} /></label>
      <label>Description (optional)<TextInput maxLength={100} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} /></label>
      <Button type="submit" disabled={busy}>Add bed</Button>
    </form>}
  </Card>;
}
