import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import { LoadStatus, PatientPicker } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import type { PatientSearchResult } from "../patients/api";
import { bookOperation, fetchSetup, type Anaesthesia, type OperationRow, type Setup, type Side, type Urgency } from "./api";
import { SIDES } from "./presentation";
import { Slot, type SlotValue } from "./Slot";

export default function BookPanel() {
  const { data, problem, reload } = useLoad(fetchSetup, "Could not load the theatre setup.");
  const [patient, setPatient] = useState<PatientSearchResult | null>(null);
  const [done, setDone] = useState<OperationRow | null>(null);
  if (!data) return <LoadStatus data={data} problem={problem} reload={reload} label="Loading theatres and doctors…" />;
  if (data.missing.length > 0) return <FeedbackMessage kind="error">Nothing can be booked yet. An administrator must first set up: {data.missing.join("; ")}.</FeedbackMessage>;
  return <div className="er-stack">
    {done && <FeedbackMessage kind="notice">{done.patient.name} is booked as {done.number}, {formatHospitalDateTime(done.starts_at!)}, {done.theatre}. <Link to={`/theatre/${done.id}`}>Open the operation</Link></FeedbackMessage>}
    {patient ? <BookForm key={patient.id} patient={patient} setup={data} onClose={() => setPatient(null)} onBooked={(row) => { setDone(row); setPatient(null); }} />
      : <Card className="er-stack"><h2>Who is the operation for?</h2><PatientPicker onPick={(next) => { setPatient(next); setDone(null); }} /></Card>}
  </div>;
}

const EMPTY = { department: "", procedure: "", side: "" as Side | "", urgency: "" as Urgency | "", details: "" };

function BookForm({ patient, setup, onClose, onBooked }: { patient: PatientSearchResult; setup: Setup; onClose: () => void; onBooked: (row: OperationRow) => void }) {
  const [form, setForm] = useState(EMPTY);
  const [slot, setSlot] = useState<SlotValue>({ theatre: "", surgeon: "", anaesthetist: "", anaesthesia: "", starts: "", ends: "" });
  const { busy, save, error } = useSave();
  const set = (change: Partial<typeof EMPTY>) => setForm({ ...form, ...change });
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(async () => onBooked(await bookOperation({
      patient_id: patient.id, department_id: Number(form.department), procedure_id: form.procedure, side: form.side as Side, urgency: form.urgency as Urgency,
      details: form.details, theatre_id: slot.theatre, surgeon_id: Number(slot.surgeon), anaesthetist_id: slot.anaesthetist ? Number(slot.anaesthetist) : null,
      anaesthesia: slot.anaesthesia as Anaesthesia, starts_at: hospitalTimeToIso(slot.starts)!, ends_at: hospitalTimeToIso(slot.ends)!,
    })));
  }
  return <Card className="er-stack">
    <div className="ipd-bar"><h2>Book an operation for {patient.name} ({patient.uhid})</h2><Button type="button" variant="quiet" onClick={onClose}>Choose another patient</Button></div>
    <form className="er-stack" onSubmit={submit}>
      <div className="form-grid">
        <label>Procedure<SelectInput required value={form.procedure} onChange={(event) => set({ procedure: event.target.value })}><option value="">Choose</option>
          {setup.procedures.filter((row) => row.is_active).map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>
        <label>Side<SelectInput required value={form.side} onChange={(event) => set({ side: event.target.value as Side })}><option value="">Choose</option>
          {Object.entries(SIDES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
        <label>Department<SelectInput required value={form.department} onChange={(event) => set({ department: event.target.value })}><option value="">Choose</option>
          {setup.departments.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>
        <label>Urgency<SelectInput required value={form.urgency} onChange={(event) => set({ urgency: event.target.value as Urgency })}><option value="">Choose</option>
          <option value="elective">Planned</option><option value="emergency">Emergency</option></SelectInput></label>
      </div>
      <Slot setup={setup} value={slot} onChange={setSlot} required />
      <label className="er-field">What the team must know beforehand (optional)<TextInput maxLength={500} value={form.details} onChange={(event) => set({ details: event.target.value })} /></label>
      {error}
      <div><Button type="submit" disabled={busy}>{busy ? "Booking…" : "Book operation"}</Button></div>
    </form>
  </Card>;
}
