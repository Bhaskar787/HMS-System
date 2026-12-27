import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { searchPatients, type PatientSearchResult } from "../patients/api";
import { fetchSchedulingDepartments, searchPractitioners, type PractitionerChoice, type SchedulingDepartment } from "../scheduling/api";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, ConfirmDialog, DataTable, EmptyState, PageHeader, TextInput } from "../../shared/components/ui";
import { formatHospitalTime } from "../../shared/formatting";
import {
  cancelTicket, checkInTicket, fetchNextSession, fetchTickets, issueTicket, kathmanduToday,
  PRIORITY_OPTIONS, STATUS_LABELS, statusTone, type NextSession, type PriorityReason, type TicketStatus, type WalkInTicket,
} from "./api";
import TicketSlipDialog from "./TicketSlip";
import "./queue.css";

const LIVE: TicketStatus[] = ["issued", "waiting"];

function dayLabel(date: string) {
  const today = kathmanduToday();
  if (date === today) return "Today";
  const tomorrow = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" })
    .format(new Date(Date.now() + 86400000));
  return date === tomorrow ? "Tomorrow" : date;
}

export default function WalkInDeskPage() {
  const { user } = useAuth();
  const canIssue = hasPermission(user, "queue.write");
  const canSearchPatients = isModuleEnabled(user, "registration") && hasPermission(user, "registration.read");

  // --- issue form ---
  const [departments, setDepartments] = useState<SchedulingDepartment[]>([]);
  const [departmentCode, setDepartmentCode] = useState("");
  const [doctorQuery, setDoctorQuery] = useState("");
  const [doctors, setDoctors] = useState<PractitionerChoice[]>([]);
  const [doctor, setDoctor] = useState<PractitionerChoice | null>(null);
  const [session, setSession] = useState<NextSession | null>(null);
  const [sessionMissing, setSessionMissing] = useState(false);
  const [patientQuery, setPatientQuery] = useState("");
  const [patientResults, setPatientResults] = useState<PatientSearchResult[]>([]);
  const [patientSearchDone, setPatientSearchDone] = useState(false);
  const [patient, setPatient] = useState<PatientSearchResult | null>(null);
  const [priority, setPriority] = useState<PriorityReason>("");
  const [receipt, setReceipt] = useState("");

  // --- day list ---
  const [allDoctors, setAllDoctors] = useState<PractitionerChoice[]>([]);
  const [tickets, setTickets] = useState<WalkInTicket[]>([]);
  const [listDate, setListDate] = useState(kathmanduToday());
  const [listDoctor, setListDoctor] = useState("");
  const [listStatus, setListStatus] = useState("");
  const [listPatient, setListPatient] = useState("");

  const [cancelTarget, setCancelTarget] = useState<WalkInTicket | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [slipTicketId, setSlipTicketId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  async function reload() {
    setTickets(await fetchTickets({ date: listDate, practitioner_id: listDoctor, status: listStatus, patient_q: listPatient.trim() }));
  }

  useEffect(() => {
    void Promise.all([fetchSchedulingDepartments(), searchPractitioners()])
      .then(([departmentRows, doctorRows]) => { setDepartments(departmentRows); setDoctors(doctorRows); setAllDoctors(doctorRows); })
      .catch((reason: Error) => toast.error(reason.message || "Could not load doctors"));
  }, []);

  // The list follows the date, doctor and status filters at once; the patient text applies on Refresh.
  useEffect(() => {
    let cancelled = false;
    void fetchTickets({ date: listDate, practitioner_id: listDoctor, status: listStatus })
      .then((rows) => { if (!cancelled) setTickets(rows); })
      .catch((reason: Error) => { if (!cancelled) toast.error(reason.message || "Could not load tickets"); });
    return () => { cancelled = true; };
  }, [listDate, listDoctor, listStatus]);

  useEffect(() => {
    if (!canIssue) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void searchPractitioners(doctorQuery, departmentCode)
        .then((rows) => { if (!cancelled) setDoctors(rows); })
        .catch((reason: Error) => { if (!cancelled) toast.error(reason.message || "Could not search doctors"); });
    }, 220);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [doctorQuery, departmentCode, canIssue]);

  async function chooseDoctor(choice: PractitionerChoice) {
    setDoctor(choice); setDoctorQuery(choice.name); setSession(null); setSessionMissing(false);
    await loadSession(choice.id);
  }

  async function loadSession(practitionerId: number) {
    try { setSession(await fetchNextSession(practitionerId)); setSessionMissing(false); }
    catch { setSession(null); setSessionMissing(true); }
  }

  function clearDoctor() {
    setDoctor(null); setSession(null); setSessionMissing(false);
  }

  async function lookupPatients() {
    setBusy(true); setPatient(null); setPatientSearchDone(false);
    try { const response = await searchPatients(patientQuery.trim(), 1); setPatientResults(response.results); setPatientSearchDone(true); }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not search patients"); }
    finally { setBusy(false); }
  }

  async function issue(event: FormEvent) {
    event.preventDefault();
    if (!doctor || !patient || !session) return;
    setBusy(true);
    try {
      const ticket = await issueTicket({ patient_id: patient.id, practitioner_id: doctor.id, priority_reason: priority, payment_reference: receipt.trim() });
      toast.success(`${ticket.token} issued to ${ticket.patient_name} for ${ticket.doctor_name}, ${dayLabel(ticket.session_date)} about ${formatHospitalTime(ticket.approx_time)}.`, { duration: 7000 });
      setPatient(null); setPatientResults([]); setPatientQuery(""); setPatientSearchDone(false); setPriority(""); setReceipt("");
      setSlipTicketId(ticket.id);
      await Promise.all([loadSession(doctor.id), reload()]);
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : "Could not issue the ticket");
      await loadSession(doctor.id);
    } finally { setBusy(false); }
  }

  async function checkIn(ticket: WalkInTicket) {
    setBusy(true);
    try { const updated = await checkInTicket(ticket.id); toast.success(`${updated.token} checked in. ${updated.patient_name} is now waiting.`); await reload(); }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not check in"); }
    finally { setBusy(false); }
  }

  async function cancel() {
    if (!cancelTarget || !cancelReason.trim()) return;
    setBusy(true);
    try {
      const updated = await cancelTicket(cancelTarget.id, cancelReason.trim());
      toast.success(`${updated.token} cancelled. The place is free again.`);
      setCancelTarget(null); setCancelReason("");
      await reload();
      if (doctor) await loadSession(doctor.id);
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not cancel"); }
    finally { setBusy(false); }
  }

  const today = kathmanduToday();

  return <div className="page-stack">
    <PageHeader eyebrow="Patient care · Queue" title="Walk-in tickets" description="Give walk-in patients a token for the doctor's next walk-in session, then check them in, cancel or reprint." />

    {canIssue && <form className="card walkin-issue" onSubmit={(event) => void issue(event)}>
      <h2>Issue a walk-in ticket</h2>
      <div className="walkin-issue-grid">
        <label>Department<select value={departmentCode} onChange={(event) => { setDepartmentCode(event.target.value); clearDoctor(); }}>
          <option value="">All departments</option>
          {departments.map((item) => <option key={item.id} value={item.code}>{item.name}</option>)}
        </select></label>
        <label>Doctor<input type="search" value={doctorQuery} autoComplete="off" placeholder="Search by name or specialty"
          onChange={(event) => { setDoctorQuery(event.target.value); clearDoctor(); }} />
          {doctorQuery.trim() && !doctor && <div className="practitioner-options" role="listbox" aria-label="Doctor search results">
            {doctors.length ? doctors.map((item) => <button type="button" role="option" aria-selected="false" key={item.id} onClick={() => void chooseDoctor(item)}>
              <strong>{item.name}</strong><span>{[item.specialty, item.department_name].filter(Boolean).join(" · ")}</span>
            </button>) : <p>No active doctors match.</p>}
          </div>}
        </label>
      </div>

      {sessionMissing && doctor && <EmptyState title="No walk-in tickets available" description={`${doctor.name} has no walk-in session with tickets left in the next 7 days.`} />}

      {session && <div className="walkin-session" aria-live="polite">
        <div className="walkin-session-main">
          <p className="page-eyebrow">Next walk-in session</p>
          <h3>{dayLabel(session.session_date)} · {formatHospitalTime(session.session_start)} to {formatHospitalTime(session.session_end)}</h3>
          <p>{session.doctor_name} · {session.department_name}{session.room ? ` · ${session.room}` : ""}</p>
          <p className="field-help">Last ticket for this session before {formatHospitalTime(session.last_ticket_before)} · {session.minutes_per_patient} min per patient</p>
        </div>
        <div className="walkin-session-stats">
          <div><span>Tickets left</span><strong>{session.tickets_left} / {session.capacity}</strong></div>
          <div><span>Next token</span><strong>{session.next_token}</strong></div>
          <div><span>Approx. time</span><strong>{formatHospitalTime(session.approx_time)}</strong></div>
        </div>
      </div>}

      {session && (!canSearchPatients
        ? <FeedbackMessage kind="error">Your account can issue tickets but cannot search patients. Ask an administrator for patient search access.</FeedbackMessage>
        : <div className="walkin-patient">
          <div className="walkin-patient-search">
            <label>Patient (UHID, name or phone)<TextInput value={patientQuery} placeholder="e.g. A01-0000012-3 or Sita"
              onChange={(event) => { setPatientQuery(event.target.value); setPatient(null); setPatientResults([]); setPatientSearchDone(false); }} /></label>
            <Button type="button" variant="secondary" disabled={busy || patientQuery.trim().length < 2} onClick={() => void lookupPatients()}>Search</Button>
          </div>
          {patientResults.length > 0 && <div className="patient-choice-list" role="radiogroup" aria-label="Patient search results">
            {patientResults.map((item) => <button type="button" role="radio" aria-checked={patient?.id === item.id} key={item.id}
              className={`patient-choice ${patient?.id === item.id ? "selected" : ""}`} onClick={() => setPatient(item)}>
              <strong>{item.name}</strong><span>{item.uhid} · {item.sex} · {item.status}</span>
            </button>)}
          </div>}
          {patientSearchDone && !patientResults.length && <p className="field-help">No matching patient. Register the patient first, then search again.</p>}

          {patient && <div className="walkin-confirm">
            <label>Priority<select value={priority} onChange={(event) => setPriority(event.target.value as PriorityReason)}>
              {PRIORITY_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select><span className="field-help">Elderly, disabled and pregnant patients go to the front of the waiting line.</span></label>
            <label>Counter receipt no. (optional)<TextInput value={receipt} maxLength={60} onChange={(event) => setReceipt(event.target.value)} placeholder="e.g. RCPT-1043" /></label>
            <div className="walkin-confirm-summary">
              <p><strong>{patient.name}</strong> · {patient.uhid}</p>
              <p>{session.next_token} · {session.doctor_name} · {dayLabel(session.session_date)} about {formatHospitalTime(session.approx_time)}</p>
              <Button disabled={busy}>{busy ? "Issuing…" : `Issue ${session.next_token}`}</Button>
            </div>
          </div>}
        </div>)}
    </form>}

    <section className="card appointment-list">
      <div className="list-heading">
        <div><p className="page-eyebrow">Walk-in queue</p><h2>Tickets</h2></div>
        <div className="list-tools walkin-list-tools">
          <label>Date<input type="date" value={listDate} onChange={(event) => setListDate(event.target.value || today)} /></label>
          <label>Doctor<select value={listDoctor} onChange={(event) => setListDoctor(event.target.value)}>
            <option value="">All doctors</option>{allDoctors.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select></label>
          <label>Status<select value={listStatus} onChange={(event) => setListStatus(event.target.value)}>
            <option value="">All statuses</option>
            {(Object.keys(STATUS_LABELS) as TicketStatus[]).map((item) => <option key={item} value={item}>{STATUS_LABELS[item]}</option>)}
          </select></label>
          <label>Patient<TextInput value={listPatient} onChange={(event) => setListPatient(event.target.value)} placeholder="Name or UHID" /></label>
          <Button type="button" variant="secondary" disabled={busy} onClick={() => void reload().catch((reason: Error) => toast.error(reason.message))}>Refresh</Button>
        </div>
      </div>
      {tickets.length === 0
        ? <EmptyState title="No tickets" description="No walk-in tickets match these filters for this date." />
        : <DataTable><thead><tr><th>Token</th><th>Patient</th><th>Doctor</th><th>Room</th><th>Approx.</th><th>Priority</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>{tickets.map((ticket) => <tr key={ticket.id}>
            <td><strong>{ticket.token}</strong><span className="table-subtitle">{ticket.session_date}</span></td>
            <td><strong>{ticket.patient_name}</strong><span className="table-subtitle">{ticket.uhid}</span></td>
            <td>{ticket.doctor_name}<span className="table-subtitle">{ticket.department_name}</span></td>
            <td>{ticket.room || "-"}</td>
            <td>{formatHospitalTime(ticket.approx_time)}</td>
            <td>{ticket.priority_reason ? <Badge tone="warning">{ticket.priority_reason}</Badge> : "-"}</td>
            <td><Badge tone={statusTone(ticket.status)}>{STATUS_LABELS[ticket.status]}</Badge></td>
            <td><div className="row-actions">
              {canIssue && ticket.status === "issued" && ticket.session_date === today &&
                <Button variant="quiet" className="button-sm" disabled={busy} onClick={() => void checkIn(ticket)}>Check in</Button>}
              {LIVE.includes(ticket.status) &&
                <Button variant="quiet" className="button-sm" onClick={() => setSlipTicketId(ticket.id)}>Print</Button>}
              {canIssue && LIVE.includes(ticket.status) &&
                <Button variant="quiet" className="button-sm" disabled={busy} onClick={() => { setCancelTarget(ticket); setCancelReason(""); }}>Cancel</Button>}
            </div></td>
          </tr>)}</tbody></DataTable>}
    </section>

    <ConfirmDialog open={Boolean(cancelTarget)} title={`Cancel ${cancelTarget?.token ?? "ticket"}`}
      description="The place opens up for another patient. The token number is not given to anyone else."
      confirmLabel={busy ? "Cancelling…" : "Cancel ticket"} onCancel={() => setCancelTarget(null)} onConfirm={() => void cancel()}>
      <label className="dialog-field">Reason<TextInput maxLength={200} required value={cancelReason} onChange={(event) => setCancelReason(event.target.value)} placeholder="e.g. Patient left" /></label>
    </ConfirmDialog>

    {slipTicketId !== null && <TicketSlipDialog ticketId={slipTicketId} onClose={() => setSlipTicketId(null)} />}
  </div>;
}