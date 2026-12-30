import { bookingKey, clearBookingKey } from "../../shared/api/bookingIntent";
import { ApiError } from "../../shared/api/session";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import * as Dialog from "@radix-ui/react-dialog";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { ArrowLeft, CalendarPlus, MoreHorizontal } from "lucide-react";
import { toast } from "sonner";
import {
  bookAppointment, cancelAppointment, checkInAppointment, completeAppointment,
  fetchAppointment, fetchAppointmentPage, fetchAppointmentFilterOptions, fetchFreeSlotRange, fetchSchedulingDepartments, markNoShow,
  rescheduleAppointment, searchPractitioners, startConsultation,
  type Appointment, type FreeSlot, type PractitionerChoice, type SchedulingDepartment,
} from "./api";
import { appointmentActions } from "./appointmentPresentation";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { searchPatients, type PatientSearchResult } from "../patients/api";
import { Button, ConfirmDialog, DataTable, EmptyState, PageHeader, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { routes } from "../../app/routePaths";
import { findEncounter } from "../emr/api";

function nepalDate(value: Date | string = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(new Date(value));
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

function addDays(date: string, days: number) {
  const value = new Date(`${date}T12:00:00Z`);
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

function dayLabel(date: string) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kathmandu", weekday: "long", day: "numeric", month: "long", year: "numeric",
  }).format(new Date(`${date}T12:00:00+05:45`));
}

const statuses = ["held", "booked", "checked_in", "in_consultation", "completed", "cancelled", "no_show", "expired", "rescheduled"];
const label = (value: string) => value.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
const errorMessage = (reason: unknown) => reason instanceof Error ? reason.message : "Something went wrong. Please try again.";

export default function AppointmentManagementPage({ mode = "list" }: { mode?: "list" | "book" }) {
  const { user, facility } = useAuth();
  return <AppointmentWorkspace key={`${user?.username}:${facility}:${mode}`} mode={mode}/>;
}

