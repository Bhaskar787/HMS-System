import "./home.css";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../features/auth/AuthProvider";
import { authorizationScope, canOpenEmergency, canOpenInpatients, canUseQueue, hasPermission, isModuleEnabled } from "../features/auth/access";
import { fetchPatientDirectory } from "../features/patients/api";
import { fetchAppointmentPage, type Appointment } from "../features/scheduling/api";
import { appointmentStatusLabel } from "../features/scheduling/appointmentPresentation";
import QueueDashboardPanel from "../features/queue/QueueDashboardPanel";
import { LoadingState } from "../shared/components/ui";
import { formatHospitalTime } from "../shared/formatting";
import DashboardFacilitySelector from "./DashboardFacilitySelector";
import { BedsNow, EmergencyNow } from "./HomeCarePanels";
import { homeActions } from "./workspaceAccess";
import { routes } from "./routePaths";

const TIME_ZONE = "Asia/Kathmandu";
const ACTIVE = ["held", "booked", "checked_in", "in_consultation"] as const;
const SHOWN = 6;

function kathmanduToday() {
  return new Date().toLocaleDateString("en-CA", { timeZone: TIME_ZONE });
}
function displayDay(day: string) {
  return new Intl.DateTimeFormat("en-GB", { timeZone: TIME_ZONE, weekday: "long", day: "numeric", month: "long" }).format(new Date(`${day}T12:00:00+05:45`));
}
function greeting() {
  const hour = Number(new Intl.DateTimeFormat("en-GB", { timeZone: TIME_ZONE, hour: "2-digit", hourCycle: "h23" }).format(new Date()));
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

type Schedule = { next: Appointment[]; active: number; arrived: number; completed: number };

/** Each status arrives in time order, so the earliest rows of every status are always on its first page. */
async function loadSchedule(date: string): Promise<Schedule> {
  const [completed, ...active] = await Promise.all(["completed", ...ACTIVE].map(status => fetchAppointmentPage({ date, status, order: "time" })));
  const [, , arrived, consulting] = active;
  return {
    next: active.flatMap(page => page.results).sort((a, b) => a.start_at.localeCompare(b.start_at)).slice(0, SHOWN),
    active: active.reduce((sum, page) => sum + page.count, 0),
    arrived: arrived.count + consulting.count, completed: completed.count,
  };
}

function AppointmentsPanel({ date, today, ownName }: { date: string; today: string; ownName?: string }) {
  const [revision, setRevision] = useState(0);
  const key = `${date}:${revision}`;
  const [result, setResult] = useState<{ key: string; data?: Schedule; error?: boolean } | null>(null);
  useEffect(() => {
    let current = true;
    loadSchedule(date).then(data => { if (current) setResult({ key, data }); })
      .catch(() => { if (current) setResult({ key, error: true }); });
    return () => { current = false; };
  }, [date, key]);
  const data = result?.key === key ? result.data : undefined;
  const failed = result?.key === key && result.error;
  return <section className="home-panel" aria-labelledby="home-appointments">
    <header><h2 id="home-appointments">{date === today ? "Next appointments" : "Appointments"}</h2><Link to={date === today ? routes.appointments : `${routes.appointments}?date=${date}`}>See all</Link></header>
    {failed ? <p className="home-note" role="alert">Appointments could not be loaded.{" "}
        <button type="button" className="home-link" onClick={() => setRevision(n => n + 1)}>Try again</button></p>
      : !data ? <LoadingState label="Loading appointments…" />
      : <>
        {data.next.length > 0 ? <ul className="home-list">{data.next.map(item => <li key={item.id}>
            <time dateTime={item.start_at}>{formatHospitalTime(item.start_at)}</time>
            <span><strong>{item.patient_name}</strong>{item.practitioner_name !== ownName && <small>{item.practitioner_name}</small>}</span>
            <span className={`home-status is-${item.status}`}>{appointmentStatusLabel(item.status)}</span>
          </li>)}</ul>
          : <p className="home-note">{data.completed ? "Every appointment for this day is finished." : "No appointments for this day."}</p>}
        {(data.active > 0 || data.completed > 0) && <p className="home-note home-total">
          {data.active} open, {data.arrived} of them already here. {data.completed} finished.</p>}
      </>}
  </section>;
}

function NewPatients({ date }: { date: string }) {
  const [result, setResult] = useState<{ date: string; count: number } | null>(null);
  useEffect(() => {
    let current = true;
    void fetchPatientDirectory({ date_from: date, date_to: date, page: 1, page_size: 1 })
      .then(data => { if (current) setResult({ date, count: data.count }); }).catch(() => undefined);
    return () => { current = false; };
  }, [date]);
  if (result?.date !== date) return null;
  return <> · {result.count} new {result.count === 1 ? "patient" : "patients"} registered</>;
}

export default function DashboardPage() {
  const { user, department } = useAuth();
  const today = kathmanduToday();
  const [picked, setPicked] = useState<string | null>(null);
  const date = picked ?? today;
  const actions = homeActions(user);
  if (!user) return null;
  const scope = `${authorizationScope(user)}:${department ?? ""}`;
  const appointments = isModuleEnabled(user, "appointments") && hasPermission(user, "appointments.read");
  const walkIns = canUseQueue(user, "queue.read");
  const emergency = date === today && canOpenEmergency(user) && hasPermission(user, "emergency.read");
  const beds = date === today && canOpenInpatients(user) && hasPermission(user, "ipd.read");
  const panels = [appointments, walkIns, emergency, beds].filter(Boolean).length;
  const registers = isModuleEnabled(user, "registration") && hasPermission(user, "registration.read") && hasPermission(user, "registration.write");
  const firstName = user.staff?.full_name?.trim().split(/\s+/)[0] || user.username;
  return <div className="home">
    <header className="home-heading">
      <div><h1>{greeting()}, {firstName}</h1>
        <p>{date === today ? `Today, ${displayDay(date)}` : displayDay(date)}{registers && <NewPatients key={scope} date={date} />}</p></div>
      <div className="home-tools"><DashboardFacilitySelector />
        {(appointments || walkIns) && <label className="home-date"><span className="sr-only">Show another day</span>
          <input type="date" value={date} onChange={event => { const next = event.target.value; setPicked(next && next !== today ? next : null); }} /></label>}
        {date !== today && <button type="button" className="home-link" onClick={() => setPicked(null)}>Back to today</button>}</div>
    </header>
    {actions.length > 0 && <nav className="home-actions" aria-label="Common tasks">
      {actions.map((action, index) => <Link key={action.to} to={action.to} className={index === 0 ? "is-main" : ""}>{action.label}</Link>)}</nav>}
    {panels > 0 && <div className={`home-panels ${panels === 1 ? "is-single" : appointments ? "has-lead" : ""}`}>
      {appointments && <AppointmentsPanel key={scope} date={date} today={today} ownName={user.staff?.full_name} />}
      {walkIns && <QueueDashboardPanel key={`queue:${scope}`} date={date} />}
      {emergency && <EmergencyNow key={`er:${scope}`} />}
      {beds && <BedsNow key={`beds:${scope}`} />}
    </div>}
    {!actions.length && panels === 0 && <section className="home-panel"><header><h2>Nothing to open yet</h2></header>
      <p className="home-note">Your account has no work areas. Ask your hospital administrator to give you a role.</p></section>}
  </div>;
}
