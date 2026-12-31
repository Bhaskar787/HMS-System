import { bookingKey, clearBookingKey } from "../../shared/api/bookingIntent";
import LanguageSwitch from "../../shared/i18n/LanguageSwitch";
import { ConfirmDialog } from "../../shared/components/ui";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { PhoneTabBar } from "../../app/PhoneTabBar";
import { CalendarDays, CalendarPlus, ChevronRight, CircleUserRound, Clock3, CreditCard, Ellipsis, FileText, House, LogOut, Share2, Stethoscope, Ticket, Video } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "../../shared/api/session";
import { formatHospitalTime } from "../../shared/formatting";
import { canJoinTeleconsult, portalAppointmentActions, portalP3Sections } from "./portalPresentation";
import { usePortalAuth } from "./PortalProvider";
import { portalAppointments, portalBook, portalCancel, portalDoctors, portalPay, portalSlots, portalTeleconsultJoin, type PortalAppointment, type PortalDoctor, type PortalSlot } from "./api";

const EMPTY_SLOTS: PortalSlot[] = [];

function ErrorNote({ children }: { children: ReactNode }) { return <p className="portal-error" role="alert">{children}</p>; }
function dateInNepal(value: string) { return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "Asia/Kathmandu" }).format(new Date(value)); }
const timeInNepal = formatHospitalTime;
function todayLocal() {
  const parts = new Intl.DateTimeFormat("en", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  const part = (type: string) => parts.find(item => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}
function addDays(date: string, amount: number) {
  const value = new Date(`${date}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + amount);
  return value.toISOString().slice(0, 10);
}
function nepalDateKey(value: string) {
  const parts = new Intl.DateTimeFormat("en", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(value));
  const part = (type: string) => parts.find(item => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}
function displayDay(date: string, options: Intl.DateTimeFormatOptions = { weekday: "long", day: "numeric", month: "long" }) {
  return new Intl.DateTimeFormat("en", { ...options, timeZone: "Asia/Kathmandu" }).format(new Date(`${date}T12:00:00Z`));
}
function HoldCountdown({ expiresAt, onExpire }: { expiresAt: string; onExpire?: () => void }) {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const update = () => setNow(Date.now());
    update();
    const timer = window.setInterval(update, 1000);
    return () => window.clearInterval(timer);
  }, []);
  const remaining = now === null ? null : Math.max(0, Math.floor((new Date(expiresAt).getTime() - now) / 1000));
  useEffect(() => {
    if (remaining === 0) onExpire?.();
  }, [remaining, onExpire]);
  if (remaining === null) return <p className="portal-callout" role="status">Checking reservation time…</p>;
  return <p className={remaining ? "portal-callout" : "portal-callout portal-callout-expired"} role="timer">{remaining ? `Please confirm within ${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}.` : "This reservation time has expired. Choose another time or check your appointments."}</p>;
}

export function PortalGuard() {
  const { patient, loading, capabilities, signOut, status, reload } = usePortalAuth();
  const location = useLocation();
  const navigate = useNavigate();
  function logout() {
    const result = signOut();
    navigate("/login", { replace: true, state: { audience: "patient" } });
    void result.catch(() => toast.error("Signed out locally. Server revocation could not be confirmed."));
  }
  if (loading || !capabilities) return <main className="portal-loading" role="status">Checking your patient account…</main>;
  if (capabilities && !capabilities.portal_available) return <main className="portal-loading" role="alert">Patient portal services are temporarily unavailable. Please contact the hospital. <button className="portal-secondary" onClick={logout}>Sign out</button></main>;
  if (status === "restricted") return <main className="portal-loading" role="alert">Your patient account could not be verified.
    <div className="portal-actions"><button className="portal-secondary" onClick={() => void reload()}>Retry</button>
    <button className="portal-secondary" onClick={logout}>Sign out</button></div></main>;
  if (!patient) return <main className="portal-loading">Your patient session has ended. <Link to="/login" state={{ audience: "patient", from: `${location.pathname}${location.search}` }}>Sign in again</Link></main>;
  return <PortalLayout />;
}

function PortalLayout() {
  const { patient, signOut, capabilities } = usePortalAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const sections = portalP3Sections(capabilities);
  const links = [
    { to: "/portal", label: "Overview", tab: "Home", icon: House, end: true },
    ...(capabilities?.booking_available ? [{ to: "/portal/book", label: "Book appointment", tab: "Book", icon: CalendarPlus, end: false }] : []),
    { to: "/portal/appointments", label: "My appointments", tab: "My visits", icon: CalendarDays, end: false },
    ...(sections.queue ? [{ to: "/portal/queue", label: "Queue", tab: "Queue", icon: Ticket, end: false }] : []),
    ...(sections.payments ? [{ to: "/portal/payments", label: "Payments", tab: "Payments", icon: CreditCard, end: false }] : []),
    ...(capabilities?.lab_reports_available ? [{ to: "/portal/reports", label: "My Reports", tab: "Reports", icon: FileText, end: false }] : []),
    { to: "/portal/share", label: "Share records", tab: "Share", icon: Share2, end: false },
  ];
  // Five fit on a phone: four pages and "More", or all of them when there are only five.
  const shown = links.length > 5 ? links.slice(0, 4) : links, more = links.slice(shown.length);
  const inMore = more.some(({ to }) => location.pathname.startsWith(to));
  return <div className="portal-app">
    <a className="skip-link" href="#portal-main-content">Skip to main content</a>
    <header className="portal-topbar"><Link className="portal-brand" to="/portal"><span className="portal-brand-mark">+</span><span>Carepoint<small>Patient portal</small></span></Link><nav className="portal-nav" aria-label="Patient portal">{links.map(({ to, label, end }) => <NavLink key={to} to={to} end={end}>{label}</NavLink>)}</nav><div className="portal-user"><LanguageSwitch /><span className="portal-avatar"><CircleUserRound size={20}/></span><span className="portal-user-name">{patient?.name}<small>{patient?.uhid}</small></span><button className="portal-signout" onClick={() => { const result = signOut(); navigate("/login", { replace: true, state: { audience: "patient" } }); void result.catch(() => toast.error("Signed out locally. Server revocation could not be confirmed.")); }} aria-label="Sign out"><LogOut size={17}/></button></div></header>
    <main id="portal-main-content" tabIndex={-1} className="portal-main"><Outlet /></main>
    <footer className="portal-footer"><span>Carepoint · Patient portal</span><span>For emergencies, call your local emergency service or hospital.</span></footer>
    <PhoneTabBar tabs={shown.map(({ to, tab, icon, end }) => ({ to, label: tab, icon, end }))}>
      {more.length > 0 && <DropdownMenu.Root><DropdownMenu.Trigger asChild><button type="button" className={`phone-tab ${inMore ? "active" : ""}`}><Ellipsis size={22} strokeWidth={1.75} aria-hidden="true" /><span>More</span></button></DropdownMenu.Trigger>
        <DropdownMenu.Portal><DropdownMenu.Content className="display-dropdown phone-more" align="end" sideOffset={8} collisionPadding={10}>
          {more.map(({ to, label, icon: Icon }) => <DropdownMenu.Item key={to} asChild><Link className="phone-more-item" to={to} aria-current={location.pathname.startsWith(to) ? "page" : undefined}><Icon size={18} strokeWidth={1.75} aria-hidden="true" />{label}</Link></DropdownMenu.Item>)}
        </DropdownMenu.Content></DropdownMenu.Portal></DropdownMenu.Root>}
    </PhoneTabBar>
  </div>;
}

export function PortalHomePage() {
  const { patient, capabilities } = usePortalAuth();
  const sections = portalP3Sections(capabilities);
  const [items, setItems] = useState<PortalAppointment[]>([]);
  const [error, setError] = useState("");
  useEffect(() => { portalAppointments().then(p => setItems(p.results)).catch(e => setError(e.message)); }, []);
  const next = useMemo(() => items.filter(x => ["booked", "held"].includes(x.status)).sort((a,b) => a.start_at.localeCompare(b.start_at))[0], [items]);
  return <>
    <section className="portal-welcome"><div><p className="portal-eyebrow">Patient dashboard</p><h1>Hello, {patient?.name?.split(" ")[0] ?? "there"}</h1><p>{capabilities?.lab_reports_available ? "Manage appointments and review your laboratory reports." : "Manage your appointments and plan your next visit."}</p></div><span className="portal-welcome-icon"><Stethoscope size={32}/></span></section>
    <div className="portal-quick-grid">{capabilities?.booking_available && <Link className="portal-quick-card" to="/portal/book"><span className="portal-quick-icon"><CalendarDays/></span><strong>Book an appointment</strong><span>Find a doctor and choose a time <ChevronRight size={16}/></span></Link>}<Link className="portal-quick-card" to="/portal/appointments"><span className="portal-quick-icon"><Clock3/></span><strong>My appointments</strong><span>View or manage your visits <ChevronRight size={16}/></span></Link>{sections.queue && <Link className="portal-quick-card" to="/portal/queue"><span className="portal-quick-icon"><Ticket/></span><strong>Live e-Token queue</strong><span>Check your walk-in queue position <ChevronRight size={16}/></span></Link>}{sections.payments && <Link className="portal-quick-card" to="/portal/payments"><span className="portal-quick-icon"><CreditCard/></span><strong>Payments & IP deposits</strong><span>Pay invoices or top up advance deposit <ChevronRight size={16}/></span></Link>}{capabilities?.lab_reports_available && <Link className="portal-quick-card" to="/portal/reports"><span className="portal-quick-icon"><FileText/></span><strong>My Reports</strong><span>View available laboratory reports <ChevronRight size={16}/></span></Link>}<Link className="portal-quick-card" to="/portal/share"><span className="portal-quick-icon"><Share2/></span><strong>Share records</strong><span>Create time-limited read-only links <ChevronRight size={16}/></span></Link></div>
    <section className="portal-panel"><div className="portal-panel-heading"><div><h2>Next appointment</h2><p>Your upcoming visit at a glance.</p></div><Link to="/portal/appointments">View all</Link></div>
      {error ? <ErrorNote>{error}</ErrorNote> : next ? <AppointmentCard item={next} /> : <div className="portal-empty"><CalendarDays size={25}/><strong>No upcoming appointment</strong><span>Choose a doctor and book a time that works for you.</span>{capabilities?.booking_available && <Link className="portal-secondary" to="/portal/book">Find a doctor</Link>}</div>}
    </section>
    <p className="portal-privacy-note">Your account gives you access to your own patient information and appointments.</p>
  </>;
}

function AppointmentCard({ item }: { item: PortalAppointment }) {
  return <article className="portal-appointment-highlight"><span className="portal-appointment-icon"><CalendarDays/></span><div className="portal-appointment-copy"><strong>{item.doctor}</strong><span>{item.department}</span><span>{dateInNepal(item.start_at)} · {timeInNepal(item.start_at)}</span></div><span className={`portal-status portal-status-${item.status}`}>{item.status.replaceAll("_", " ")}</span></article>;
}

export function PortalBookingPage() {
  const { patient } = usePortalAuth();
  return <PortalBookingWorkspace key={patient?.uhid ?? "pending"}/>;
}

function PortalBookingWorkspace() {
  const { capabilities, patient } = usePortalAuth();
  const [doctors, setDoctors] = useState<PortalDoctor[]>([]);
  const [doctorsLoading, setDoctorsLoading] = useState(true);
  const [doctorId, setDoctorId] = useState<number | "">("");
  const [rangeStart, setRangeStart] = useState(todayLocal());
  const [slotResult, setSlotResult] = useState<{ key: string; slots: PortalSlot[]; error: string } | null>(null);
  const [selectedSlot, setSelectedSlot] = useState<{ key: string; id: number } | null>(null);
  const [hold, setHold] = useState<PortalAppointment | null>(null);
  const [holdExpired, setHoldExpired] = useState(false);
  const intent = useRef<{ slot: number; key: string } | null>(null);
  const [uncertain, setUncertain] = useState(false);
  const [busy, setBusy] = useState(false);
  const actionInFlight = useRef(false);
  const [availabilityVersion, setAvailabilityVersion] = useState(0);
  const [error, setError] = useState("");
  const [doctorError, setDoctorError] = useState("");
  const requestKey = `${doctorId}:${rangeStart}:${availabilityVersion}`;
  const selected = selectedSlot?.key === requestKey ? selectedSlot.id : null;
  const slots = slotResult?.key === requestKey ? slotResult.slots : EMPTY_SLOTS;
  const slotsLoading = Boolean(doctorId) && slotResult?.key !== requestKey;
  const availabilityError = slotResult?.key === requestKey ? slotResult.error : doctorError;
  useEffect(() => {
    if (!capabilities?.booking_available) return;
    let active = true;
    portalDoctors().then(value => { if (active) setDoctors(value); }).catch(e => { if (active) setDoctorError(e.message); }).finally(() => { if (active) setDoctorsLoading(false); });
    return () => { active = false; };
  }, [capabilities?.booking_available]);
  useEffect(() => {
    let active = true;
    if (doctorId && capabilities?.booking_available) {
      portalSlots(doctorId, rangeStart, 14)
        .then(value => { if (active) setSlotResult({ key: requestKey, slots: value, error: "" }); })
        .catch(e => { if (active) setSlotResult({ key: requestKey, slots: [], error: e instanceof Error ? e.message : "Could not load available times." }); });
    }
    return () => { active = false; };
  }, [doctorId, rangeStart, requestKey, capabilities?.booking_available]);
  const groupedSlots = useMemo(() => {
    const groups = new Map<string, PortalSlot[]>();
    slots.forEach(slot => {
      const date = nepalDateKey(slot.start_at);
      groups.set(date, [...(groups.get(date) ?? []), slot]);
    });
    return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [slots]);
  const rangeEnd = addDays(rangeStart, 13);
  const doctor = doctors.find(item => item.id === doctorId);
  const chosen = slots.find(slot => slot.id === selected);
  async function reserve(slot: number) {
    if (actionInFlight.current) return;
    setUncertain(false);
    actionInFlight.current = true;
    setBusy(true); setError("");
    try {
      const scope = JSON.stringify(["patient", patient?.uhid]);
      if (intent.current?.slot !== slot) intent.current = { slot, key: await bookingKey(scope, slot) };
      setHoldExpired(false);
      setHold(await portalBook(slot, intent.current.key)); await clearBookingKey(scope, slot); intent.current = null; setSelectedSlot(null);
    }
    catch (e) {
      setUncertain(!(e instanceof ApiError) || e.status >= 500);
      setError(e instanceof Error ? e.message : "Could not reserve this time.");
      setSelectedSlot(null);
      // Refresh availability even after an uncertain network result. Never repeat the booking.
      setAvailabilityVersion(value => value + 1);
      if (e instanceof ApiError && e.status === 409) toast.error("This visit conflicts with an existing booking or is no longer available. Refresh the available times before trying again.");
    }
    finally { actionInFlight.current = false; setBusy(false); }
  }
  async function pay() {
    if (!hold || holdExpired || actionInFlight.current) return;
    actionInFlight.current = true;
    setBusy(true); setError("");
    try { setHold(await portalPay(hold.id)); }
    catch (e) { setError(e instanceof Error ? e.message : "Payment could not be completed."); }
    finally { actionInFlight.current = false; setBusy(false); }
  }
  if (!capabilities) return <p role="status">Checking booking availability…</p>;
  if (!capabilities.booking_available) return <section className="portal-panel"><h2>Online booking unavailable</h2><p>Please contact the hospital to book an appointment.</p><Link to="/portal/appointments">View my appointments</Link></section>;
  return <>
    <header className="portal-page-heading"><p className="portal-eyebrow">Appointments</p><h1>Book a doctor</h1><p>Choose a doctor and an available time at the hospital.</p></header>
      {hold ? <section className="portal-panel portal-hold-panel"><span className="portal-quick-icon"><Clock3/></span><div><h2>{hold.status === "booked" ? "Appointment confirmed" : "Your time is reserved"}</h2><p>{hold.doctor} · {hold.department}</p><p>{dateInNepal(hold.start_at)} at {timeInNepal(hold.start_at)} · NPR {hold.fee_npr}</p>{hold.status === "held" && <>{hold.hold_expires_at ? <HoldCountdown expiresAt={hold.hold_expires_at} onExpire={() => setHoldExpired(true)} /> : <p className="portal-callout">Please confirm before your reservation expires.</p>}<p className="portal-muted">{hold.demo_confirmation_enabled ? "Demo confirmation does not process a real payment." : "Online payment is turned off right now. Please confirm at the hospital counter before your reservation expires."}</p></>}{hold.status === "expired" && <ErrorNote>This reservation expired. Please choose another available time.</ErrorNote>}{error && <ErrorNote>{error}</ErrorNote>}<div className="portal-actions"><Link className="portal-secondary" to="/portal/appointments">View appointments</Link>{(holdExpired || hold.status === "expired") && <button type="button" className="portal-secondary" onClick={() => { setHold(null); setHoldExpired(false); setError(""); setAvailabilityVersion(v => v + 1); }}>Choose another time</button>}{hold.status === "held" && !holdExpired && hold.demo_confirmation_enabled && capabilities.online_confirmation_available && <button className="portal-primary portal-inline-button" onClick={pay} disabled={busy}>{busy ? "Confirming…" : "Confirm demo booking"}</button>}</div></div></section> : <section className="portal-panel">
      <div className="portal-booking-fields"><label>Doctor<select value={doctorId} onChange={e => { setDoctorId(e.target.value ? Number(e.target.value) : ""); setError(""); setUncertain(false); intent.current = null; }}><option value="">Select a doctor</option>{doctors.map(d => <option value={d.id} key={d.id}>{d.name}{d.specialty ? ` · ${d.specialty}` : ""}{d.department ? ` — ${d.department}` : ""}</option>)}</select></label>{doctor && <p className="portal-fee">Consultation fee <strong>NPR {doctor.fee_npr}</strong></p>}</div>
      {error && !hold && <ErrorNote>{error}</ErrorNote>}
        {availabilityError && <ErrorNote>{availabilityError}</ErrorNote>}
      {doctorsLoading && <p className="portal-muted" role="status">Loading doctors…</p>}
      {!doctorsLoading && !doctors.length && !availabilityError && <div className="portal-empty compact"><span>No doctors with upcoming schedules are available at this facility.</span></div>}
      {doctorId && <div className="portal-slot-section">
        <div className="portal-availability-heading"><div><h2>Available appointment times</h2><p>Choose an available time. Dates and times are shown in Nepal time.</p></div><label className="portal-jump-date">Jump to date<input type="date" min={todayLocal()} value={rangeStart} onChange={e => { if (e.target.value) { setRangeStart(e.target.value < todayLocal() ? todayLocal() : e.target.value); setError(""); setUncertain(false); intent.current = null; } }} /></label></div>
        <div className="portal-range-nav"><button type="button" className="portal-range-button" disabled={rangeStart <= todayLocal()} onClick={() => { setRangeStart(value => addDays(value, -14) < todayLocal() ? todayLocal() : addDays(value, -14)); setUncertain(false); intent.current = null; }}>← Previous 14 days</button><span>{displayDay(rangeStart, { day: "numeric", month: "short" })} – {displayDay(rangeEnd, { day: "numeric", month: "short", year: "numeric" })}</span><button type="button" className="portal-range-button" onClick={() => { setRangeStart(value => addDays(value, 14)); setUncertain(false); intent.current = null; }}>Next 14 days →</button></div>
        {slotsLoading ? <p className="portal-loading-inline" role="status">Checking this doctor’s schedule…</p> : groupedSlots.length ? <div className="portal-date-slots">{groupedSlots.map(([day, daySlots]) => <fieldset className="portal-date-slot-card" key={day}><legend className="sr-only">{displayDay(day)}</legend><header><div><strong>{displayDay(day)}</strong><span>{daySlots.length} available {daySlots.length === 1 ? "time" : "times"}</span></div><CalendarDays size={19} aria-hidden="true" /></header><div className="portal-slots">{daySlots.map(slot => <button type="button" key={slot.id} className={`portal-slot ${selected === slot.id ? "is-selected" : ""}`} onClick={() => { setSelectedSlot({ key: requestKey, id: slot.id }); setUncertain(false); intent.current = null; }} aria-pressed={selected === slot.id}>{timeInNepal(slot.start_at)}</button>)}</div></fieldset>)}</div> : !availabilityError && <div className="portal-empty compact"><span>No free times in this 14-day window. Try another date range or check back later.</span></div>}
      </div>}
      {uncertain && <button className="portal-secondary" disabled={busy}
        onClick={() => { if (intent.current) void reserve(intent.current.slot); }}>Check / retry same reservation</button>}
      <div className="portal-booking-bottom"><p aria-live="polite">{chosen ? `${displayDay(nepalDateKey(chosen.start_at))} at ${timeInNepal(chosen.start_at)}` : "Choose a time to continue"}<small>{chosen && doctor ? `${doctor.name} · NPR ${doctor.fee_npr}` : "Reserving holds the time while you confirm."}</small></p><button className="portal-primary portal-inline-button" onClick={() => { if (selected) void reserve(selected); }} disabled={!selected || busy}>{busy ? "Reserving…" : "Reserve this time"}</button></div>
    </section>}
    <p className="portal-privacy-note">All dates and times are shown in Nepal time. Your booking is linked to your patient record.</p>
  </>;
}

export function PortalAppointmentsPage() {
  const { capabilities } = usePortalAuth();
  const [items, setItems] = useState<PortalAppointment[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [cancelTarget, setCancelTarget] = useState<PortalAppointment | null>(null);
  const actionInFlight = useRef(false);
  const [error, setError] = useState("");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const reload = () => portalAppointments(page).then(p => { setItems(p.results); setTotal(p.count); setHasNext(Boolean(p.next)); }).catch(e => setError(e.message)).finally(() => setLoading(false));
  useEffect(() => {
    let active = true;
    portalAppointments(page).then(p => { if (active) { setItems(p.results); setTotal(p.count); setHasNext(Boolean(p.next)); setError(""); setLoading(false); } }).catch(e => { if (active) { setError(e.message); setLoading(false); } });
    return () => { active = false; };
  }, [page]);
  async function act(id: number, action: "pay" | "cancel" | "teleconsult") {
    if (actionInFlight.current) return;
    actionInFlight.current = true;
    setBusyId(id); setError("");
    try {
      if (action === "pay") await portalPay(id);
      else if (action === "teleconsult") {
        const res = await portalTeleconsultJoin(id);
        if (res.teleconsult_url) window.open(res.teleconsult_url, "_blank", "noopener,noreferrer");
      } else { await portalCancel(id); setCancelTarget(null); }
      await reload();
    }
    catch (e) { setError(e instanceof Error ? e.message : "Could not update appointment."); }
    finally { actionInFlight.current = false; setBusyId(null); }
  }
  return <>
    <header className="portal-page-heading"><p className="portal-eyebrow">Your care</p><h1>My appointments</h1><p>Review your bookings and manage upcoming visits.</p></header>
    <section className="portal-panel"><div className="portal-panel-heading"><div><h2>Appointment history</h2><p>{total} {total === 1 ? "appointment" : "appointments"}</p></div>{capabilities?.booking_available && <Link className="portal-primary portal-inline-button" to="/portal/book">Book appointment</Link>}</div>
      {error && <ErrorNote>{error}</ErrorNote>}
      {loading ? <p className="portal-muted" role="status">Loading appointments…</p> : !items.length ? <div className="portal-empty"><CalendarDays size={25}/><strong>No appointments yet</strong><span>Your booked visits will appear here.</span>{capabilities?.booking_available && <Link className="portal-secondary" to="/portal/book">Find a doctor</Link>}</div> : <div className="portal-appointment-list">{items.map(item => <article className="portal-appointment-row" key={item.id}><span className="portal-appointment-icon"><CalendarDays/></span><div className="portal-appointment-copy"><strong>{item.doctor}</strong><span>{item.department}</span><span>{dateInNepal(item.start_at)} · {timeInNepal(item.start_at)}–{timeInNepal(item.end_at)}</span>{item.status === "held" && item.hold_expires_at && <span className="portal-hold-expiry">Reserved until {timeInNepal(item.hold_expires_at)}</span>}{item.teleconsult_status && <span>Tele-consult: {item.teleconsult_status}{item.teleconsult_can_join ? " (join window open)" : " (outside join window)"}</span>}</div><span className={`portal-status portal-status-${item.status}`}>{item.status.replaceAll("_", " ")}</span><div className="portal-appointment-actions">{canJoinTeleconsult(item, capabilities) && <button type="button" className="portal-primary" disabled={busyId !== null} onClick={() => void act(item.id, "teleconsult")}><Video size={15}/> Join tele-consult</button>}{portalAppointmentActions(item, capabilities).confirmDemo && <button type="button" className="portal-secondary" disabled={busyId !== null} onClick={() => void act(item.id, "pay")}>{busyId === item.id ? "Confirming…" : "Confirm demo booking"}</button>}{portalAppointmentActions(item, capabilities).cancel && <button type="button" className="portal-text-danger" aria-label={`Cancel appointment with ${item.doctor} on ${dateInNepal(item.start_at)}`} disabled={busyId !== null} onClick={() => setCancelTarget(item)}>Cancel</button>}</div></article>)}</div>}
    </section>
    {(page > 1 || hasNext) && <div className="portal-actions portal-pager"><span>Page {page} · {total} appointments</span><button type="button" className="portal-secondary" disabled={loading || busyId !== null || page <= 1} onClick={() => { setLoading(true); setError(""); setPage(p => p - 1); }}>Previous</button><button type="button" className="portal-secondary" disabled={loading || busyId !== null || !hasNext} onClick={() => { setLoading(true); setError(""); setPage(p => p + 1); }}>Next</button></div>}
    <ConfirmDialog open={Boolean(cancelTarget)} title="Cancel this appointment?" description={cancelTarget ? `Your ${dateInNepal(cancelTarget.start_at)} at ${timeInNepal(cancelTarget.start_at)} booking with ${cancelTarget.doctor} will be released.` : undefined} cancelLabel="Keep appointment" confirmLabel={busyId !== null ? "Cancelling…" : "Yes, cancel appointment"} confirmDisabled={busyId !== null} onCancel={() => { if (busyId === null) setCancelTarget(null); }} onConfirm={() => { if (cancelTarget) void act(cancelTarget.id, "cancel"); }} />
  </>;
}