function AppointmentWorkspace({ mode }: { mode: "list" | "book" }) {
  const { user, facility } = useAuth();
  const navigate = useNavigate();
  const bookingScope = JSON.stringify(["staff", user?.username, facility]);
  const [params] = useSearchParams();
  const rescheduleId = params.get("reschedule");
  const validReschedule = !rescheduleId || /^\d+$/.test(rescheduleId);
  const canBook = hasPermission(user, "appointments.write");
  const canTreat = hasPermission(user, "emr.write");
  const canOpenVisit = isModuleEnabled(user, "emr") && hasPermission(user, "emr.read");
  const canSearchPatients = hasPermission(user, "registration.read") && isModuleEnabled(user, "registration");
  const [departments, setDepartments] = useState<SchedulingDepartment[]>([]);
  const [doctors, setDoctors] = useState<PractitionerChoice[]>([]);
  const [historyDoctors, setHistoryDoctors] = useState<{ id: number; name: string; department_id: number }[]>([]);
  const appliedFilters = useRef({ date: "", department: "", doctor: "", status: "", patient: "" });
  const listVersion = useRef(0);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const intent = useRef<{ payload: string; key: string; data: { patient_id: string; slot_id: number; channel: "counter" } } | null>(null);
  const [uncertain, setUncertain] = useState(false);
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [filters, setFilters] = useState({ date: "", department: "", doctor: "", status: "", patient: "" });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [detail, setDetail] = useState<Appointment | null>(null);
  const [cancelTarget, setCancelTarget] = useState<Appointment | null>(null);
  const [reason, setReason] = useState("");
  const [cancelError, setCancelError] = useState("");
  const [doctor, setDoctor] = useState("");
  const [department, setDepartment] = useState("");
  const [doctorQuery, setDoctorQuery] = useState("");
  const [doctorMatches, setDoctorMatches] = useState<{ key: string; rows: PractitionerChoice[] } | null>(null);
  const [date, setDate] = useState(nepalDate);
  const [slots, setSlots] = useState<FreeSlot[]>([]);
  const [slotRevision, setSlotRevision] = useState(0);
  const mutationInFlight = useRef(false);
  const [slotLoading, setSlotLoading] = useState(false);
  const [slotError, setSlotError] = useState("");
  const [slotId, setSlotId] = useState("");
  const [target, setTarget] = useState<Appointment | null>(null);
  const [patientQuery, setPatientQuery] = useState("");
  const [patients, setPatients] = useState<PatientSearchResult[]>([]);
  const [patient, setPatient] = useState<PatientSearchResult | null>(null);
  const [searched, setSearched] = useState(false);
  const [patientPage, setPatientPage] = useState(1);
  const [patientCount, setPatientCount] = useState(0);

  useEffect(() => {
    let active = true;
    const load = mode === "list"
      ? fetchAppointmentFilterOptions().then(({ departments, practitioners }) => {
          if (active) { setDepartments(departments); setHistoryDoctors(practitioners); }
        })
      : Promise.all([fetchSchedulingDepartments(), searchPractitioners()]).then(([deps, docs]) => {
          if (active) { setDepartments(deps); setDoctors(docs); }
        });
    void load.catch((err: unknown) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [mode]);

  useEffect(() => {
    if (mode !== "list") return;
    let active = true;
    const version = ++listVersion.current;
    const f = appliedFilters.current;
    void fetchAppointmentPage({ page, date: f.date, department_code: f.department,
      practitioner_id: f.doctor, status: f.status, patient_q: f.patient }).then((result) => {
      if (active && version === listVersion.current) { setAppointments(result.results); setTotal(result.count); setHasNext(Boolean(result.next)); setError(""); }
    }).catch((err: unknown) => { if (active && version === listVersion.current) setError(errorMessage(err)); })
      .finally(() => { if (active && version === listVersion.current) { setLoading(false); setBusy(false); } });
    return () => { active = false; };
  }, [mode, page]);

  useEffect(() => {
    if (mode !== "book" || (!doctorQuery.trim() && !department)) return;
    let active = true;
    const key = `${department}|${doctorQuery}`;
    const code = departments.find((item) => String(item.id) === department)?.code ?? "";
    const timer = window.setTimeout(() => {
      void searchPractitioners(doctorQuery, code).then((rows) => {
        if (active) setDoctorMatches({ key, rows });
      }).catch((err: unknown) => { if (active) toast.error(errorMessage(err)); });
    }, 200);
    return () => { active = false; window.clearTimeout(timer); };
  }, [mode, doctorQuery, department, departments]);

  useEffect(() => {
    if (mode !== "book" || !rescheduleId || !validReschedule) return;
    let active = true;
    void fetchAppointment(Number(rescheduleId)).then((item) => {
      if (!active) return;
      if (item.status !== "booked") { setError("This appointment can no longer be rescheduled."); return; }
      setTarget(item); setSlotLoading(true); setDoctor(String(item.practitioner_id));
      setDate(item.appointment_date < nepalDate() ? nepalDate() : item.appointment_date);
    }).catch((err: unknown) => { if (active) setError(errorMessage(err)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [mode, rescheduleId, validReschedule]);

  useEffect(() => {
    if (mode !== "book" || !doctor || !date) return;
    let active = true;
    void fetchFreeSlotRange(Number(doctor), date).then((items) => {
      if (active) setSlots(items);
    }).catch((err: unknown) => { if (active) setSlotError(errorMessage(err)); })
      .finally(() => { if (active) setSlotLoading(false); });
    return () => { active = false; };
  }, [mode, doctor, date, slotRevision]);

  const groups = useMemo(() => {
    const grouped = new Map<string, FreeSlot[]>();
    for (const slot of slots) {
      if (department && slot.department_id !== Number(department)) continue;
      if (target && (slot.practitioner_id !== target.practitioner_id || slot.department_name !== target.department_name)) continue;
      const day = nepalDate(slot.start_at);
      grouped.set(day, [...(grouped.get(day) ?? []), slot]);
    }
    return [...grouped.entries()];
  }, [slots, target, department]);
  const selectedSlot = slots.find((slot) => String(slot.id) === slotId);
  const matchKey = `${department}|${doctorQuery}`;
  const visibleDoctors = (doctorMatches?.key === matchKey ? doctorMatches.rows : doctors).filter((item) =>
    (!department || item.department_id === Number(department)) &&
    (!doctorQuery || `${item.name} ${item.specialty}`.toLowerCase().includes(doctorQuery.toLowerCase()))
  ).filter((item, index, rows) => rows.findIndex(row => row.id === item.id) === index);

  function resetSlots() {
    setSlots([]); setSlotId(""); setSlotError(""); setSlotLoading(true);
  }
  function clearUncertainIntent() {
    setUncertain(false); intent.current = null;
  }
  async function reload(next = filters, targetPage = page) {
    appliedFilters.current = next;
    const version = ++listVersion.current;
    setBusy(true); setError("");
    try {
      const result = await fetchAppointmentPage({ page: targetPage,
        date: next.date, department_code: next.department, practitioner_id: next.doctor,
        status: next.status, patient_q: next.patient,
      });
      if (version === listVersion.current) { setAppointments(result.results); setTotal(result.count); setHasNext(Boolean(result.next)); }
    } catch (err) { if (version === listVersion.current) setError(errorMessage(err)); }
    finally { if (version === listVersion.current) setBusy(false); }
  }

    /** Open the visit record (EMR) that check-in opened for this appointment. */
  async function openVisit(appointmentId: number) {
    try {
      const encounter = await findEncounter({ appointment: appointmentId });
      if (encounter) navigate(routes.visit.replace(":encounterId", String(encounter.id)));
      else toast.error("No visit record for this appointment yet.");
    } catch (err) { toast.error(errorMessage(err)); }
  }

  async function action(fn: (id: number) => Promise<Appointment>, item: Appointment, message: string) {
    if (mutationInFlight.current) return;
    mutationInFlight.current = true;
    setBusy(true);
    try { await fn(item.id); toast.success(message); await reload(); }
    catch (err) { toast.error(errorMessage(err)); }
    finally { mutationInFlight.current = false; setBusy(false); }
  }
  async function cancel() {
    if (!cancelTarget || mutationInFlight.current) return;
    if (!reason.trim()) {
      setCancelError("Please enter a brief reason for cancelling.");
      return;
    }
    setCancelError("");
    mutationInFlight.current = true;
    setBusy(true);
    try {
      await cancelAppointment(cancelTarget.id, reason.trim()); setCancelTarget(null); setReason("");
      toast.success("Appointment cancelled."); await reload();
    } catch (err) { toast.error(errorMessage(err)); }
    finally { mutationInFlight.current = false; setBusy(false); }
  }
  async function findPatients(page = 1) {
    setBusy(true); setPatient(null); setSearched(false);
    try { const result = await searchPatients(patientQuery.trim(), page); setPatients(result.results); setPatientPage(result.page); setPatientCount(result.count); setSearched(true); }
    catch (err) { toast.error(errorMessage(err)); }
    finally { setBusy(false); }
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!selectedSlot || (!target && !patient) || mutationInFlight.current) return;
    mutationInFlight.current = true;
    setUncertain(false);
    setBusy(true);
    try {
      if (target) await rescheduleAppointment(target.id, selectedSlot.id);
      else if (patient) {
        const data = { patient_id: patient.id, slot_id: selectedSlot.id, channel: "counter" as const };
        const payload = JSON.stringify(data);
        if (intent.current?.payload !== payload) intent.current = { payload, key: await bookingKey(bookingScope, data), data };
        await bookAppointment(data, intent.current.key);
        await clearBookingKey(bookingScope, data);
        intent.current = null;
      }
      toast.success(target ? "Appointment rescheduled." : "Appointment booked.");
      navigate(routes.appointments);
    } catch (err) {
      if (!target && intent.current) setUncertain(!(err instanceof ApiError) || err.status >= 500);
      toast.error(errorMessage(err)); resetSlots();
      // Refresh availability without replaying the mutation.
      setSlotRevision(value => value + 1);
    } finally { mutationInFlight.current = false; setBusy(false); }
  }

  if (mode === "book") return <div className="page-stack appointment-workflow">
    <Link className="appointment-back" to={routes.appointments}><ArrowLeft size={16}/> Back to appointments</Link>
    <PageHeader eyebrow="Patient care · Scheduling" title={rescheduleId ? "Reschedule appointment" : "Book an appointment"} description="Choose a doctor to see available times in Nepal time." />
    {!validReschedule && <FeedbackMessage kind="error">Invalid appointment reference.</FeedbackMessage>}
    {uncertain && <div className="card" role="status">
      <p>We couldn’t confirm whether your booking went through. Check or retry the same request without creating a duplicate.</p>
      <Button variant="secondary" disabled={busy} onClick={() => void retryBooking()}>Check / retry same booking</Button>
    </div>}
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    {(!rescheduleId || target) && <>
      <section className="card appointment-doctor-picker">
        <h2>1. Choose a doctor</h2>
        <div className="appointment-picker-fields">
          <label>Department<select disabled={Boolean(rescheduleId) || busy} value={department} onChange={(event) => {
            clearUncertainIntent(); setDepartment(event.target.value); setDoctor(""); setDoctorQuery(""); setSlots([]); setSlotId(""); setSlotLoading(false);
          }}><option value="">All departments</option>{departments.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
          <label>Search doctors<TextInput disabled={Boolean(rescheduleId) || busy} type="search" placeholder="Name or specialty" value={doctorQuery} onChange={(event) => setDoctorQuery(event.target.value)} /></label>
          <label>Doctor<select disabled={Boolean(rescheduleId) || busy} value={doctor} onChange={(event) => { clearUncertainIntent(); resetSlots(); setDoctor(event.target.value); setSlotLoading(Boolean(event.target.value)); }}>
            <option value="">Select a doctor</option>
            {doctor && !visibleDoctors.some((item) => String(item.id) === doctor) && <option value={doctor}>{target?.practitioner_name ?? doctors.find((item) => String(item.id) === doctor)?.name ?? "Selected doctor"}</option>}
            {visibleDoctors.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.specialty || item.department_name || "Doctor"}</option>)}
          </select></label>
        </div>
      </section>
      {doctor && <section className="card slot-picker">
        <div className="slot-picker-heading"><div><p className="page-eyebrow">Live availability</p><h2>2. Choose a time</h2><p>Open slots for the next 14 days from the selected date.</p></div></div>
        <div className="availability-controls">
          <label>Start date<input type="date" min={nepalDate()} value={date} onChange={(event) => {
            if (!event.target.value) return;
            clearUncertainIntent(); resetSlots(); setDate(event.target.value < nepalDate() ? nepalDate() : event.target.value);
          }}/></label>
          <Button type="button" variant="secondary" disabled={date <= nepalDate()} onClick={() => { clearUncertainIntent(); resetSlots(); setDate(addDays(date, -14) < nepalDate() ? nepalDate() : addDays(date, -14)); }}>Previous</Button>
          <Button type="button" variant="secondary" onClick={() => { clearUncertainIntent(); resetSlots(); setDate(addDays(date, 14)); }}>Next 14 days</Button>
        </div>
        {slotLoading ? <p role="status">Loading available times…</p> : slotError ? <FeedbackMessage kind="error">{slotError}</FeedbackMessage> : !groups.length
          ? <EmptyState title="No open times in this period" description="Try the next 14 days or choose another doctor." />
          : groups.map(([day, rows]) => <fieldset className="slot-period" key={day}><legend>{dayLabel(day)}</legend>
            <div className="slot-options">{rows.map((slot) => <button key={slot.id} type="button" className={`slot-option ${slotId === String(slot.id) ? "selected" : ""}`} aria-pressed={slotId === String(slot.id)} onClick={() => { clearUncertainIntent(); setSlotId(String(slot.id)); }}>
              <strong>{formatHospitalTime(slot.start_at)}</strong><span>Until {formatHospitalTime(slot.end_at)}</span>
            </button>)}</div></fieldset>)}
      </section>}
      {selectedSlot && <form className="card booking-confirmation" onSubmit={(event) => void submit(event)}>
        <div><p className="page-eyebrow">Review booking</p><h2>{target ? "Confirm new time" : "3. Find the patient"}</h2>
          <p>{selectedSlot.practitioner_name} · {formatHospitalDateTime(selectedSlot.start_at)} · {facility}</p></div>
        {!target && (!canSearchPatients ? <FeedbackMessage kind="error">Patient search permission is required to book.</FeedbackMessage> : <>
          <label>Patient name, UHID or phone<TextInput value={patientQuery} onKeyDown={(event) => {
            if (event.key === "Enter") { event.preventDefault(); if (!busy && patientQuery.trim().length >= 2) void findPatients(); }
          }} onChange={(event) => {
            setPatientQuery(event.target.value); setPatient(null); setPatients([]); setSearched(false);
          }} placeholder="Search patient"/></label>
          <Button type="button" variant="secondary" disabled={busy || patientQuery.trim().length < 2} onClick={() => void findPatients()}>{busy ? "Searching…" : "Search patients"}</Button>
          <div className="patient-choice-list">{patients.map((item) => <button key={item.id} type="button" className={`patient-choice ${patient?.id === item.id ? "selected" : ""}`} aria-pressed={patient?.id === item.id} onClick={() => setPatient(item)}>
            <strong>{item.name}</strong><span>{item.uhid} · {item.sex}</span></button>)}</div>
          {searched && patientCount > 20 && <div className="pagination-controls">
            <Button type="button" variant="secondary" disabled={busy || patientPage <= 1} onClick={() => void findPatients(patientPage - 1)}>Previous</Button>
            <span>Page {patientPage} · {patientCount} matches</span>
            <Button type="button" variant="secondary" disabled={busy || patientPage * 20 >= patientCount} onClick={() => void findPatients(patientPage + 1)}>Next</Button>
          </div>}
          {searched && !patients.length && <p>No matching patients found.</p>}
        </>)}
        {patient && !target && <p>Selected patient · {patient.name} · {patient.uhid}</p>}
        <Button disabled={busy || (!target && (!canSearchPatients || !patient))}>{busy ? "Saving…" : target ? "Confirm reschedule" : "Confirm booking"}</Button>
      </form>}
    </>}
    {rescheduleId && validReschedule && !target && !error && <p role="status">Loading appointment…</p>}
  </div>;

  async function retryBooking() {
    const pending = intent.current;
    if (!pending || mutationInFlight.current) return;
    mutationInFlight.current = true; setBusy(true);
    try {
      await bookAppointment(pending.data, pending.key);
      await clearBookingKey(bookingScope, pending.data);
      intent.current = null; setUncertain(false);
      toast.success("Appointment booked."); navigate(routes.appointments);
    } catch (err) {
      if (err instanceof ApiError && err.status < 500) setUncertain(false);
      toast.error(errorMessage(err));
    } finally { mutationInFlight.current = false; setBusy(false); }
  }
  return <div className="page-stack">
    <PageHeader eyebrow="Patient care · Scheduling" title="Appointments" description="Review and manage appointments at your facility." />
    <div className="appointment-page-tools">
      {canBook && <Link className="appointment-primary-link" to={routes.appointmentBook}><CalendarPlus size={17}/> Find appointment time</Link>}
    </div>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    <section className="card appointment-list">
      <div className="appointment-list-header"><div><p className="page-eyebrow">Facility schedule</p><h2>Appointment list</h2><p>Recently created bookings appear first.</p></div></div>
      <form className="appointment-filters" onSubmit={(event) => { event.preventDefault(); if (page !== 1) { appliedFilters.current = filters; setPage(1); } else void reload(); }}>
        <label>Date<input type="date" value={filters.date} onChange={(event) => setFilters({ ...filters, date: event.target.value })}/></label>
        <label>Department<select value={filters.department} onChange={(event) => setFilters({ ...filters, department: event.target.value, doctor: "" })}>
          <option value="">All departments</option>{departments.map((item) => <option key={item.id} value={item.code}>{item.name}</option>)}</select></label>
        <label>Doctor<select value={filters.doctor} onChange={(event) => setFilters({ ...filters, doctor: event.target.value })}>
          <option value="">All doctors</option>{historyDoctors.filter(item => !filters.department ||
            departments.find(dep => dep.code === filters.department)?.id === item.department_id)
            .filter((item, index, rows) => rows.findIndex(row => row.id === item.id) === index)
            .map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>Status<select value={filters.status} onChange={(event) => setFilters({ ...filters, status: event.target.value })}>
          <option value="">All statuses</option>{statuses.map((item) => <option key={item} value={item}>{label(item)}</option>)}</select></label>
        <label>Patient<TextInput value={filters.patient} onChange={(event) => setFilters({ ...filters, patient: event.target.value })} placeholder="Name or UHID"/></label>
        <Button variant="secondary" disabled={busy}>Apply filters</Button>
        <Button type="button" variant="quiet" disabled={busy} onClick={() => {
          const clear = { date: "", department: "", doctor: "", status: "", patient: "" }; setFilters(clear); appliedFilters.current = clear;
          if (page !== 1) setPage(1); else void reload(clear, 1);
        }}>Clear</Button>
      </form>
      {loading ? <p className="appointment-list-note" role="status">Loading appointments…</p> : !appointments.length
        ? <EmptyState title="No appointments found" description="Change the filters or book an appointment." />
        : <DataTable><thead><tr><th scope="col">Date / time</th><th scope="col">Patient</th><th scope="col">Doctor</th><th scope="col">Department</th><th scope="col">Status</th><th scope="col">Channel</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{appointments.map((item) => {
            const actions = appointmentActions(item, canBook, canTreat);
            return <tr key={item.id}>
            <td data-label="Date / time"><strong>{item.appointment_date}</strong><span className="table-subtitle">{formatHospitalTime(item.start_at)} – {formatHospitalTime(item.end_at)}</span></td>
            <td data-label="Patient"><strong>{item.patient_name}</strong><span className="table-subtitle">{item.patient_uhid}</span></td>
            <td data-label="Doctor">{item.practitioner_name}</td><td data-label="Department">{item.department_name}</td>
            <td data-label="Status"><span className={`appointment-status status-${item.status}`}>{label(item.status)}</span></td><td data-label="Channel">{label(item.channel)}</td>
            <td data-label="Actions"><DropdownMenu.Root><DropdownMenu.Trigger asChild><button type="button" className="appointment-menu-trigger" aria-label={`Actions for ${item.patient_name}`}><MoreHorizontal size={20}/></button></DropdownMenu.Trigger>
              <DropdownMenu.Portal><DropdownMenu.Content className="appointment-menu" align="end" sideOffset={5}>
                <DropdownMenu.Item onSelect={() => setDetail(item)}>View details</DropdownMenu.Item>
                {actions.reschedule && <DropdownMenu.Item disabled={busy} onSelect={() => navigate(`${routes.appointmentBook}?reschedule=${item.id}`)}>Reschedule</DropdownMenu.Item>}
                {actions.cancel && <DropdownMenu.Item disabled={busy} className="danger" onSelect={() => { setCancelTarget(item); setReason(""); setCancelError(""); }}>Cancel appointment</DropdownMenu.Item>}
                {actions.checkIn && <DropdownMenu.Item disabled={busy} onSelect={() => void action(checkInAppointment, item, "Patient checked in.")}>Check in</DropdownMenu.Item>}
                {actions.checkIn && <DropdownMenu.Item disabled={busy || !actions.noShow} onSelect={() => void action(markNoShow, item, "Appointment marked no-show.")}>Mark no-show</DropdownMenu.Item>}
                {actions.start && <DropdownMenu.Item disabled={busy} onSelect={() => void action(startConsultation, item, "Consultation started.")}>Start consultation</DropdownMenu.Item>}
                {actions.complete && <DropdownMenu.Item disabled={busy} onSelect={() => void action(completeAppointment, item, "Consultation completed.")}>Complete consultation</DropdownMenu.Item>}
                {canOpenVisit && ["checked_in", "in_consultation", "completed"].includes(item.status) &&
                  <DropdownMenu.Item onSelect={() => void openVisit(item.id)}>Open visit record</DropdownMenu.Item>}
              </DropdownMenu.Content></DropdownMenu.Portal>
            </DropdownMenu.Root></td>
          </tr>; })}</tbody></DataTable>}
    </section>
    {mode === "list" && <div className="appointment-page-tools"><span>Page {page} · {total} appointments</span><Button variant="secondary" disabled={page <= 1 || busy} onClick={() => { setBusy(true); setError(""); setPage(p => p - 1); }}>Previous</Button><Button variant="secondary" disabled={!hasNext || busy} onClick={() => { setBusy(true); setError(""); setPage(p => p + 1); }}>Next</Button></div>}
    <Dialog.Root open={Boolean(detail)} onOpenChange={(next) => { if (!next) setDetail(null); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-backdrop" />
        <Dialog.Content className="dialog appointment-detail">
          <Dialog.Title asChild><h2 id="appointment-detail-title">Appointment details</h2></Dialog.Title>
          {detail && <>
            <Dialog.Description asChild><p>Reference #{detail.id}</p></Dialog.Description>
            <dl>{[["Patient", `${detail.patient_name} · ${detail.patient_uhid}`], ["Doctor", detail.practitioner_name], ["Department", detail.department_name],
              ["Date and time", `${formatHospitalDateTime(detail.start_at)} – ${formatHospitalTime(detail.end_at)}`], ["Facility", facility],
              ["Status", label(detail.status)], ["Channel", label(detail.channel)], ...(detail.cancel_reason ? [["Cancellation reason", detail.cancel_reason]] : [])]
              .map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
          </>}
          <div className="dialog-actions"><Button variant="secondary" type="button" onClick={() => setDetail(null)}>Close</Button></div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
    <ConfirmDialog open={Boolean(cancelTarget)} title="Cancel appointment" description="This frees up the appointment time so another patient can book it." confirmLabel={busy ? "Cancelling…" : "Cancel appointment"} confirmDisabled={busy} onCancel={() => { if (!busy) { setCancelTarget(null); setCancelError(""); } }} onConfirm={() => void cancel()}>
      <label className="dialog-field">Reason for cancellation *<TextInput maxLength={200} required value={reason} onChange={(event) => { setReason(event.target.value); if (cancelError) setCancelError(""); }} placeholder="Enter a brief reason"/></label>
      {cancelError && <FeedbackMessage kind="error">{cancelError}</FeedbackMessage>}
    </ConfirmDialog>
  </div>;
}
