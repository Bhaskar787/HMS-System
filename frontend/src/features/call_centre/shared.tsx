import { useState } from "react";
import { Button, SelectInput, TextInput } from "../../shared/components/ui";
import { useSave } from "../ipd/hooks";
import { findPatients, type FoundPatient, type LinkedPatient, type NextStep } from "./api";
import { closingOutcomes, hospitalDay, OUTCOMES, type Outcome } from "./presentation";

/** Every call ends with an answer or with a day to ring back. */
export function NextStepFields({ value, onChange, reached = true }: { value: NextStep; onChange: (next: NextStep) => void; reached?: boolean }) {
  return <>
    <label>What happens next?<SelectInput value={value.outcome || "later"} onChange={(event) => onChange(event.target.value === "later"
      ? { outcome: "", follow_up_on: hospitalDay() } : { outcome: event.target.value as Outcome, follow_up_on: null })}>
      <option value="later">Call back later</option>
      {closingOutcomes(reached).map((key) => <option key={key} value={key}>Close: {OUTCOMES[key]}</option>)}
    </SelectInput></label>
    {!value.outcome && <label>Call back on<TextInput type="date" required min={hospitalDay()} value={value.follow_up_on ?? ""}
      onChange={(event) => onChange({ outcome: "", follow_up_on: event.target.value })} /></label>}
  </>;
}

/** Finds only patients this person may see, and shows only what confirms who is calling. */
export function CallerPatient({ chosen, onChoose, busy = false }: { chosen: LinkedPatient | null; onChoose: (patient: LinkedPatient | null) => void; busy?: boolean }) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<FoundPatient[] | null>(null);
  const { busy: searching, save, error } = useSave();
  if (chosen) return <div className="er-choices"><span><strong>{chosen.name}</strong> {chosen.uhid}</span>
    <Button type="button" variant="quiet" onClick={() => onChoose(null)}>Change</Button></div>;
  const search = () => { if (query.trim().length >= 3) void save(async () => setFound(await findPatients(query.trim()))); };
  return <div className="er-stack">
    <div className="er-search">
      <label>Find by UHID, phone or name<TextInput value={query} maxLength={80} onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); search(); } }} /></label>
      <Button type="button" variant="secondary" disabled={searching || query.trim().length < 3} onClick={search}>{searching ? "Searching…" : "Search"}</Button>
    </div>
    {error}
    {found && (found.length === 0 ? <p className="field-help">No matching patient. The call can be logged without one; the front desk registers new patients.</p>
      : <ul className="er-results">{found.map((patient) => <li key={patient.id}>
        <span><strong>{patient.name}</strong> {patient.uhid}{patient.phone_ending && ` · phone ending ${patient.phone_ending}`}</span>
        <Button type="button" variant="secondary" className="button-sm" disabled={busy} onClick={() => onChoose(patient)}>Choose</Button>
      </li>)}</ul>)}
  </div>;
}
