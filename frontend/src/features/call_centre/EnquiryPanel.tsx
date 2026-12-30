import { useCallback, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { fetchFreeSlots, type FreeSlot } from "../scheduling/api";
import {
  assignCall, bookFromCall, fetchCallTakers, fetchDoctorDay, fetchEnquiry, linkPatient, recordCall, type EnquiryDetail, type NextStep,
} from "./api";
import { dayText, dueState, EVENTS, hospitalDay, OUTCOMES, PURPOSES, RELATIONS } from "./presentation";
import { CallerPatient, NextStepFields } from "./shared";

type Update = (task: () => Promise<EnquiryDetail>, message: string) => void;

export default function EnquiryPanel({ id, canWrite, close }: { id: string; canWrite: boolean; close: () => void }) {
  const { user } = useAuth();
  const { data, setData, problem, reload } = useLoad(useCallback(() => fetchEnquiry(id), [id]), "Could not load this call.");
  const { busy, save, error } = useSave();
  const update: Update = (task, message) => void save(async () => { setData(await task()); toast.success(message); });
  const open = data?.status === "open" && canWrite;
  const canBook = isModuleEnabled(user, "appointments") && hasPermission(user, "appointments.write") && hasPermission(user, "appointments.read");
  const due = data && dueState(data.follow_up_on, hospitalDay());
  return <>
    <Card className="er-stack">
      <div className="ipd-bar"><h2>{data ? `${data.caller_name} · ${data.number}` : "Call"}</h2><Button type="button" variant="quiet" onClick={close}>Back to the list</Button></div>
      <LoadStatus data={data} problem={problem} reload={reload} label="Loading this call…" />
      {data && <>
        <div className="er-summary">
          <Badge tone={data.status === "open" ? "warning" : "success"}>{data.status === "open" ? "To call back" : data.outcome && OUTCOMES[data.outcome]}</Badge>
          {due?.text && <span className={due.late ? "er-over" : ""}>{due.text}</span>}
        </div>
        <dl className="er-facts er-facts-row">
          <div><dt>Phone</dt><dd>{data.caller_phone ? <a href={`tel:${data.caller_phone}`}>{data.caller_phone}</a> : "Not given"}</dd></div>
          <div><dt>Who called</dt><dd>{RELATIONS[data.relation]}</dd></div>
          <div><dt>Reason</dt><dd>{PURPOSES[data.purpose]}</dd></div>
          <div><dt>Patient</dt><dd>{data.patient ? `${data.patient.name} · ${data.patient.uhid}` : "Not linked"}</dd></div>
          <div><dt>Who rings back</dt><dd>{data.assigned_to?.name ?? "Anyone at the desk"}</dd></div>
          {data.notes && <div><dt>What they asked</dt><dd>{data.notes}</dd></div>}
          {data.appointment && <div><dt>Appointment</dt><dd>{data.appointment.doctor}, {data.appointment.department}, {formatHospitalDateTime(data.appointment.start_at)}</dd></div>}
        </dl>
        {error}
      </>}
    </Card>
    {open && data && <>
      <CallBackCard key={`call:${data.version}`} row={data} busy={busy} update={update} />
      <Card className="er-stack">
        <h2>Book an appointment</h2>
        {!data.patient ? hasPermission(user, "registration.read")
          ? <><p>First find the patient the appointment is for.</p>
            <CallerPatient chosen={null} busy={busy} onChoose={(patient) => { if (patient) update(() => linkPatient(data, patient.id), "Patient linked."); }} /></>
          : <p>You cannot open patient records, so ask the front desk to book.</p>
          : canBook ? <Booking row={data} busy={busy} update={update} /> : <p>Your role cannot book appointments.</p>}
      </Card>
    </>}
    {data && <Card className="er-stack"><h2>History</h2>
      <ul className="er-history">{data.events.map((row) => <li key={row.id}><strong>{EVENTS[row.kind]}{row.kind === "assigned" && ` to ${row.assigned_to || "anyone at the desk"}`}</strong>
        <span>{row.by} · {formatHospitalDateTime(row.created_at)}</span>
        {row.note && <span>{row.note}</span>}
        {row.follow_up_on && ["logged", "reached", "no_answer"].includes(row.kind) && <span>Call back on {dayText(row.follow_up_on)}</span>}
        {row.outcome && row.kind !== "booked" && <span>Closed: {OUTCOMES[row.outcome]}</span>}
      </li>)}</ul></Card>}
  </>;
}

function CallBackCard({ row, busy, update }: { row: EnquiryDetail; busy: boolean; update: Update }) {
  const [reached, setReached] = useState(true);
  const [note, setNote] = useState("");
  const [step, setStep] = useState<NextStep>({ outcome: "answered", follow_up_on: null });
  const [person, setPerson] = useState(String(row.assigned_to?.id ?? ""));
  const { data: staff } = useLoad(fetchCallTakers, "Could not load the staff list.");
  return <Card className="er-stack">
    <h2>Call back</h2>
    <form className="er-stack call-form" onSubmit={(event) => {
      event.preventDefault();
      update(() => recordCall(row, { reached, note, ...step }), "Call recorded.");
    }}>
      <div className="form-grid">
        <label>Did they answer?<SelectInput value={reached ? "yes" : "no"} onChange={(event) => {
          const answered = event.target.value === "yes";
          setReached(answered);
          setStep(answered ? { outcome: "answered", follow_up_on: null } : { outcome: "", follow_up_on: hospitalDay() });
        }}><option value="yes">Yes, we spoke</option><option value="no">No answer</option></SelectInput></label>
        <NextStepFields value={step} onChange={setStep} reached={reached} />
        <label>Note (optional)<TextInput maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} /></label>
      </div>
      <div><Button type="submit" disabled={busy}>Save this call</Button></div>
    </form>
    <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); update(() => assignCall(row, person ? Number(person) : null), "Assigned."); }}>
      <label>Who rings back<SelectInput value={person} onChange={(event) => setPerson(event.target.value)}>
        <option value="">Anyone at the desk</option>{staff?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</SelectInput></label>
      <Button type="submit" variant="secondary" disabled={busy || person === String(row.assigned_to?.id ?? "")}>Assign</Button>
    </form>
  </Card>;
}

