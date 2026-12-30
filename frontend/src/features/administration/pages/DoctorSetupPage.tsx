import { matchesLifecycleFilter, scheduleLifecycleMenu } from "../../../shared/components/lifecyclePresentation";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { toast } from "sonner";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import * as Dialog from "@radix-ui/react-dialog";
import { CalendarPlus, Clock3, FileText, MoreHorizontal, UserRoundPlus } from "lucide-react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { routes } from "../../../app/routePaths";
import { useAuth } from "../../auth/AuthProvider";
import { Badge, Button, Card, PageHeader, TextInput } from "../../../shared/components/ui";
import { createClinicalSchedule, fetchClinicalSchedules, fetchClinicalDepartments, fetchDoctorSetup, registerPractitioner, type ClinicalSchedule, type DepartmentChoice, type DoctorSetup, type LifecycleTarget } from "../api";
import { LifecycleActionDialog } from "../components/LifecycleActionDialog";
import { ScheduleSlotDialog } from "../components/ScheduleSlotDialog";

const weekdays = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
function nepalToday() {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

function firstClinicDate(validFrom: string, weekday: number) {
  if (!validFrom) return "";
  const date = new Date(`${validFrom}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + ((weekday - date.getUTCDay() + 7) % 7));
  return date.toISOString().slice(0, 10);
}

function displayDate(value: string | null) {
  if (!value) return "Not generated yet";
  return new Intl.DateTimeFormat("en-NP", { timeZone: "Asia/Kathmandu", dateStyle: "medium" }).format(new Date(`${value}T12:00:00Z`));
}

function ActionMenu({ label, children, onOpen }: { label: string; children: ReactNode; onOpen?: (trigger: HTMLButtonElement | null) => void }) {
  const trigger = useRef<HTMLButtonElement>(null);
  return <DropdownMenu.Root onOpenChange={(open) => { if (open) onOpen?.(trigger.current); }}>
    <DropdownMenu.Trigger asChild><button ref={trigger} type="button" className="doctor-menu-trigger" aria-label={label}><MoreHorizontal size={20}/></button></DropdownMenu.Trigger>
    <DropdownMenu.Portal><DropdownMenu.Content className="doctor-action-menu" align="end" sideOffset={5}>
      <DropdownMenu.Label>Actions</DropdownMenu.Label>{children}
    </DropdownMenu.Content></DropdownMenu.Portal>
  </DropdownMenu.Root>;
}

export default function DoctorSetupPage({ scope = "facility" }: { scope?: "facility" | "self" }) {
  const isSelf = scope === "self";
  const { user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const { workflow } = useParams<{ workflow?: string }>();
  const isWorkflowPage = workflow === "registration" || workflow === "schedule";
  const requestedStaffCode = new URLSearchParams(location.search).get("staffCode");
  const [doctors, setDoctors] = useState<DoctorSetup[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [schedules, setSchedules] = useState<ClinicalSchedule[]>([]);
  const [departments, setDepartments] = useState<DepartmentChoice[]>([]);
  const [staffCode, setStaffCode] = useState("");
  const [council, setCouncil] = useState("NMC");
  const [registrationNo, setRegistrationNo] = useState("");
  const [specialty, setSpecialty] = useState("");
  const [validUntil, setValidUntil] = useState("");
  const [scheduleStaffCode, setScheduleStaffCode] = useState("");
  const [departmentCode, setDepartmentCode] = useState("");
  const [weekday, setWeekday] = useState("1");
  const [startTime, setStartTime] = useState("09:00");
  const [endTime, setEndTime] = useState("12:00");
  const [slotMinutes, setSlotMinutes] = useState("30");
  const [validFrom, setValidFrom] = useState(nepalToday());
  // Walk-in queue: a session is either timed appointment slots or a walk-in token queue.
  const [sessionType, setSessionType] = useState<"appointment" | "walk_in">("appointment");
  const [room, setRoom] = useState("");
  const [cutoffMinutes, setCutoffMinutes] = useState("30");
  const [busy, setBusy] = useState(false);
  const [sessionDoctor, setSessionDoctor] = useState("");
  const [sessionDetail, setSessionDetail] = useState<ClinicalSchedule | null>(null);
  const [lifecycleTarget, setLifecycleTarget] = useState<LifecycleTarget | null>(null);
  const [slotSchedule, setSlotSchedule] = useState<number | null>(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const visibleSchedules = schedules.filter(schedule => (!sessionDoctor || schedule.staff_code === sessionDoctor)
    && (matchesLifecycleFilter(schedule.is_active, statusFilter)));
  const sessionReturnFocus = useRef<HTMLButtonElement | null>(null);
  const scheduleDoctors = useMemo(() => doctors.filter((doctor) => doctor.practitioner_id && doctor.setup_state !== "registration_expired"), [doctors]);

  const load = useCallback(async () => {
    setLoadError("");
    const [doctorRows, scheduleRows, departmentRows] = await Promise.all([
      fetchDoctorSetup(isSelf ? "self" : "facility"), fetchClinicalSchedules(isSelf ? "self" : "facility"), fetchClinicalDepartments(isSelf ? "self" : "facility"),
    ]);
    setDoctors(doctorRows); setSchedules(scheduleRows); setDepartments(departmentRows); setLoaded(true);
    const requestedDoctor = doctorRows.find((row) => row.staff_code === requestedStaffCode);
    setStaffCode((current) => requestedDoctor?.setup_state === "registration_required" ? requestedDoctor.staff_code : doctorRows.some((row) => row.staff_code === current && row.setup_state === "registration_required") ? current : doctorRows.find((row) => row.setup_state === "registration_required")?.staff_code ?? "");
    const scheduleDoctor = (requestedDoctor?.practitioner_id && requestedDoctor.setup_state !== "registration_expired" ? requestedDoctor : null)
      ?? (isSelf || (workflow !== "schedule" && !requestedStaffCode) ? doctorRows.find((row) => row.practitioner_id && row.setup_state !== "registration_expired") : null);
    setScheduleStaffCode(scheduleDoctor?.staff_code ?? "");
    setDepartmentCode(departmentRows.find(d => d.code === scheduleDoctor?.department_code)?.code ?? (departmentRows.length === 1 ? departmentRows[0].code : ""));
  }, [isSelf, requestedStaffCode, workflow]);
  useEffect(() => { void Promise.resolve().then(load).catch((reason: Error) => { setLoadError(reason.message); toast.error(reason.message); }); }, [load]);

  async function savePractitioner(event: FormEvent) {
    event.preventDefault(); setBusy(true);
    try {
      const doctor = await registerPractitioner({ staff_code: isSelf ? undefined : staffCode, council, registration_no: registrationNo.trim(), specialty: specialty.trim(), valid_until: validUntil || null }, isSelf ? "self" : "facility");
      toast.success(`Clinical registration saved for ${doctor.full_name} on the existing staff record.`);
      setRegistrationNo(""); setSpecialty(""); setValidUntil(""); navigate(isSelf ? routes.myClinicalSetup : routes.doctors, { replace: true });
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not save practitioner registration"); }
    finally { setBusy(false); }
  }

  async function saveSchedule(event: FormEvent) {
    event.preventDefault(); setBusy(true);
    try {
      const result = await createClinicalSchedule({ staff_code: isSelf ? undefined : scheduleStaffCode, department_code: departmentCode, weekday: Number(weekday), start_time: startTime, end_time: endTime, slot_minutes: Number(slotMinutes), valid_from: validFrom, session_type: sessionType, room: room.trim(), walk_in_cutoff_minutes: Number(cutoffMinutes) }, isSelf ? "self" : "facility");
      toast.success(result.session_type === "walk_in"
        ? `${result.weekday_name} walk-in session saved for ${result.practitioner_name}: ${result.walk_in_capacity} tokens per session.`
        : `${result.weekday_name} schedule saved for ${result.practitioner_name}. ${result.slots_created} new slots generated.`, { duration: 6000 });
      navigate(isSelf ? routes.myClinicalSetup : routes.doctors, { replace: true });
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not save weekly schedule"); }
    finally { setBusy(false); }
  }

  const selectedScheduleDoctor = scheduleDoctors.find((doctor) => doctor.staff_code === scheduleStaffCode);
  const isWalkIn = sessionType === "walk_in";
  const sessionLength = (() => { const [sh, sm] = startTime.split(":").map(Number); const [eh, em] = endTime.split(":").map(Number); return (eh * 60 + em) - (sh * 60 + sm); })();
  const walkInCapacity = Math.max(0, Math.floor((sessionLength - Number(cutoffMinutes)) / Number(slotMinutes)));
  const candidateEndDate = new Date(`${validFrom || nepalToday()}T12:00:00Z`);
  candidateEndDate.setUTCDate(candidateEndDate.getUTCDate() + 30);
  const candidateEnd = candidateEndDate.toISOString().slice(0, 10);
  const conflictingSchedule = schedules.find((schedule) => schedule.is_active
    && schedule.staff_code === scheduleStaffCode
    && schedule.weekday === Number(weekday)
    && schedule.valid_from <= candidateEnd
    && (!schedule.valid_to || schedule.valid_to >= validFrom)
    && startTime < schedule.end_time
    && schedule.start_time < endTime);
  const isSameSchedule = Boolean(conflictingSchedule
    && conflictingSchedule.department_code === departmentCode
    && conflictingSchedule.start_time === startTime
    && conflictingSchedule.end_time === endTime
    && conflictingSchedule.slot_minutes === Number(slotMinutes)
    && conflictingSchedule.valid_from === validFrom
    && !conflictingSchedule.valid_to);
  const needingRegistration = doctors.filter((doctor) => doctor.setup_state === "registration_required");
  function openDoctorAction(doctor: DoctorSetup, action: "registration" | "schedule" | "sessions") {
    if (action === "registration") {
      navigate(`${(isSelf ? routes.myClinicalSetupWorkflow : routes.doctorSetupWorkflow).replace(":workflow", "registration")}?staffCode=${encodeURIComponent(doctor.staff_code)}`);
    } else if (action === "schedule") {
      navigate(`${(isSelf ? routes.myClinicalSetupWorkflow : routes.doctorSetupWorkflow).replace(":workflow", "schedule")}?staffCode=${encodeURIComponent(doctor.staff_code)}`);
    } else {
      setSessionDoctor(doctor.staff_code);
      window.setTimeout(() => document.getElementById("clinical-saved-sessions")?.scrollIntoView({ behavior: "smooth", block: "start" }), 0);
    }
  }
  function openWorkflow(action: "registration" | "schedule", staffCode?: string) {
    const path = (isSelf ? routes.myClinicalSetupWorkflow : routes.doctorSetupWorkflow).replace(":workflow", action);
    navigate(staffCode ? `${path}?staffCode=${encodeURIComponent(staffCode)}` : path);
  }
  useEffect(() => {
    if (isWorkflowPage) window.scrollTo({ top: 0, behavior: "smooth" });
  }, [isWorkflowPage, workflow]);
  return <div className="page-stack clinical-setup-page">
    <PageHeader
      eyebrow={isWorkflowPage ? `${isSelf ? "My clinical profile" : "Doctor setup"} · ${workflow === "registration" ? "Registration" : "Clinic hours"}` : isSelf ? "My clinical profile" : "Administration · Clinical setup"}
      title={isWorkflowPage ? workflow === "registration" ? "Professional registration" : "Weekly clinic hours" : isSelf ? "Set up your practitioner profile" : "Make a doctor available for appointments"}
      description={isWorkflowPage ? workflow === "registration" ? "Enter professional registration details for the selected staff member. This form updates their existing clinical profile." : "Set the weekday, clinic hours, appointment length and effective date. The system generates bookable slots for the next 30 days." : isSelf ? "Complete your professional details and weekly clinic hours. You can edit only your own practitioner setup." : "A Doctor role gives system access. Complete clinical registration and clinic hours on that same staff record to make the person bookable."}
    />
    {isWorkflowPage && <Link className="button button-secondary doctor-workflow-back" to={isSelf ? routes.myClinicalSetup : routes.doctors}><span aria-hidden="true">←</span> Back to doctor setup</Link>}
    {workflow && !isWorkflowPage && <Card><h2>Setup page not found</h2><p className="lead">Choose registration or clinic hours from Doctor Setup.</p><Link className="button button-secondary" to={isSelf ? routes.myClinicalSetup : routes.doctors}>Back to Doctor Setup</Link></Card>}
    {!loaded && (loadError ? <Card><p role="alert">{loadError}</p><Button type="button" variant="secondary" onClick={() => void load().catch((reason: Error) => { setLoadError(reason.message); toast.error(reason.message); })}>Retry</Button></Card> : <Card><p className="loading-state" role="status">Loading doctor setup…</p></Card>)}

    {!isWorkflowPage && !workflow && (isSelf ? <Card className="clinical-setup-explainer"><h2>Your setup stays linked to your staff account</h2><p>Use your verified professional registration details, then set the clinic days and hours when appointments should be offered. Your facility and department come from your staff profile.</p></Card> : <Card className="clinical-setup-explainer"><h2>Three steps, one staff record</h2><ol><li><strong>Assign Doctor role</strong><span>In Staff assignments, give the staff member the Doctor role and select their department.</span></li><li><strong>Add practitioner registration</strong><span>Record the relevant council and registration number for that same staff member.</span></li><li><strong>Set weekly clinic hours</strong><span>Choose a department, weekday, session times and slot length. The system generates upcoming appointment slots.</span></li></ol><p>The role is for permissions; practitioner registration is clinical identity. No duplicate staff account is created here.</p></Card>)}

    {!isWorkflowPage && loaded && doctors.length === 0 && <Card><h2>No staff with an active Doctor role</h2><p className="lead">First create or select a staff account and assign the Doctor role for this facility.</p><Link className="button button-primary" to={routes.staff}>Open staff assignments</Link></Card>}

    {!isWorkflowPage && doctors.length > 0 && <Card className="doctor-readiness-card">
      <div className="clinical-card-heading doctor-readiness-heading">
        <div><h2>{isSelf ? "Your appointment readiness" : "Doctor readiness at this facility"}</h2>
          <p className="lead">{isSelf ? `Signed in as ${user?.staff?.full_name ?? user?.username}; this page is limited to your staff record.` : "Review registration and clinic availability for each doctor."}</p></div>
        <div className="doctor-readiness-heading-actions">
          {!isSelf && <Link to={routes.staff}>Manage staff roles</Link>}
          <Button type="button" onClick={() => openWorkflow("schedule", isSelf ? scheduleStaffCode : undefined)} disabled={scheduleDoctors.length === 0}><CalendarPlus size={15}/> {isSelf ? "Add my clinic session" : "Add clinic session"}</Button>
        </div>
      </div>
      <div className="table-wrap doctor-readiness-table-wrap"><table className="data-table doctor-readiness-table">
        <thead><tr><th>Doctor</th><th>Department</th><th>Registration</th><th>Clinic sessions</th><th>Future slots</th><th><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{doctors.map((doctor) => {
          const canSchedule = Boolean(doctor.practitioner_id && doctor.setup_state !== "registration_expired");
          return <tr key={doctor.staff_code}>
            <td><strong>{doctor.full_name}</strong><small>{doctor.staff_code} · {doctor.designation || "Doctor"}</small></td>
            <td>{doctor.department_name || "Department not set"}</td>
            <td><Badge tone={doctor.setup_state === "registration_required" || doctor.setup_state === "registration_expired" ? "warning" : "success"}>{doctor.setup_state === "registration_required" ? "Not registered" : doctor.setup_state === "registration_expired" ? "Expired" : doctor.council || "Registered"}</Badge>
              {doctor.valid_until && <small>Valid through {displayDate(doctor.valid_until)}</small>}</td>
            <td><strong>{doctor.active_schedule_count}</strong><small>{doctor.active_schedule_count === 1 ? "active weekly rule" : "active weekly rules"}</small></td>
            <td><strong>{doctor.upcoming_slot_count}</strong><small>{doctor.upcoming_slot_count === 1 ? "available appointment" : "available appointments"}</small></td>
            <td><ActionMenu label={`Actions for ${doctor.full_name}`}>
              {doctor.setup_state === "registration_required" && <DropdownMenu.Item onSelect={() => openDoctorAction(doctor, "registration")}><UserRoundPlus size={15}/> Add registration</DropdownMenu.Item>}
              {canSchedule && <DropdownMenu.Item onSelect={() => openDoctorAction(doctor, "schedule")}><CalendarPlus size={15}/> {doctor.setup_state === "schedule_required" ? "Set clinic hours" : "Add clinic session"}</DropdownMenu.Item>}
              <DropdownMenu.Item onSelect={() => openDoctorAction(doctor, "sessions")}><Clock3 size={15}/> View sessions</DropdownMenu.Item>
              {doctor.setup_state === "registration_expired" && <DropdownMenu.Label>Registration expired</DropdownMenu.Label>}
            </ActionMenu></td>
          </tr>;
        })}</tbody>
      </table></div>
    </Card>}




    {workflow === "registration" && needingRegistration.length > 0 && <Card className="clinical-form-card clinical-workflow-card"><div className="clinical-section-title"><span>Registration</span><div><h2>{isSelf ? "Add your professional registration" : "Register a doctor"}</h2><p>{isSelf ? "Enter the professional council details that match your current verified registration." : "Save verified council details on the existing staff record. This does not create another login."}</p></div></div><form className="clinical-setup-form" onSubmit={(event) => void savePractitioner(event)}>{isSelf ? <label>Your staff account<TextInput value={`${needingRegistration[0]?.full_name ?? ""} · ${needingRegistration[0]?.staff_code ?? ""}`} disabled /></label> : <label>Doctor on staff<select required value={staffCode} onChange={(event) => setStaffCode(event.target.value)}><option value="">Select Doctor-role staff</option>{needingRegistration.map((doctor) => <option key={doctor.staff_code} value={doctor.staff_code}>{doctor.full_name} · {doctor.staff_code}</option>)}</select></label>}<label>Professional council<select required value={council} onChange={(event) => setCouncil(event.target.value)}>{(isSelf ? [["NMC", "Nepal Medical Council (NMC)"]] : [["NMC", "Nepal Medical Council (NMC)"], ["NNC", "Nepal Nursing Council (NNC)"], ["NHPC", "Nepal Health Professional Council (NHPC)"], ["NPC", "Nepal Pharmacy Council (NPC)"]]).map(([code, name]) => <option key={code} value={code}>{name}</option>)}</select></label><label>Registration number<TextInput required maxLength={50} value={registrationNo} onChange={(event) => setRegistrationNo(event.target.value)} placeholder="Enter verified council number" /></label><label>Specialty<TextInput maxLength={100} value={specialty} onChange={(event) => setSpecialty(event.target.value)} placeholder="e.g. Cardiology" /></label><label>Registration valid until (optional)<TextInput type="date" min={nepalToday()} value={validUntil} onChange={(event) => setValidUntil(event.target.value)} /></label><div className="clinical-form-submit"><Button type="submit" disabled={busy || !staffCode}>{busy ? "Saving…" : "Save registration"}</Button></div></form></Card>}
    {loaded && workflow === "registration" && needingRegistration.length === 0 && <Card><h2>Registration is already complete</h2><p className="lead">There are no staff accounts waiting for professional registration.</p><Link className="button button-secondary" to={isSelf ? routes.myClinicalSetup : routes.doctors}>Back to Doctor Setup</Link></Card>}

    {workflow === "schedule" && scheduleDoctors.length > 0 && <Card className="clinical-form-card clinical-workflow-card"><div className="clinical-section-title"><span>Clinic hours</span><div><h2>{isSelf ? "Set your weekly clinic hours" : "Add weekly clinic hours"}</h2><p>Each saved rule creates slots on its selected weekday for the next 30 days. A future start date can make the first bookable date later.</p></div></div>{conflictingSchedule && <p className="schedule-conflict-note" role="status">{isSameSchedule ? `This ${conflictingSchedule.weekday_name} session is already saved (${conflictingSchedule.start_time}–${conflictingSchedule.end_time}). It has ${conflictingSchedule.upcoming_slot_count} free upcoming slots.` : `This overlaps an existing ${conflictingSchedule.weekday_name} session (${conflictingSchedule.start_time}–${conflictingSchedule.end_time}, from ${displayDate(conflictingSchedule.valid_from)}). Change the time, weekday, or start date before saving.`}</p>}<form className="clinical-setup-form" onSubmit={(event) => void saveSchedule(event)}>{isSelf ? <label>Your practitioner account<TextInput value={`${selectedScheduleDoctor?.full_name ?? user?.staff?.full_name ?? ""} · ${scheduleStaffCode}`} disabled /></label> : <label>Practitioner<select required value={scheduleStaffCode} onChange={(event) => { const code = event.target.value; setScheduleStaffCode(code); setDepartmentCode(departments.find(d => d.code === scheduleDoctors.find(doctor => doctor.staff_code === code)?.department_code)?.code ?? ""); }}><option value="">Select a practitioner</option>{scheduleDoctors.map((doctor) => <option key={doctor.staff_code} value={doctor.staff_code}>{doctor.full_name} · {doctor.staff_code}</option>)}</select></label>}<label>Clinic department (required)<select required value={departmentCode} onChange={(event) => setDepartmentCode(event.target.value)} disabled={busy}><option value="">Choose a department</option>{departments.map((department) => <option key={department.code} value={department.code}>{department.name} · {department.code}</option>)}</select><small>{"Choose an active department where the practitioner has a Doctor assignment. The server verifies eligibility."}</small></label><label>Session type<select value={sessionType} onChange={(event) => setSessionType(event.target.value as "appointment" | "walk_in")}><option value="appointment">Appointments (timed slots, online and desk)</option><option value="walk_in">Walk-in (token queue, no booked times)</option></select><small>{isWalkIn ? "Walk-in patients get tokens W-001, W-002 … at the desk. Must not overlap this doctor's appointment sessions." : "Creates bookable time slots for the portal and the appointment desk."}</small></label><label>Room (optional)<TextInput maxLength={40} value={room} onChange={(event) => setRoom(event.target.value)} placeholder="e.g. Room 3" /></label><label>Weekday<select value={weekday} onChange={(event) => setWeekday(event.target.value)}>{weekdays.map((day, index) => <option value={index} key={day}>{day}</option>)}</select></label><label>Session starts<TextInput required type="time" value={startTime} onChange={(event) => setStartTime(event.target.value)} /></label><label>Session ends<TextInput required type="time" value={endTime} onChange={(event) => setEndTime(event.target.value)} /></label><label>{isWalkIn ? "Minutes per patient" : "Appointment length"}<select value={slotMinutes} onChange={(event) => setSlotMinutes(event.target.value)}>{[10, 15, 20, 30, 45, 60].map((minutes) => <option key={minutes} value={minutes}>{minutes} minutes</option>)}</select></label>{isWalkIn && <label>Stop new tokens before the end<select value={cutoffMinutes} onChange={(event) => setCutoffMinutes(event.target.value)}>{[0, 15, 30, 45, 60].map((minutes) => <option key={minutes} value={minutes}>{minutes} minutes before</option>)}</select><small>{walkInCapacity > 0 ? `${walkInCapacity} tokens per session: (${sessionLength} − ${cutoffMinutes}) ÷ ${slotMinutes} minutes.` : "No token fits: make the session longer or the cut-off shorter."}</small></label>}<label>Weekly rule starts on<TextInput required type="date" min={nepalToday()} value={validFrom} onChange={(event) => setValidFrom(event.target.value)} /><small>Effective date: {displayDate(validFrom)}. First {weekdays[Number(weekday)]} session: {displayDate(firstClinicDate(validFrom, Number(weekday)))}.</small></label><div className="clinical-form-submit"><Button type="submit" disabled={busy || !scheduleStaffCode || !departmentCode || Boolean(conflictingSchedule) || (isWalkIn && walkInCapacity < 1)}>{conflictingSchedule ? (isSameSchedule ? "Schedule already saved" : "Resolve schedule overlap") : busy ? (isWalkIn ? "Saving…" : "Generating slots…") : isWalkIn ? "Save walk-in session" : "Save weekly schedule"}</Button></div></form></Card>}
    {loaded && workflow === "schedule" && scheduleDoctors.length === 0 && <Card><h2>Complete professional registration first</h2><p className="lead">A clinic schedule can be added after this staff member has an active practitioner registration.</p><Link className="button button-secondary" to={isSelf ? routes.myClinicalSetup : routes.doctors}>Back to Doctor Setup</Link></Card>}

    {!isWorkflowPage && <Card id="clinical-saved-sessions" className="clinical-schedules-card">
      <div className="clinical-card-heading"><div><h2>{isSelf ? "Your saved clinic sessions" : "Saved clinic schedules"}</h2>
        <p className="lead">Review weekly hours and the next available appointment.</p></div>
        {sessionDoctor && <Button variant="secondary" type="button" onClick={() => setSessionDoctor("")}>Show all sessions</Button>}
      </div>
      {sessionDoctor && <p className="doctor-session-filter">Showing sessions for {doctors.find((doctor) => doctor.staff_code === sessionDoctor)?.full_name ?? sessionDoctor}</p>}
      <label>Schedule status <select value={statusFilter} onChange={event => setStatusFilter(event.target.value)}>
        <option value="all">All</option><option value="active">Active</option><option value="inactive">Inactive</option>
      </select></label>
      {visibleSchedules.length ? <div className="table-wrap">
        <table className="data-table clinical-schedule-table"><thead><tr>{!isSelf && <th>Practitioner</th>}<th>Department</th><th>Weekly clinic hours</th><th>Rule effective</th><th>Next bookable slot</th><th>Free slots ahead</th><th><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{visibleSchedules.map((schedule) => <tr key={schedule.id}>
            {!isSelf && <td><strong>{schedule.practitioner_name}</strong><small>{schedule.staff_code}</small></td>}
            <td>{schedule.department_name}</td><td><strong>{schedule.weekday_name}</strong> {schedule.session_type === "walk_in" && <Badge tone="info">Walk-in</Badge>}<small>{schedule.start_time}–{schedule.end_time} · {schedule.session_type === "walk_in" ? `${schedule.slot_minutes} min per patient · ${schedule.walk_in_capacity} tokens` : `${schedule.slot_minutes} minutes`}{schedule.room ? ` · ${schedule.room}` : ""} · {schedule.is_active ? "Active" : "Inactive"}</small></td>
            <td><strong>{displayDate(schedule.valid_from)}</strong>{schedule.valid_to && <small>Through {displayDate(schedule.valid_to)}</small>}</td>
            <td>{schedule.session_type === "walk_in" ? "Walk-in tokens (no slots)" : schedule.next_slot_date ? <><strong>{displayDate(schedule.next_slot_date)}</strong><small>{schedule.next_slot_time} Nepal time</small></> : "No free future slot"}</td>
            <td><strong>{schedule.session_type === "walk_in" ? "-" : schedule.upcoming_slot_count}</strong></td>
            <td><ActionMenu label={`Session actions for ${schedule.practitioner_name}, ${schedule.weekday_name} ${schedule.start_time}`} onOpen={(trigger) => { sessionReturnFocus.current = trigger; }}>
              <DropdownMenu.Item onSelect={() => window.setTimeout(() => setSessionDetail(schedule), 0)}><FileText size={15}/> View session details</DropdownMenu.Item>
              <DropdownMenu.Item onSelect={() => window.setTimeout(() => setSlotSchedule(schedule.id), 0)}><Clock3 size={15}/> View generated slots</DropdownMenu.Item>
              {scheduleLifecycleMenu("schedule", schedule.lifecycle_actions).map(action => <DropdownMenu.Item key={action} onSelect={() => window.setTimeout(() => setLifecycleTarget({
                kind: "schedule", id: schedule.id, action, label: `${schedule.practitioner_name} · ${schedule.weekday_name}`
              }), 0)}>{action === "deactivate" ? "Deactivate…" : "Restore…"}</DropdownMenu.Item>)}
              {scheduleDoctors.some((doctor) => doctor.staff_code === schedule.staff_code) && <DropdownMenu.Item onSelect={() => openWorkflow("schedule", schedule.staff_code)}><CalendarPlus size={15}/> Add another session</DropdownMenu.Item>}
            </ActionMenu></td>
          </tr>)}</tbody>
        </table>
      </div> : <p className="hint">No clinic sessions found{sessionDoctor ? " for this doctor" : " for this facility"}.</p>}
    </Card>}
    {slotSchedule !== null && <ScheduleSlotDialog scheduleId={slotSchedule} onClose={() => { setSlotSchedule(null); void load().catch((error: Error) => toast.error(error.message)); }}/>}
    {lifecycleTarget && <LifecycleActionDialog target={lifecycleTarget} onClose={() => setLifecycleTarget(null)} onComplete={load}/>}
    <Dialog.Root open={Boolean(sessionDetail)} onOpenChange={(open) => { if (!open) setSessionDetail(null); }}>
      <Dialog.Portal><Dialog.Overlay className="doctor-dialog-overlay"/>
        <Dialog.Content className="doctor-session-dialog" onCloseAutoFocus={(event) => {
          event.preventDefault(); sessionReturnFocus.current?.focus();
        }}>
          <Dialog.Title>Clinic session details</Dialog.Title>
          <Dialog.Description>Weekly schedule information in Nepal time.</Dialog.Description>
          {sessionDetail && <dl>
            {[["Doctor", sessionDetail.practitioner_name], ["Department", sessionDetail.department_name],
              ["Weekly hours", `${sessionDetail.weekday_name} · ${sessionDetail.start_time}–${sessionDetail.end_time}`],
              ["Session type", sessionDetail.session_type === "walk_in" ? `Walk-in · ${sessionDetail.walk_in_capacity} tokens, no new tokens in the last ${sessionDetail.walk_in_cutoff_minutes} minutes` : "Appointments (timed slots)"],
              ["Room", sessionDetail.room || "Not set"],
              [sessionDetail.session_type === "walk_in" ? "Minutes per patient" : "Appointment length", `${sessionDetail.slot_minutes} minutes`],
              ["Effective from", displayDate(sessionDetail.valid_from)],
              ["Effective until", sessionDetail.valid_to ? displayDate(sessionDetail.valid_to) : "No end date"],
              ["Status", sessionDetail.is_active ? "Active" : "Inactive"],
              ["Free slots ahead", String(sessionDetail.upcoming_slot_count)]].map(([label, value]) =>
                <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
          </dl>}
          <Dialog.Close asChild><Button variant="secondary" type="button">Close</Button></Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  </div>;
}