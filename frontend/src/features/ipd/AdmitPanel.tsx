import { useCallback, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, Card, SelectInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { admitPatient, fetchAdmitOptions, fetchBoard, fetchWaiting, type Admitted } from "./api";
import { BedSelect, LoadStatus, PatientPicker } from "./common";
import { useLoad, useSave } from "./hooks";
import { ParticularsFieldset } from "./ParticularsCard";
import { NO_PARTICULARS } from "./presentation";

type Person = { id: string; name: string; uhid: string };

/** Admit from an emergency request, from an OPD visit, or directly. */
export default function AdmitPanel() {
  const { user } = useAuth();
  const waiting = useLoad(fetchWaiting, "Could not load emergency requests.", true);
  const [person, setPerson] = useState<Person | null>(null);
  const [done, setDone] = useState<Admitted | null>(null);
  const pick = (next: Person) => { setPerson(next); setDone(null); };
  return <div className="er-stack">
    {done && <FeedbackMessage kind="notice">{done.patient_name} is admitted as {done.number}.{" "}
      {hasPermission(user, "ipd.read") && <Link to={`/inpatients/${done.id}`}>Open the admission</Link>}</FeedbackMessage>}
    {person ? <AdmitForm key={person.id} person={person} onClose={() => setPerson(null)}
      onAdmitted={(row) => { setDone(row); setPerson(null); waiting.reload(); }} /> : <>
      <Card className="er-stack"><h2>Waiting in Emergency for a bed</h2>
        <LoadStatus {...waiting} label="Loading requests…" />
        {waiting.data?.length === 0 && <p className="field-help">No emergency patient is waiting.</p>}
        {waiting.data && waiting.data.length > 0 && <ul className="ipd-rows">{waiting.data.map((row) => <li key={row.id} className="ipd-row">
          <div className="er-who"><strong>{row.patient_name}</strong><span>{row.patient_uhid} · {row.visit_number}</span></div>
          <div className="er-who"><span>{row.reason}</span></div>
          <div className="er-who"><span>{row.department_name}</span><span>{row.requested_by_name}, {formatHospitalDateTime(row.requested_at)}</span></div>
          <Button type="button" onClick={() => pick({ id: row.patient_id, name: row.patient_name, uhid: row.patient_uhid })}>Admit</Button>
        </li>)}</ul>}
      </Card>
      <Card className="er-stack"><h2>Admit another patient</h2><PatientPicker onPick={pick} /></Card>
    </>}
  </div>;
}

function AdmitForm({ person, onClose, onAdmitted }: { person: Person; onClose: () => void; onAdmitted: (row: Admitted) => void }) {
  const fetcher = useCallback(() => Promise.all([fetchAdmitOptions(person.id), fetchBoard()]), [person.id]);
  const { data, problem, reload } = useLoad(fetcher, "Could not prepare the admission.");
  const [form, setForm] = useState({ bed: "", opd: "" });
  const [typed, setTyped] = useState<{ department?: string; doctor?: string; diagnosis?: string }>({});
  const [particulars, setParticulars] = useState(NO_PARTICULARS);
  const { busy, save, error } = useSave();
  const [options, beds] = data ?? [];
  const request = options?.admission_request ?? null;
  const visit = options?.opd_visits.find((row) => String(row.id) === form.opd);
  const doctorIds = options?.doctors.map((row) => row.id) ?? [];
  // Start from what the request or visit says; anything typed here wins.
  const suggested = (id?: number) => id && doctorIds.includes(id) ? String(id) : "";
  const department = typed.department ?? String(request?.department_id ?? visit?.department_id ?? "");
  const doctor = typed.doctor ?? suggested(request?.requested_by_id ?? visit?.practitioner_id);
  const diagnosis = typed.diagnosis ?? request?.reason ?? "";

  function submit(event: FormEvent) {
    event.preventDefault();
    const recorded = JSON.stringify(particulars) !== JSON.stringify(NO_PARTICULARS);
    void save(async () => onAdmitted(await admitPatient({
      patient_id: person.id, bed_id: form.bed, department_id: Number(department), doctor_id: Number(doctor), diagnosis,
      ...(request ? { admission_request_id: request.id } : visit ? { opd_encounter_id: visit.id } : {}),
      ...(recorded ? { particulars } : {}),
    }))).then((ok) => { if (!ok) reload(); }); // the bed may have been taken meanwhile
  }

  return <Card className="er-stack">
    <div className="ipd-bar"><h2>Admit {person.name} ({person.uhid})</h2><Button type="button" variant="quiet" onClick={onClose}>Choose another patient</Button></div>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading beds and doctors…" />
    {options && beds && (!options.ready ? <FeedbackMessage kind="error">No one can be admitted yet: an administrator must first choose how bed time is charged, under Setup.</FeedbackMessage>
      : <form className="er-stack" onSubmit={submit}>
        {request && <FeedbackMessage kind="notice">Emergency asked for this admission ({request.visit_number}, {request.requested_by_name}). Admitting accepts the request.</FeedbackMessage>}
        <div className="form-grid">
          {!request && options.opd_visits.length > 0 && <label>From an OPD visit (optional)<SelectInput value={form.opd} onChange={(event) => setForm({ ...form, opd: event.target.value })}>
            <option value="">Direct admission</option>
            {options.opd_visits.map((row) => <option key={row.id} value={row.id}>{row.number} · {row.department_name} · {row.doctor_name}</option>)}</SelectInput></label>}
          <label>Department<SelectInput required value={department} onChange={(event) => setTyped({ ...typed, department: event.target.value })}>
            <option value="">Choose</option>{options.departments.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>
          <label>Admitting doctor<SelectInput required value={doctor} onChange={(event) => setTyped({ ...typed, doctor: event.target.value })}>
            <option value="">Choose</option>{options.doctors.map((row) => <option key={row.id} value={row.id}>{row.name}{row.specialty && ` (${row.specialty})`}</option>)}</SelectInput></label>
          <BedSelect label="Bed" beds={beds} patientId={person.id} value={form.bed} onChange={(bed) => setForm({ ...form, bed })} />
        </div>
        <label className="er-field">Reason for admission or diagnosis<textarea className="text-input" required rows={3} maxLength={2000} value={diagnosis} onChange={(event) => setTyped({ ...typed, diagnosis: event.target.value })} /></label>
        <h3>Attendant, consent and estimate (can be added later)</h3>
        <ParticularsFieldset value={particulars} onChange={setParticulars} />
        {error}
        <div><Button type="submit" disabled={busy}>{busy ? "Admitting…" : "Admit"}</Button></div>
      </form>)}
  </Card>;
}
