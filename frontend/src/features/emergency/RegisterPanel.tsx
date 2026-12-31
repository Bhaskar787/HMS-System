import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { errorText } from "../emr/api";
import { searchPatients, type PatientSearchResult } from "../patients/api";
import { patientDate, patientSexLabel } from "../patients/patientFormatting";
import CancelVisit from "./CancelVisit";
import { registerVisit, type ArrivalMode, type Registered, type Registration, type Sex } from "./api";
import { ARRIVAL_MODES, estimatedBirthDate } from "./presentation";

type Mode = "existing" | "new" | "unknown";
const EMPTY = { name: "", sex: "" as Sex | "", dob: "", age: "", phone: "", complaint: "", arrival_mode: "walk_in" as ArrivalMode, brought_by: "", identifying_marks: "" };

/** Rapid registration: only what is needed to start care. Payment is never asked. */
export default function RegisterPanel() {
  const { user } = useAuth();
  const canSearch = hasPermission(user, "registration.read");
  const canCreate = hasPermission(user, "registration.write");
  const [mode, setMode] = useState<Mode>(canSearch ? "existing" : "unknown");
  const [form, setForm] = useState(EMPTY);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<PatientSearchResult[] | null>(null);
  const [chosen, setChosen] = useState<PatientSearchResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [done, setDone] = useState<Registered | null>(null);
  const set = (change: Partial<typeof EMPTY>) => setForm({ ...form, ...change });

  function choose(next: Mode) { setMode(next); setProblem(""); setDone(null); }

  async function search() {
    setBusy(true); setProblem(""); setChosen(null);
    try { setResults((await searchPatients(query.trim())).results); }
    catch (reason) { setProblem(errorText(reason, "Search failed.")); }
    finally { setBusy(false); }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (mode === "existing" && !chosen) { setProblem("Search for the patient and choose them first."); return; }
    if (mode === "new" && !form.dob && !form.age) { setProblem("Enter the date of birth, or an approximate age."); return; }
    const body: Registration = {
      complaint: form.complaint, arrival_mode: form.arrival_mode, brought_by: form.brought_by,
      identifying_marks: mode === "unknown" ? form.identifying_marks : "",
    };
    if (mode === "existing") body.patient_id = chosen!.id;
    if (mode === "unknown") body.unknown = { sex: form.sex as Sex, estimated_age: form.age === "" ? null : Number(form.age) };
    if (mode === "new") body.new_patient = {
      name: form.name, sex: form.sex as Sex, phone: form.phone, dob_is_estimated: !form.dob,
      dob: form.dob || estimatedBirthDate(Number(form.age), new Date().getTime()),
    };
    setBusy(true); setProblem(""); setDone(null);
    try {
      setDone(await registerVisit(body));
      setForm(EMPTY); setQuery(""); setResults(null); setChosen(null);
    } catch (reason) { setProblem(errorText(reason, "Could not register the patient.")); }
    finally { setBusy(false); }
  }

  const modes: [Mode, string][] = [
    ...(canSearch ? [["existing", "On file"] as [Mode, string]] : []),
    ...(canCreate ? [["new", "New patient"] as [Mode, string]] : []),
    ["unknown", "Unknown patient"],
  ];
  return <Card className="er-stack">
    <h2>Register an arrival</h2>
    {done && <FeedbackMessage kind="notice">{done.patient_name} is registered as {done.number} (UHID {done.patient_uhid}).{" "}
      {hasPermission(user, "emergency.read") && <Link to={`/emergency/visits/${done.id}`}>Open the visit to triage</Link>}</FeedbackMessage>}
    {done && <CancelVisit key={done.id} visitId={done.id} onCancelled={() => { setDone(null); toast.success(`Visit ${done.number} is cancelled.`); }} />}
    <div className="er-choices" role="group" aria-label="Who has arrived">
      {modes.map(([key, label]) => <Button key={key} type="button" variant={mode === key ? "primary" : "secondary"}
        aria-pressed={mode === key} onClick={() => choose(key)}>{label}</Button>)}
    </div>

    {mode === "existing" && <form className="er-search" onSubmit={(event) => { event.preventDefault(); void search(); }}>
      <label>Find by UHID, phone or name<TextInput value={query} minLength={3} required onChange={(event) => setQuery(event.target.value)} /></label>
      <Button type="submit" variant="secondary" disabled={busy}>Search</Button>
    </form>}
    {mode === "existing" && results && (results.length === 0
      ? <p className="field-help">{canCreate ? "No matching patient. Do not wait: register them as a new or unknown patient." : "No matching patient. Do not wait: register them as an unknown patient."}</p>
      : <ul className="er-results">{results.map((patient) => <li key={patient.id}><label>
        <input type="radio" name="er-patient" checked={chosen?.id === patient.id} onChange={() => setChosen(patient)} />
        <span><strong>{patient.name}</strong> {patient.uhid} · {patientSexLabel(patient.sex)} · born {patientDate(patient.dob)}</span>
      </label></li>)}</ul>)}

    <form className="er-stack" onSubmit={(event) => void submit(event)}>
      <div className="form-grid">
        {mode === "new" && <label>Full name<TextInput required maxLength={200} value={form.name} onChange={(event) => set({ name: event.target.value })} /></label>}
        {mode !== "existing" && <label>Sex<SelectInput required value={form.sex} onChange={(event) => set({ sex: event.target.value as Sex })}>
          <option value="">Choose</option><option value="M">Male</option><option value="F">Female</option><option value="O">Other</option><option value="U">Unknown</option>
        </SelectInput></label>}
        {mode === "new" && <label>Date of birth<TextInput type="date" value={form.dob} onChange={(event) => set({ dob: event.target.value })} /></label>}
        {mode !== "existing" && <label>{mode === "new" ? "Or approximate age (years)" : "Approximate age in years (optional)"}
          <TextInput type="number" min={0} max={120} value={form.age} disabled={mode === "new" && Boolean(form.dob)} onChange={(event) => set({ age: event.target.value })} /></label>}
        {mode === "new" && <label>Mobile (optional)<TextInput type="tel" maxLength={20} value={form.phone} onChange={(event) => set({ phone: event.target.value })} /></label>}
        <label>Why did they come?<TextInput required maxLength={300} value={form.complaint} onChange={(event) => set({ complaint: event.target.value })} /></label>
        <label>How did they arrive?<SelectInput value={form.arrival_mode} onChange={(event) => set({ arrival_mode: event.target.value as ArrivalMode })}>
          {Object.entries(ARRIVAL_MODES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
        <label>Brought by (optional)<TextInput maxLength={200} value={form.brought_by} onChange={(event) => set({ brought_by: event.target.value })} /></label>
        {mode === "unknown" && <label>Clothing, marks or belongings (optional)<TextInput maxLength={500} value={form.identifying_marks} onChange={(event) => set({ identifying_marks: event.target.value })} /></label>}
      </div>
      {problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage>}
      <div><Button type="submit" disabled={busy}>{busy ? "Please wait…" : "Register arrival"}</Button></div>
    </form>
  </Card>;
}
