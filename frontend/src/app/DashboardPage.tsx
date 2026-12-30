import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import * as HoverCard from "@radix-ui/react-hover-card";
import * as Popover from "@radix-ui/react-popover";
import * as Select from "@radix-ui/react-select";
import { Activity, ArrowRight, ArrowUpRight, CalendarDays, Check, ChevronDown, Clock3, HeartPulse, Hospital, Menu, ShieldCheck, Stethoscope, Users, UserRoundPlus } from "lucide-react";
import { useAuth } from "../features/auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../features/auth/access";
import { fetchPatientDirectory } from "../features/patients/api";
import { fetchAppointmentPage, type Appointment } from "../features/scheduling/api";
import QueueDashboardPanel from "../features/queue/QueueDashboardPanel";
import DashboardFacilitySelector from "./DashboardFacilitySelector";
import { authorizationScope } from "../features/auth/access";
import { formatHospitalTime } from "../shared/formatting";
import { dashboardShortcuts, type WorkspaceShortcut } from "./workspaceAccess";
import HmsCommandDialog from "../shared/components/HmsCommandDialog";
import { cn } from "../shared/lib/utils";
import { routes } from "./routePaths";

function kathmanduToday() {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

function addDays(day: string, offset: number) {
  const date = new Date(`${day}T12:00:00+05:45`);
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toLocaleDateString("en-CA", { timeZone: "Asia/Kathmandu" });
}

function displayDay(day: string) {
  return new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Kathmandu", weekday: "long", month: "long", day: "numeric", year: "numeric" }).format(new Date(`${day}T12:00:00+05:45`));
}

function greeting() {
  const hour = Number(new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kathmandu", hour: "2-digit", hourCycle: "h23" }).format(new Date()));
  return hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening";
}

function shortDate(day: string) {
  return new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Kathmandu", month: "short", day: "numeric" }).format(new Date(`${day}T12:00:00+05:45`));
}

function statusTone(status: string) {
  if (status === "completed") return "done";
  if (status === "checked_in" || status === "in_consultation") return "arrived";
  if (status === "cancelled" || status === "no_show" || status === "expired") return "closed";
  return "booked";
}

function shortcutIcon(title: string) {
  if (title.toLowerCase().includes("patient")) return Users;
  if (title.toLowerCase().includes("doctor") || title.toLowerCase().includes("practitioner")) return Stethoscope;
  if (title.toLowerCase().includes("staff")) return UserRoundPlus;
  if (title.toLowerCase().includes("module")) return Menu;
  if (title.toLowerCase().includes("role") || title.toLowerCase().includes("access")) return ShieldCheck;
  if (title.toLowerCase().includes("appointment")) return CalendarDays;
  return ArrowUpRight;
}

function MetricCard({ label, value, hint, icon: Icon, tone, loading }: { label: string; value: number | null; hint: string; icon: typeof Activity; tone: string; loading: boolean }) {
  return <article className="hms-metric-card">
    <div className={`hms-metric-icon ${tone}`}><Icon size={19} strokeWidth={1.8}/></div>
    <div className="hms-metric-label">{label}<button type="button" className="hms-metric-help" aria-label={`${label}: ${hint}`} title={hint}>i</button></div>
    <div className="hms-metric-value" aria-live="polite">{loading ? <span className="hms-value-skeleton"/> : value === null ? "—" : value.toLocaleString()}</div>
    <p>{hint}</p>
  </article>;
}

function AccessChip({ facility, department, roles }: { facility: string; department?: string | null; roles: string[] }) {
  return <HoverCard.Root openDelay={250}>
    <HoverCard.Trigger asChild><button type="button" className="hms-facility-chip"><span><Hospital size={15}/></span><strong>{facility}</strong><ChevronDown size={14}/></button></HoverCard.Trigger>
    <HoverCard.Portal><HoverCard.Content className="hms-facility-hover" side="bottom" align="start" sideOffset={10}>
      <div className="hms-hover-title"><span className="hms-hover-icon"><ShieldCheck size={17}/></span><span><strong>Secure workspace</strong><small>Access is checked for each request.</small></span></div>
      <dl><div><dt>Facility</dt><dd>{facility}</dd></div>{department && <div><dt>Department</dt><dd>{department}</dd></div>}<div><dt>Assigned roles</dt><dd>{roles.length ? roles.join(", ") : "Staff account"}</dd></div></dl>
      <HoverCard.Arrow className="hms-hover-arrow"/>
    </HoverCard.Content></HoverCard.Portal>
  </HoverCard.Root>;
}

function DayPicker({ date, setDate, today }: { date: string; setDate: (value: string) => void; today: string }) {
  const preset = date === today ? "today" : date === addDays(today, 1) ? "tomorrow" : "custom";
  return <div className="hms-date-toolbar">
    <Select.Root value={preset} onValueChange={(value) => { if (value === "today") setDate(today); if (value === "tomorrow") setDate(addDays(today, 1)); }}>
      <Select.Trigger className="hms-date-select" aria-label="Select appointment date"><CalendarDays size={16}/><Select.Value/></Select.Trigger>
      <Select.Portal><Select.Content className="hms-select-content" position="popper" sideOffset={6}><Select.Viewport>
        <Select.Item className="hms-select-item" value="today"><Select.ItemText>Today</Select.ItemText><Select.ItemIndicator><Check size={14}/></Select.ItemIndicator></Select.Item>
        <Select.Item className="hms-select-item" value="tomorrow"><Select.ItemText>Tomorrow</Select.ItemText><Select.ItemIndicator><Check size={14}/></Select.ItemIndicator></Select.Item>
        {preset === "custom" && <Select.Item className="hms-select-item" value="custom"><Select.ItemText>{shortDate(date)}</Select.ItemText><Select.ItemIndicator><Check size={14}/></Select.ItemIndicator></Select.Item>}
      </Select.Viewport></Select.Content></Select.Portal>
    </Select.Root>
    <Popover.Root>
      <Popover.Trigger asChild><button type="button" className="hms-calendar-trigger" aria-label={`Change date, currently ${displayDay(date)}`}><span>{shortDate(date)}</span><ChevronDown size={14}/></button></Popover.Trigger>
      <Popover.Portal><Popover.Content className="hms-calendar-popover" side="bottom" align="end" sideOffset={8}><label htmlFor="dashboard-date">Choose a date</label><input id="dashboard-date" type="date" value={date} onChange={(event) => setDate(event.target.value)}/><p>Appointments and registrations for this facility.</p><Popover.Arrow className="hms-popover-arrow"/></Popover.Content></Popover.Portal>
    </Popover.Root>
  </div>;
}

export default function DashboardPage() {
  const { user, facility } = useAuth();
  const today = kathmanduToday();
  const [date, setDate] = useState(today);
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [appointmentBusy, setAppointmentBusy] = useState(false);
  const [appointmentError, setAppointmentError] = useState<string | null>(null);
  const [appointmentCounts, setAppointmentCounts] = useState<{ total: number; scheduled: number; arrived: number; completed: number } | null>(null);
  const [registrations, setRegistrations] = useState<number | null>(null);
  const [registrationBusy, setRegistrationBusy] = useState(false);
  const [registrationError, setRegistrationError] = useState<string | null>(null);
  const shortcuts = useMemo(() => dashboardShortcuts(user), [user]);
  const canReadAppointments = isModuleEnabled(user, "appointments") && hasPermission(user, "appointments.read");
  const canReadPatients = isModuleEnabled(user, "registration") && hasPermission(user, "registration.read");
  const department = user?.staff?.department;
  const facilityName = user?.facility ?? facility;
  const firstName = user?.staff?.full_name?.trim().split(/\s+/)[0] ?? user?.username ?? "there";
  const shortRoles = user?.roles.map((role) => role.role) ?? [];

  useEffect(() => {
    let current = true;
    const load = () => {
      if (canReadAppointments) {
        setAppointmentBusy(true); setAppointmentError(null);
        setAppointmentCounts(null);
        void Promise.all([
          fetchAppointmentPage({ date }),
          ...["held", "booked", "checked_in", "in_consultation", "completed"].map(status => fetchAppointmentPage({ date, status })),
        ]).then(([page, held, booked, checked, consultation, completed]) => {
          if (current) {
            setAppointments(page.results);
            setAppointmentCounts({ total: page.count, scheduled: held.count + booked.count,
              arrived: checked.count + consultation.count, completed: completed.count });
          }
        }).catch((error: Error) => { if (current) { setAppointments([]); setAppointmentCounts(null); setAppointmentError(error.message); } }).finally(() => { if (current) setAppointmentBusy(false); });
      } else { setAppointments([]); setAppointmentError(null); }
      if (canReadPatients) {
        setRegistrationBusy(true); setRegistrationError(null);
        void fetchPatientDirectory({ date_from: date, date_to: date, page: 1, page_size: 1 }).then((data) => { if (current) setRegistrations(data.count); }).catch((error: Error) => { if (current) { setRegistrations(null); setRegistrationError(error.message); } }).finally(() => { if (current) setRegistrationBusy(false); });
      } else { setRegistrations(null); setRegistrationError(null); }
    };
    void Promise.resolve().then(load);
    return () => { current = false; };
  }, [date, canReadAppointments, canReadPatients, user]);

  const counts = appointmentCounts;
  const nextAppointments = useMemo(() => appointments.filter((item) => !["cancelled", "expired", "rescheduled", "no_show"].includes(item.status)).slice(0, 6), [appointments]);

  if (!user) return null;
  return <div className="hms-dashboard w-full min-w-0">
    <section className="hms-dashboard-heading flex min-w-0 items-end justify-between gap-7">
      <div className="hms-dashboard-title-block"><div className="hms-dashboard-kicker"><span className="hms-kicker-dot"/>HOSPITAL WORKSPACE</div><h1>Good {greeting()}, {firstName}</h1><p>Your facility operations and permitted workspaces at a glance.</p><AccessChip facility={facilityName} department={department} roles={shortRoles}/></div>
      <div className="hms-dashboard-tools"><DashboardFacilitySelector/><HmsCommandDialog items={shortcuts}/><DayPicker date={date} setDate={value => { if (value) setDate(value); }} today={today}/></div>
    </section>

    <section className="hms-metric-grid grid gap-3" aria-label="Facility activity for selected date">
      {canReadAppointments && <>
        <MetricCard label="Appointments" value={appointmentError ? null : counts?.total ?? null} hint={appointmentError ? "Could not load appointment data." : `Appointments · ${displayDay(date)}`} icon={CalendarDays} tone="blue" loading={appointmentBusy}/>
        <MetricCard label="Scheduled" value={appointmentError ? null : counts?.scheduled ?? null} hint="Held or booked for this date." icon={Clock3} tone="violet" loading={appointmentBusy}/>
        <MetricCard label="Arrived" value={appointmentError ? null : counts?.arrived ?? null} hint="Checked in or in consultation." icon={Activity} tone="teal" loading={appointmentBusy}/>
        <MetricCard label="Completed" value={appointmentError ? null : counts?.completed ?? null} hint="Consultations completed this date." icon={Check} tone="green" loading={appointmentBusy}/>
      </>}
      {canReadPatients && <MetricCard label="New registrations" value={registrationError ? null : registrations} hint={registrationError ? "Could not load registration data." : `Patients registered on ${displayDay(date)}.`} icon={UserRoundPlus} tone="amber" loading={registrationBusy}/>}
      {!canReadAppointments && !canReadPatients && <article className="hms-metric-access-note"><span><HeartPulse size={20}/></span><div><strong>Your workspace is ready</strong><p>Choose one of your authorized workspaces below. Operational summaries appear when the related facility permission is enabled.</p></div></article>}
    </section>
    {(appointmentError || registrationError) && <div className="hms-dashboard-warning" role="status"><ShieldCheck size={16}/><span>{appointmentError && <>Appointment summary could not be loaded. </>}{registrationError && <>Registration summary could not be loaded. </>}You can retry from the relevant workspace.</span></div>}

    <QueueDashboardPanel key={authorizationScope(user)} date={date}/>
    <div className="hms-dashboard-grid grid min-w-0 gap-4">
      {canReadAppointments && <section className="hms-panel hms-appointments-panel">
        <div className="hms-panel-heading"><div><span className="hms-panel-kicker">{facilityName} · SCHEDULE</span><h2>Appointments</h2><p>{displayDay(date)} · Nepal time</p></div><Link to={routes.appointments} className="hms-panel-link">Open schedule <ArrowRight size={15}/></Link></div>
        {appointmentBusy ? <div className="hms-dashboard-loading"><span className="hms-spinner"/>Loading the facility schedule…</div> : appointmentError ? <div className="hms-dashboard-inline-error">Schedule summary is temporarily unavailable.</div> : nextAppointments.length === 0 ? <div className="hms-dashboard-empty"><span><CalendarDays size={19}/></span><strong>No appointments for this date</strong><p>When the facility schedule has appointments, they will appear here.</p><Link to={routes.appointments}>Go to appointments <ArrowRight size={14}/></Link></div> : <div className="hms-today-list">{nextAppointments.map((item) => <article className="hms-today-row" key={item.id}><div className="hms-time-block"><strong>{formatHospitalTime(item.start_at)}</strong><small>{item.appointment_date}</small></div><span className="hms-row-divider"/><div className="hms-appointment-person"><span className="hms-person-avatar">{item.patient_name.slice(0, 1).toUpperCase()}</span><span><strong>{item.patient_name}</strong><small>{item.patient_uhid} · {item.practitioner_name}</small></span></div><div className="hms-appointment-department"><strong>{item.department_name}</strong><small>{formatHospitalTime(item.end_at)}</small></div><span className={cn("hms-status-pill", statusTone(item.status))}>{item.status.replaceAll("_", " ")}</span></article>)}</div>}
        {!appointmentBusy && !appointmentError && (counts?.total ?? 0) > 6 && <Link className="hms-list-footer" to={routes.appointments}>View all {counts?.total} appointments <ArrowRight size={14}/></Link>}
      </section>}

      <section className="hms-panel hms-shortcuts-panel">
        <div className="hms-panel-heading"><div><span className="hms-panel-kicker">YOUR ACCESS</span><h2>Quick access</h2><p>Tools enabled for your account and facility.</p></div><span className="hms-access-count">{shortcuts.length}</span></div>
        {shortcuts.length ? <div className="hms-shortcut-list">{shortcuts.map((shortcut: WorkspaceShortcut) => { const Icon = shortcutIcon(shortcut.title); return <Link to={shortcut.to} className="hms-shortcut-row" key={shortcut.to}><span className="hms-shortcut-icon"><Icon size={17} strokeWidth={1.8}/></span><span><strong>{shortcut.title}</strong><small>{shortcut.description}</small></span><ArrowUpRight size={15} className="hms-shortcut-arrow"/></Link>; })}</div> : <div className="hms-dashboard-empty"><span><ShieldCheck size={19}/></span><strong>No workspace access assigned</strong><p>Ask your hospital administrator to review your role, permissions, and enabled modules.</p></div>}
        {user.is_superuser && <div className="hms-system-note"><Hospital size={15}/><span>System administration is available from the sidebar.</span></div>}
      </section>
    </div>

    <section className="hms-footer-note"><ShieldCheck size={17}/><span><strong>Patient information stays within your authorized facility workflows.</strong><small>Appointments and registration counts above come from the current facility APIs. No sample analytics are shown.</small></span></section>
  </div>;
}
