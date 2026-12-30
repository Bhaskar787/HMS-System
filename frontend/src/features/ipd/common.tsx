import { useState, type FormEvent } from "react";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, LoadingState, SelectInput, TextInput } from "../../shared/components/ui";
import { searchPatients, type PatientSearchResult } from "../patients/api";
import { patientDate, patientSexLabel } from "../patients/patientFormatting";
import type { BoardBed } from "./api";
import { useSave } from "./hooks";
import { bedsFor } from "./presentation";

/** The error of a failed load, or a spinner while there is nothing to show yet. */
export function LoadStatus({ data, problem, reload, label }: { data: unknown; problem: string; reload: () => void; label: string }) {
  if (problem) return <div className="er-stack"><FeedbackMessage kind="error">{data ? "This may be out of date. " : ""}{problem}</FeedbackMessage>
    <div><Button type="button" variant="secondary" onClick={reload}>Try again</Button></div></div>;
  return data ? null : <LoadingState label={label} />;
}

/** One text field and a button, for the many actions that only need a reason. */
export function ReasonForm({ label, action, busy, onSubmit, onCancel, danger = false, maxLength = 300 }: {
  label: string; action: string; busy: boolean; onSubmit: (reason: string) => void; onCancel?: () => void; danger?: boolean; maxLength?: number;
}) {
  const [reason, setReason] = useState("");
  return <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); onSubmit(reason); }}>
    <label>{label}<TextInput required autoFocus={Boolean(onCancel)} maxLength={maxLength} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
    <Button type="submit" variant={danger ? "danger" : "secondary"} disabled={busy || !reason.trim()}>{action}</Button>
    {onCancel && <Button type="button" variant="quiet" disabled={busy} onClick={onCancel}>Close</Button>}
  </form>;
}

export function PatientPicker({ onPick }: { onPick: (patient: PatientSearchResult) => void }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<PatientSearchResult[] | null>(null);
  const { busy, save, error } = useSave();
  function search(event: FormEvent) {
    event.preventDefault();
    void save(async () => setResults((await searchPatients(query.trim())).results));
  }
  return <div className="er-stack">
    <form className="er-search" onSubmit={search}>
      <label>Find by UHID, phone or name<TextInput value={query} minLength={3} required onChange={(event) => setQuery(event.target.value)} /></label>
      <Button type="submit" variant="secondary" disabled={busy}>{busy ? "Searching…" : "Search"}</Button>
    </form>
    {error}
    {results && (results.length === 0 ? <p className="field-help">No matching patient. Register the patient first.</p>
      : <ul className="er-results">{results.map((patient) => <li key={patient.id}>
        <span><strong>{patient.name}</strong> {patient.uhid} · {patientSexLabel(patient.sex)} · born {patientDate(patient.dob)}</span>
        <Button type="button" variant="secondary" className="button-sm" onClick={() => onPick(patient)}>Choose</Button>
      </li>)}</ul>)}
  </div>;
}

export function BedSelect({ beds, patientId, value, onChange, label }: {
  beds: BoardBed[]; patientId: string; value: string; onChange: (id: string) => void; label: string;
}) {
  const free = bedsFor(beds, patientId);
  return <label>{label}<SelectInput required value={value} disabled={free.length === 0} onChange={(event) => onChange(event.target.value)}>
    <option value="">{free.length ? "Choose a bed" : "No free bed"}</option>
    {free.map((bed) => <option key={bed.id} value={bed.id}>{bed.ward} · {bed.room} · {bed.code} ({bed.bed_class}){bed.status === "reserved" ? " · reserved for this patient" : ""}</option>)}
  </SelectInput></label>;
}