function Booking({ row, busy, update }: { row: EnquiryDetail; busy: boolean; update: Update }) {
  const [date, setDate] = useState(hospitalDay());
  const [chosen, setChosen] = useState<{ practitioner: number; department: number } | null>(null);
  const { data, problem, reload } = useLoad(useCallback(() => date ? fetchDoctorDay(date) : Promise.resolve([]), [date]), "Could not load the doctors.");
  const free = data?.filter((doctor) => doctor.free_slots > 0);
  return <div className="er-stack call-form">
    <div className="er-inline-form"><label>Day<TextInput type="date" required min={hospitalDay()} value={date} onChange={(event) => { setDate(event.target.value); setChosen(null); }} /></label>
      <label>Doctor<SelectInput value={chosen ? `${chosen.practitioner}:${chosen.department}` : ""} onChange={(event) => {
        const [practitioner, department] = event.target.value.split(":").map(Number);
        setChosen(practitioner ? { practitioner, department } : null);
      }}><option value="">{free && free.length === 0 ? "Nobody has a free time this day" : "Choose a doctor"}</option>
        {free?.map((doctor) => <option key={`${doctor.practitioner_id}:${doctor.department_id}`} value={`${doctor.practitioner_id}:${doctor.department_id}`}>
          {doctor.doctor} · {doctor.department} · {doctor.free_slots} free</option>)}</SelectInput></label></div>
    {problem && <LoadStatus data={data} problem={problem} reload={reload} label="" />}
    {chosen && date && <Slots key={`${chosen.practitioner}:${chosen.department}:${date}:${row.version}`} {...chosen} date={date} busy={busy}
      book={(slot) => update(() => bookFromCall(row, slot.id), "Appointment booked and the call is closed.")} />}
  </div>;
}

function Slots({ practitioner, department, date, busy, book }: { practitioner: number; department: number; date: string; busy: boolean; book: (slot: FreeSlot) => void }) {
  const [picked, setPicked] = useState<FreeSlot | null>(null);
  const { data, problem, reload } = useLoad(useCallback(() => fetchFreeSlots(practitioner, date), [practitioner, date]), "Could not load the free times.");
  const slots = data?.filter((slot) => slot.department_id === department);
  return <>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading free times…" />
    {slots && <div className="call-slots" role="group" aria-label="Free times">{slots.map((slot) => <Button key={slot.id} type="button"
      variant={picked?.id === slot.id ? "primary" : "secondary"} aria-pressed={picked?.id === slot.id} onClick={() => setPicked(slot)}>{formatHospitalTime(slot.start_at)}</Button>)}</div>}
    {picked && <div className="er-choices"><span>{picked.practitioner_name}, {dayText(date)} at {formatHospitalTime(picked.start_at)}</span>
      <Button type="button" disabled={busy} onClick={() => book(picked)}>{busy ? "Booking…" : "Book this time"}</Button>
      <Button type="button" variant="quiet" disabled={busy} onClick={() => { setPicked(null); reload(); }}>Refresh the times</Button></div>}
  </>;
}
