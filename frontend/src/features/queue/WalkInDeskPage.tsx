import { useEffect, useRef, useState, type FormEvent } from "react";
import { toast } from "sonner";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { CheckCircle2, MoreHorizontal, Printer, XCircle } from "lucide-react";
import { useAuth } from "../auth/AuthProvider";
import { canUseQueue, hasPermission, isModuleEnabled } from "../auth/access";
import { searchPatients, type PatientSearchResult } from "../patients/api";
import { type PractitionerChoice, type SchedulingDepartment } from "../scheduling/api";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, ConfirmDialog, DataTable, EmptyState, PageHeader, TextInput } from "../../shared/components/ui";
import { formatHospitalTime } from "../../shared/formatting";
import {
  cancelTicket, checkInTicket, fetchNextSession, fetchTickets, fetchTicketHistoryOptions, fetchWalkInDiscovery, issueTicket, kathmanduToday,
  PRIORITY_OPTIONS, STATUS_LABELS, type NextSession, type PriorityReason, type TicketStatus, type WalkInTicket,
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
  const canIssue = canUseQueue(user, "queue.write");
  const issuing = useRef(false);
  const sessionRequest = useRef(0);
  const canSearchPatients = isModuleEnabled(user, "registration") && hasPermission(user, "registration.read");

  // --- issue form ---
  const [departments, setDepartments] = useState<SchedulingDepartment[]>([]);
  const [departmentCode, setDepartmentCode] = useState("");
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
  const [allDoctors, setAllDoctors] = useState<{ id: number; name: string }[]>([]);
  const [tickets, setTickets] = useState<WalkInTicket[]>([]);
  const [listDate, setListDate] = useState(kathmanduToday());
  const [listDoctor, setListDoctor] = useState("");
  const [listStatus, setListStatus] = useState("");
  const [listPatient, setListPatient] = useState("");

  const [cancelTarget, setCancelTarget] = useState<WalkInTicket | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [slipTicketId, setSlipTicketId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [discoveryState, setDiscoveryState] = useState<"loading" | "ready" | "denied" | "error">("loading");
  const [configuredDepartments, setConfiguredDepartments] = useState(0);

  async function reload() {
    setTickets(await fetchTickets({ date: listDate, practitioner_id: listDoctor, status: listStatus, patient_q: listPatient.trim() }));
  }

  useEffect(() => {
    let active = true;
    void fetchWalkInDiscovery()
      .then(({ departments: departmentRows, practitioners: doctorRows, configured_department_count }) => {
        if (active) { setDepartments(departmentRows); setDoctors(doctorRows);
          setConfiguredDepartments(configured_department_count); setDiscoveryState("ready"); }
      })
      .catch((reason: unknown) => {
        if (active) setDiscoveryState(reason instanceof Error && "status" in reason && reason.status === 403 ? "denied" : "error");
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    void fetchTicketHistoryOptions().then(result => {
      if (active) setAllDoctors(result.practitioners);
    }).catch(() => { if (active) setAllDoctors([]); });
    return () => { active = false; };
  }, []);

  // The list follows the date, doctor and status filters at once; the patient text applies on Refresh.
  useEffect(() => {
    let cancelled = false;
    void fetchTickets({ date: listDate, practitioner_id: listDoctor, status: listStatus })
      .then((rows) => { if (!cancelled) setTickets(rows); })
      .catch((reason: Error) => { if (!cancelled) toast.error(reason.message || "Could not load tickets"); });
    return () => { cancelled = true; };
  }, [listDate, listDoctor, listStatus]);

  const visibleDoctors = doctors.filter(item =>
    !departmentCode || departments.find(dep => dep.code === departmentCode)?.id === item.department_id);
  const historyDoctors = [...allDoctors, ...doctors.map(item => ({ id: item.id, name: item.name }))]
    .filter((item, index, rows) => rows.findIndex(row => row.id === item.id) === index)
    .sort((a, b) => a.name.localeCompare(b.name));

  async function chooseDoctor(choice: PractitionerChoice | null) {
    if (!choice) { clearDoctor(); return; }
    setDoctor(choice); setSession(null); setSessionMissing(false);
    await loadSession(choice.id, choice.department_id);
  }

  async function loadSession(practitionerId: number, departmentId?: number | null) {
    const version = ++sessionRequest.current;
    try {
      const next = await fetchNextSession(practitionerId, departmentId);
      if (version === sessionRequest.current) { setSession(next); setSessionMissing(false); }
    } catch {
      if (version === sessionRequest.current) { setSession(null); setSessionMissing(true); }
    }
  }

  function clearDoctor() {
    sessionRequest.current++;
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
    if (!doctor || !patient || !session || issuing.current) return;
    issuing.current = true;
    setBusy(true);
    try {
      const ticket = await issueTicket({ patient_id: patient.id, practitioner_id: doctor.id,
        department_id: doctor.department_id ?? undefined, priority_reason: priority, payment_reference: receipt.trim() });
      toast.success(`${ticket.token} issued to ${ticket.patient_name} for ${ticket.doctor_name}, ${dayLabel(ticket.session_date)} about ${formatHospitalTime(ticket.approx_time)}.`, { duration: 7000 });
      setPatient(null); setPatientResults([]); setPatientQuery(""); setPatientSearchDone(false); setPriority(""); setReceipt("");
      setSlipTicketId(ticket.id);
      await Promise.all([loadSession(doctor.id, doctor.department_id), reload()]);
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : "Could not issue the ticket");
      await Promise.allSettled([loadSession(doctor.id, doctor.department_id), reload()]);
    } finally { issuing.current = false; setBusy(false); }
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
      if (doctor) await loadSession(doctor.id, doctor.department_id);
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not cancel"); }
    finally { setBusy(false); }
  }

  const today = kathmanduToday();

  return <div className="page-stack">
    <PageHeader eyebrow="Patient care · Queue" title="Walk-in tickets" description="Give walk-in patients a token for the doctor's next walk-in session, then check them in, cancel or reprint." />
    {discoveryState === "loading" && <p role="status">Loading walk-in sessions…</p>}
    {discoveryState === "denied" && <FeedbackMessage kind="error">You do not have access to walk-in discovery.</FeedbackMessage>}
    {discoveryState === "error" && <FeedbackMessage kind="error">Could not load walk-in sessions. Please try again.</FeedbackMessage>}
    {discoveryState === "ready" && !departments.length && (configuredDepartments === 0
      ? <EmptyState title="No configured departments" description="No active departments are configured in your authorized scope." />
      : <EmptyState title="No eligible walk-in sessions" description="No sessions currently have tickets available in your authorized scope." />)}

    {canIssue && <form className="card walkin-issue" onSubmit={(event) => void issue(event)}>
      <h2>Issue a walk-in ticket</h2>
      <div className="walkin-issue-grid">
        <label>Department<select value={departmentCode} onChange={(event) => { setDepartmentCode(event.target.value); clearDoctor(); }}>
          <option value="">All departments</option>
          {departments.map((item) => <option key={item.id} value={item.code}>{item.name}</option>)}
        </select></label>
        <label>Doctor<select value={doctor ? `${doctor.id}:${doctor.department_id}` : ""}
          disabled={discoveryState !== "ready" || !visibleDoctors.length}
          onChange={(event) => void chooseDoctor(visibleDoctors.find(item => `${item.id}:${item.department_id}` === event.target.value) ?? null)}>
          <option value="">{visibleDoctors.length ? "Select an available doctor" : "No available doctors"}</option>
          {visibleDoctors.map(item => <option key={`${item.id}:${item.department_id}`} value={`${item.id}:${item.department_id}`}>
            {item.name} · {[item.specialty, item.department_name].filter(Boolean).join(" · ")}
          </option>)}
        </select><span className="field-help">Choose a department to narrow the doctors with available walk-in sessions.</span></label>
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

    <section className="card appointment-list walkin-ticket-list">
      <div className="list-heading">
        <div><p className="page-eyebrow">Walk-in queue</p><h2>Tickets</h2></div>
        <div className="list-tools walkin-list-tools">
          <label>Date<input type="date" value={listDate} onChange={(event) => setListDate(event.target.value || today)} /></label>
          <label>Doctor<select value={listDoctor} onChange={(event) => setListDoctor(event.target.value)}>
            <option value="">All doctors</option>{historyDoctors.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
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
            <td data-label="Token"><strong className="walkin-token">{ticket.token}</strong><span className="table-subtitle">{ticket.session_date}</span></td>
            <td data-label="Patient"><strong>{ticket.patient_name}</strong><span className="table-subtitle">{ticket.uhid}</span></td>
            <td data-label="Doctor">{ticket.doctor_name}<span className="table-subtitle">{ticket.department_name}</span></td>
            <td data-label="Room">{ticket.room || "—"}</td>
            <td data-label="Approx.">{formatHospitalTime(ticket.approx_time)}</td>
            <td data-label="Priority">{ticket.priority_reason || "—"}</td>
            <td data-label="Status"><span className={`walkin-status walkin-status-${ticket.status}`}><span aria-hidden="true"/>{STATUS_LABELS[ticket.status]}</span></td>
            <td data-label="Actions"><DropdownMenu.Root>
              <DropdownMenu.Trigger asChild><button type="button" className="walkin-menu-trigger" aria-label={`Actions for ${ticket.token}`}><MoreHorizontal size={20}/></button></DropdownMenu.Trigger>
              <DropdownMenu.Portal><DropdownMenu.Content className="walkin-action-menu" align="end" sideOffset={5}>
                <DropdownMenu.Label>Ticket actions</DropdownMenu.Label>
                {canIssue && ticket.status === "issued" && ticket.session_date === today &&
                  <DropdownMenu.Item disabled={busy} onSelect={() => void checkIn(ticket)}><CheckCircle2 size={16}/> Check in</DropdownMenu.Item>}
                {LIVE.includes(ticket.status) && <DropdownMenu.Item onSelect={() => setSlipTicketId(ticket.id)}><Printer size={16}/> Print ticket</DropdownMenu.Item>}
                {canIssue && LIVE.includes(ticket.status) && <DropdownMenu.Item className="danger" disabled={busy} onSelect={() => { setCancelTarget(ticket); setCancelReason(""); }}><XCircle size={16}/> Cancel ticket</DropdownMenu.Item>}
                {!LIVE.includes(ticket.status) && <DropdownMenu.Item disabled>No actions available</DropdownMenu.Item>}
              </DropdownMenu.Content></DropdownMenu.Portal>
            </DropdownMenu.Root></td>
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
