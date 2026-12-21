import { useEffect, useMemo, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { bookAppointment, cancelAppointment, checkInAppointment, completeAppointment, confirmAppointment, fetchAppointments, fetchFreeSlots, fetchSchedulingDepartments, markNoShow, rescheduleAppointment, searchPractitioners, startConsultation, type Appointment, type FreeSlot, type PractitionerChoice, type SchedulingDepartment } from "./api";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { searchPatients, type PatientSearchResult } from "../patients/api";
import { Badge, Button, ConfirmDialog, DataTable, EmptyState, PageHeader, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";

function kathmanduToday() {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

function slotPeriod(value: string) {
  const hour = Number(new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kathmandu", hour: "2-digit", hourCycle: "h23" }).format(new Date(value)));
  return hour < 12 ? "Morning" : hour < 17 ? "Afternoon" : "Evening";
}

export default function AppointmentManagementPage() {
  const { user, facility } = useAuth();
  const canBook = hasPermission(user, "appointments.write");
  const canTreat = hasPermission(user, "emr.write");
  const canSearchPatients = hasPermission(user, "registration.read") && isModuleEnabled(user, "registration");
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [departments, setDepartments] = useState<SchedulingDepartment[]>([]);
  const [practitioners, setPractitioners] = useState<PractitionerChoice[]>([]);
  const [facilityPractitioners, setFacilityPractitioners] = useState<PractitionerChoice[]>([]);
  const [slots, setSlots] = useState<FreeSlot[]>([]);
  const [availabilitySearched, setAvailabilitySearched] = useState(false);
  const [practitionerId, setPractitionerId] = useState("");
  const [practitionerQuery, setPractitionerQuery] = useState("");
  const [departmentCode, setDepartmentCode] = useState("");
  const [date, setDate] = useState(kathmanduToday());
  const [listDate, setListDate] = useState("");
  const [listDepartment, setListDepartment] = useState("");
  const [listPractitioner, setListPractitioner] = useState("");
  const [listStatus, setListStatus] = useState("");
  const [listPatientQuery, setListPatientQuery] = useState("");
  const [patientId, setPatientId] = useState("");
  const [patientQuery, setPatientQuery] = useState("");
  const [patientResults, setPatientResults] = useState<PatientSearchResult[]>([]);
  const [patientPage, setPatientPage] = useState(1);
  const [patientCount, setPatientCount] = useState(0);
  const [patientSearchDone, setPatientSearchDone] = useState(false);
  const [selectedPatient, setSelectedPatient] = useState<PatientSearchResult | null>(null);
  const [slotId, setSlotId] = useState("");
  const [rescheduleTarget, setRescheduleTarget] = useState<number | null>(null);
  const [cancelTarget, setCancelTarget] = useState<Appointment | null>(null);
  const [detailTarget, setDetailTarget] = useState<Appointment | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [busy, setBusy] = useState(false);

  async function reload() {
    setAppointments(await fetchAppointments({
      date: listDate || undefined,
      department_code: listDepartment || undefined,
      practitioner_id: listPractitioner || undefined,
      status: listStatus || undefined,
      patient_q: listPatientQuery.trim() || undefined,
    }));
  }
  useEffect(() => {
    void Promise.all([fetchAppointments(), fetchSchedulingDepartments(), searchPractitioners()])
      .then(([items, departmentRows, practitionerRows]) => { setAppointments(items); setDepartments(departmentRows); setPractitioners(practitionerRows); setFacilityPractitioners(practitionerRows); })
      .catch((reason: Error) => toast.error(reason.message || "Could not load scheduling data"));
  }, []);
  useEffect(() => {
    if (!canBook) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void searchPractitioners(practitionerQuery, departmentCode)
        .then((rows) => { if (!cancelled) setPractitioners(rows); })
        .catch((reason: Error) => { if (!cancelled) toast.error(reason.message || "Could not search practitioners"); });
    }, 220);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [practitionerQuery, departmentCode, canBook]);

  const chosenPractitioner = practitioners.find((practitioner) => String(practitioner.id) === practitionerId);
  const chosenSlot = slots.find((slot) => String(slot.id) === slotId);
  const groupedSlots = useMemo(() => ["Morning", "Afternoon", "Evening"].map((period) => ({
    period,
    rows: slots.filter((slot) => slotPeriod(slot.start_at) === period),
  })).filter((group) => group.rows.length), [slots]);

  async function searchSlots(event: FormEvent) {
    event.preventDefault();
    if (!practitionerId || !date) return;
    setBusy(true); setSlotId(""); setSlots([]); setAvailabilitySearched(false);
    try {
      const available = await fetchFreeSlots(Number(practitionerId), date);
      setSlots(available); setAvailabilitySearched(true);
      if (!available.length) toast.info("No open slots on this date. Try another date or search for the next available day.");
    }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not load available times"); }
    finally { setBusy(false); }
  }
  async function findNextAvailability() {
    if (!practitionerId || !date) return;
    setBusy(true); setSlots([]); setSlotId(""); setAvailabilitySearched(false);
    const loadingToast = toast.loading("Checking the next 30 days for an open appointment time…");
    try {
      const start = new Date(`${date}T12:00:00+05:45`);
      for (let offset = 1; offset <= 30; offset += 1) {
        const next = new Date(start.getTime() + offset * 86400000);
        const nextDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).format(next);
        const available = await fetchFreeSlots(Number(practitionerId), nextDate);
        if (available.length) {
          setDate(nextDate); setSlots(available); setAvailabilitySearched(true);
          toast.dismiss(loadingToast);
          toast.success(`Found ${available.length} open ${available.length === 1 ? "time" : "times"} on ${nextDate}.`);
          return;
        }
      }
      setAvailabilitySearched(true);
      toast.dismiss(loadingToast);
      toast.info("No open slots were found in the next 30 days. Ask an administrator to review this practitioner's schedule.");
    } catch (reason) {
      toast.dismiss(loadingToast);
      toast.error(reason instanceof Error ? reason.message : "Could not find the next available day");
    } finally { setBusy(false); }
  }
  async function lookupPatients(page = patientPage) {
    setBusy(true); setSelectedPatient(null); setPatientId(""); setPatientSearchDone(false);
    try { const response = await searchPatients(patientQuery.trim(), page); setPatientPage(response.page); setPatientResults(response.results); setPatientCount(response.count); setPatientSearchDone(true); }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not search patients"); }
    finally { setBusy(false); }
  }
  async function book(event: FormEvent) {
    event.preventDefault();
    if (!patientId || !slotId || !chosenSlot || !chosenPractitioner) return;
    setBusy(true);
    try {
      const appointment = await bookAppointment({ patient_id: patientId, slot_id: Number(slotId), channel: "counter" });
      toast.success(`Appointment booked for ${appointment.patient_name} (${appointment.patient_uhid}) with ${appointment.practitioner_name} on ${formatHospitalDateTime(appointment.start_at)}. Reference: ${appointment.id}.`, { duration: 7000 });
      setSlots([]); setPatientId(""); setSlotId(""); setSelectedPatient(null); setPatientResults([]); setPatientQuery(""); setAvailabilitySearched(false); setPatientSearchDone(false);
      await reload();
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : "Could not book appointment. Search again for current availability.");
      setSlots([]); setSlotId("");
    } finally { setBusy(false); }
  }
  async function runAction(action: (id: number) => Promise<Appointment>, item: Appointment, success: string) {
    setBusy(true);
    try { await action(item.id); toast.success(success); await reload(); }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not update appointment"); }
    finally { setBusy(false); }
  }
  async function cancel() {
    if (!cancelTarget || !cancelReason.trim()) return;
    setBusy(true);
    try { await cancelAppointment(cancelTarget.id, cancelReason.trim()); toast.success("Appointment cancelled and its slot released."); setCancelTarget(null); setCancelReason(""); await reload(); }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not cancel appointment"); }
    finally { setBusy(false); }
  }
  async function reschedule(event: FormEvent) {
    event.preventDefault(); if (rescheduleTarget === null || !slotId) return;
    setBusy(true);
    try { const updated = await rescheduleAppointment(rescheduleTarget, Number(slotId)); toast.success(`Appointment moved to ${formatHospitalDateTime(updated.start_at)} with ${updated.practitioner_name}.`); setRescheduleTarget(null); setSlots([]); setSlotId(""); await reload(); }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not reschedule appointment"); setSlots([]); setSlotId(""); }
    finally { setBusy(false); }
  }
  function startReschedule(item: Appointment) {
    setRescheduleTarget(item.id); setPractitionerId(String(item.practitioner_id)); setPractitionerQuery(item.practitioner_name);
    setDepartmentCode(""); setDate(item.appointment_date); setSlots([]); setSlotId(""); window.scrollTo({ top: 0, behavior: "smooth" });
  }

  return <div className="page-stack">
    <PageHeader eyebrow="Patient care · Scheduling" title="Appointments" description="Find a practitioner, review live availability, and manage facility appointments." />
    {canBook && <>
      <form className="card appointment-search form-grid" onSubmit={(event) => void searchSlots(event)}>
        <h2 className="form-span">{rescheduleTarget === null ? "Find an appointment time" : "Choose a new appointment time"}</h2>
        <div className="appointment-search-department"><label>Department<select value={departmentCode} onChange={(event) => { setDepartmentCode(event.target.value); setPractitionerId(""); setSlots([]); setSlotId(""); setAvailabilitySearched(false); }}>
          <option value="">All departments</option>{departments.map((department) => <option key={department.id} value={department.code}>{department.name} ({department.practitioner_count})</option>)}
        </select></label><Button type="submit" disabled={busy || !practitionerId || !date}>{busy ? "Loading availability…" : "Show available times"}</Button></div>
        <label>Practitioner<input type="search" value={practitionerQuery} onChange={(event) => { setPractitionerQuery(event.target.value); setPractitionerId(""); setSlots([]); setSlotId(""); setAvailabilitySearched(false); }} placeholder="Search by name or specialty" autoComplete="off" aria-describedby="practitioner-help" />
          <span id="practitioner-help" className="field-help">Select a practitioner to see their schedule. Practitioner IDs are handled automatically.</span>
          {practitionerQuery.trim() && !practitionerId && <div className="practitioner-options" role="listbox" aria-label="Practitioner search results">
            {practitioners.length ? practitioners.map((practitioner) => <button type="button" role="option" aria-selected="false" key={practitioner.id} onClick={() => { setPractitionerId(String(practitioner.id)); setPractitionerQuery(practitioner.name); }}>
              <strong>{practitioner.name}</strong><span>{[practitioner.designation, practitioner.specialty, practitioner.department_name].filter(Boolean).join(" · ")}</span>
            </button>) : <p>No active practitioners match. Try another name or department.</p>}
          </div>}
        </label>
        <label>Date<input type="date" required min={kathmanduToday()} value={date} onChange={(event) => { setDate(event.target.value); setSlots([]); setSlotId(""); setAvailabilitySearched(false); }} /></label>
      </form>

      {slots.length === 0 && practitionerId && date && !availabilitySearched && !busy && <p className="availability-hint">Choose “Show available times” to check the live schedule for this practitioner.</p>}
      {slots.length === 0 && availabilitySearched && !busy && <div className="availability-empty"><EmptyState title="No available times" description="There are no open slots for this practitioner on that date." /><Button type="button" variant="secondary" onClick={() => void findNextAvailability()}>Find next available day</Button></div>}
      {slots.length > 0 && <section className="card slot-picker">
        <div className="slot-picker-heading"><div><p className="page-eyebrow">Live availability · {facility}</p><h2>{rescheduleTarget === null ? "Choose a time" : "Choose a replacement time"}</h2><p>{chosenPractitioner?.name ?? practitioners.find((item) => String(item.id) === practitionerId)?.name} · {date}</p></div><Badge tone="success">{slots.length} available</Badge></div>
        {groupedSlots.map((group) => <fieldset className="slot-period" key={group.period}><legend>{group.period}</legend><div className="slot-options">{group.rows.map((slot) => <button type="button" key={slot.id} className={`slot-option ${slotId === String(slot.id) ? "selected" : ""}`} aria-pressed={slotId === String(slot.id)} onClick={() => { setSlotId(String(slot.id)); setSelectedPatient(null); setPatientId(""); }}>
          <strong>{formatHospitalTime(slot.start_at)}</strong><span>until {formatHospitalTime(slot.end_at)}</span>
        </button>)}</div></fieldset>)}
        {rescheduleTarget !== null && <form className="slot-confirm-row" onSubmit={(event) => void reschedule(event)}><p>{chosenSlot ? `New time: ${formatHospitalDateTime(chosenSlot.start_at)}` : "Select a time to continue."}</p><Button disabled={busy || !slotId}>{busy ? "Updating…" : "Confirm reschedule"}</Button><Button variant="secondary" type="button" onClick={() => { setRescheduleTarget(null); setSlots([]); setSlotId(""); }}>Keep current appointment</Button></form>}
      </section>}

      {slots.length > 0 && slotId && rescheduleTarget === null && <form className="card booking-confirmation" onSubmit={(event) => void book(event)}>
        <div><p className="page-eyebrow">Booking · Step 2</p><h2>Find and confirm the patient</h2><p>Patient records are searched through your facility access. Restricted-record rules are applied by the server.</p></div>
        {!canSearchPatients ? <FeedbackMessage kind="error">Your account can book appointments but does not have patient-search permission. Ask an administrator to grant the required access.</FeedbackMessage> : <>
          <label>Search patient by UHID, name, or phone<TextInput value={patientQuery} onChange={(event) => { setPatientQuery(event.target.value); setPatientPage(1); setPatientSearchDone(false); setPatientResults([]); setSelectedPatient(null); setPatientId(""); }} placeholder="e.g. UHID, patient name, or phone" /></label>
          <Button type="button" variant="secondary" disabled={busy || patientQuery.trim().length < 2} onClick={() => void lookupPatients()}>{busy ? "Searching…" : "Search patients"}</Button>
          {patientResults.length > 0 && <div className="patient-choice-list" role="radiogroup" aria-label="Patient search results">{patientResults.map((patient) => <button className={`patient-choice ${patientId === patient.id ? "selected" : ""}`} type="button" role="radio" aria-checked={patientId === patient.id} key={patient.id} onClick={() => { setPatientId(patient.id); setSelectedPatient(patient); }}><strong>{patient.name}</strong><span>{patient.uhid} · {patient.sex} · {patient.status}</span></button>)}{patientCount > 20 && <div className="pagination-controls"><button type="button" disabled={busy || patientPage <= 1} onClick={() => void lookupPatients(patientPage - 1)}>Previous</button><span>Page {patientPage} · {patientCount} matches</span><button type="button" disabled={busy || patientPage * 20 >= patientCount} onClick={() => void lookupPatients(patientPage + 1)}>Next</button></div>}</div>}
          {patientSearchDone && patientResults.length === 0 && <p className="field-help">No matching patient found. Search by UHID, full name, or phone number.</p>}
          {selectedPatient && chosenSlot && <div className="booking-summary" aria-live="polite"><h3>Review before booking</h3><dl><div><dt>Patient</dt><dd>{selectedPatient.name} · {selectedPatient.uhid}</dd></div><div><dt>Practitioner</dt><dd>{chosenPractitioner?.name ?? chosenSlot.practitioner_name}</dd></div><div><dt>Department</dt><dd>{chosenPractitioner?.department_name ?? chosenSlot.department_name}</dd></div><div><dt>Date and time</dt><dd>{formatHospitalDateTime(chosenSlot.start_at)} – {formatHospitalTime(chosenSlot.end_at)}</dd></div><div><dt>Facility</dt><dd>{facility}</dd></div></dl><Button disabled={busy}>{busy ? "Booking…" : "Confirm and book appointment"}</Button></div>}
        </>}
      </form>}
    </>}

    <section className="card appointment-list"><div className="list-heading"><div><p className="page-eyebrow">Facility schedule</p><h2>Appointments</h2></div><div className="list-tools"><label>Date<input type="date" value={listDate} onChange={(event) => setListDate(event.target.value)} /></label><label>Department<select value={listDepartment} onChange={(event) => setListDepartment(event.target.value)}><option value="">All departments</option>{departments.map((item) => <option key={item.id} value={item.code}>{item.name}</option>)}</select></label><label>Practitioner<select value={listPractitioner} onChange={(event) => setListPractitioner(event.target.value)}><option value="">All practitioners</option>{facilityPractitioners.map((practitioner) => <option key={practitioner.id} value={practitioner.id}>{practitioner.name}</option>)}</select></label><label>Status<select value={listStatus} onChange={(event) => setListStatus(event.target.value)}><option value="">All statuses</option>{["held", "booked", "checked_in", "in_consultation", "completed", "cancelled", "expired", "rescheduled"].map((item) => <option key={item} value={item}>{item.replaceAll("_", " ")}</option>)}</select></label><label>Patient<TextInput value={listPatientQuery} onChange={(event) => setListPatientQuery(event.target.value)} placeholder="Name or UHID" /></label><Button variant="secondary" type="button" disabled={busy} onClick={() => { setBusy(true); void reload().catch((reason: Error) => toast.error(reason.message)).finally(() => setBusy(false)); }}>Apply filters</Button></div></div>
      {appointments.length === 0 ? <EmptyState title="No appointments found" description="Adjust your filters or refresh to check this facility’s schedule." /> : <DataTable><thead><tr><th>Date</th><th>Time</th><th>Patient</th><th>Practitioner</th><th>Department</th><th>Status</th><th>Channel</th><th>Actions</th></tr></thead><tbody>{appointments.map((item) => <tr key={item.id}><td>{item.appointment_date}</td><td>{formatHospitalTime(item.start_at)} – {formatHospitalTime(item.end_at)}</td><td><strong>{item.patient_name}</strong><span className="table-subtitle">{item.patient_uhid}</span></td><td>{item.practitioner_name}</td><td>{item.department_name}</td><td><Badge tone={item.status === "completed" ? "success" : item.status === "cancelled" || item.status === "no_show" ? "warning" : "info"}>{item.status.replaceAll("_", " ")}</Badge></td><td>{item.channel.replaceAll("_", " ")}</td><td><div className="row-actions"><Button variant="quiet" className="button-sm" onClick={() => setDetailTarget(item)}>View</Button>{canBook && item.status === "held" && <Button variant="quiet" className="button-sm" disabled={busy} onClick={() => void runAction(confirmAppointment, item, "Appointment confirmed.")}>Confirm</Button>}{canBook && ["held", "booked"].includes(item.status) && <><Button variant="quiet" className="button-sm" disabled={busy} onClick={() => { setCancelTarget(item); setCancelReason(""); }}>Cancel</Button><Button variant="quiet" className="button-sm" disabled={busy} onClick={() => startReschedule(item)}>Reschedule</Button></>}{canBook && item.status === "booked" && <><Button variant="quiet" className="button-sm" disabled={busy} onClick={() => void runAction(checkInAppointment, item, "Patient checked in.")}>Check in</Button><Button variant="quiet" className="button-sm" disabled={busy} onClick={() => void runAction(markNoShow, item, "Appointment marked no-show.")}>No-show</Button></>}{canTreat && item.status === "checked_in" && <Button variant="quiet" className="button-sm" disabled={busy} onClick={() => void runAction(startConsultation, item, "Consultation started.")}>Start consultation</Button>}{canTreat && item.status === "in_consultation" && <Button variant="quiet" className="button-sm" disabled={busy} onClick={() => void runAction(completeAppointment, item, "Consultation completed.")}>Complete</Button>}</div></td></tr>)}</tbody></DataTable>}</section>
    {detailTarget && <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setDetailTarget(null); }}><section className="dialog appointment-detail" role="dialog" aria-modal="true" aria-labelledby="appointment-detail-title"><h2 id="appointment-detail-title">Appointment details</h2><p>Reference {detailTarget.id}</p><dl><div><dt>Patient</dt><dd>{detailTarget.patient_name} · {detailTarget.patient_uhid}</dd></div><div><dt>Practitioner</dt><dd>{detailTarget.practitioner_name}</dd></div><div><dt>Department</dt><dd>{detailTarget.department_name}</dd></div><div><dt>Date and time</dt><dd>{formatHospitalDateTime(detailTarget.start_at)} – {formatHospitalTime(detailTarget.end_at)}</dd></div><div><dt>Facility</dt><dd>{facility}</dd></div><div><dt>Status</dt><dd>{detailTarget.status.replaceAll("_", " ")}</dd></div><div><dt>Booking channel</dt><dd>{detailTarget.channel.replaceAll("_", " ")}</dd></div>{detailTarget.cancel_reason && <div><dt>Cancellation reason</dt><dd>{detailTarget.cancel_reason}</dd></div>}</dl><Button variant="secondary" type="button" onClick={() => setDetailTarget(null)}>Close</Button></section></div>}
    <ConfirmDialog open={Boolean(cancelTarget)} title="Cancel appointment" description="This will cancel the appointment and release its time slot." confirmLabel={busy ? "Cancelling…" : "Cancel appointment"} onCancel={() => setCancelTarget(null)} onConfirm={() => void cancel()}><label className="dialog-field">Reason for cancellation<TextInput maxLength={200} required value={cancelReason} onChange={(event) => setCancelReason(event.target.value)} placeholder="Enter a brief reason" /></label></ConfirmDialog>
  </div>;
}
