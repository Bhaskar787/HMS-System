import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { CalendarDays, ChevronRight, CircleUserRound, Clock3, Hash, LockKeyhole, LogOut, Mail, Phone, Stethoscope, UserRound, VenusAndMars } from "lucide-react";
import { usePortalAuth } from "./PortalProvider";
import { portalAppointments, portalBook, portalCancel, portalDoctors, portalLink, portalLogin, portalPay, portalRegister, portalSlots, type PortalAppointment, type PortalDoctor, type PortalSlot } from "./api";

const EMPTY_SLOTS: PortalSlot[] = [];

function ErrorNote({ children }: { children: ReactNode }) { return <p className="portal-error" role="alert">{children}</p>; }
function dateInNepal(value: string) { return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "Asia/Kathmandu" }).format(new Date(value)); }
function timeInNepal(value: string) { return new Intl.DateTimeFormat("en", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kathmandu" }).format(new Date(value)); }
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
function HoldCountdown({ expiresAt }: { expiresAt: string }) {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const update = () => setNow(Date.now());
    update();
    const timer = window.setInterval(update, 1000);
    return () => window.clearInterval(timer);
  }, []);
  const remaining = now === null ? null : Math.max(0, Math.floor((new Date(expiresAt).getTime() - now) / 1000));
  if (remaining === null) return <p className="portal-callout" role="status">Checking reservation time…</p>;
  return <p className={remaining ? "portal-callout" : "portal-callout portal-callout-expired"} role="timer">{remaining ? `Please confirm within ${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}.` : "This reservation time has expired. Refresh appointments to check its status."}</p>;
}

export function PortalAuthPage() {
  const { accept, patient, loading } = usePortalAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState<"login" | "register" | "link">("login");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [name, setName] = useState("");
  const [sex, setSex] = useState("U");
  const [dob, setDob] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [uhid, setUhid] = useState("");
  useEffect(() => { if (!loading && patient) navigate("/portal", { replace: true }); }, [loading, patient, navigate]);
  const title = mode === "login" ? "Welcome back" : mode === "register" ? "Create your account" : "Link your hospital record";

  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const tokens = mode === "login" ? await portalLogin(login, password)
        : mode === "link" ? await portalLink({ uhid, login, password, consent: true })
          : await portalRegister({ name, sex, dob, ...(phone ? { phone } : {}), ...(email ? { email } : {}), password, consent: true });
      accept(tokens);
      const target = (location.state as { from?: string } | null)?.from ?? "/portal";
      navigate(target, { replace: true });
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Unable to continue. Please try again."); }
    finally { setBusy(false); }
  }

  return <div className="portal-auth-embedded">
      <div className="auth-heading"><span className="auth-welcome">PATIENT PORTAL</span><h2>{title}</h2><p>{mode === "login" ? "Sign in to manage your hospital appointments." : mode === "register" ? "Create an account to book and manage visits." : "Connect your existing hospital record securely."}</p></div>
      <div className="portal-auth-tabs" role="tablist" aria-label="Patient account options">
        {([ ["login", "Sign in"], ["register", "New account"], ["link", "Link UHID"] ] as const).map(([key, label]) => <button type="button" role="tab" aria-selected={mode === key} className={mode === key ? "is-active" : ""} onClick={() => { setMode(key); setError(""); }} key={key}>{label}</button>)}
      </div>
      <form className="auth-form portal-form" onSubmit={submit}>
        {mode === "register" && <>
          <label className="auth-field"><span>Full name</span><span className="auth-input-wrap"><UserRound size={17} aria-hidden="true"/><input value={name} onChange={e => setName(e.target.value)} autoComplete="name" required maxLength={200} placeholder="Your full name" /></span></label>
          <div className="portal-form-grid"><label className="auth-field"><span>Date of birth</span><span className="auth-input-wrap"><CalendarDays size={17} aria-hidden="true"/><input type="date" value={dob} max={todayLocal()} onChange={e => setDob(e.target.value)} required /></span></label><label className="auth-field"><span>Sex</span><span className="auth-input-wrap"><VenusAndMars size={17} aria-hidden="true"/><select value={sex} onChange={e => setSex(e.target.value)}><option value="U">Prefer not to say</option><option value="F">Female</option><option value="M">Male</option><option value="O">Other</option></select></span></label></div>
          <div className="portal-form-grid"><label className="auth-field"><span>Mobile number</span><span className="auth-input-wrap"><Phone size={17} aria-hidden="true"/><input value={phone} onChange={e => setPhone(e.target.value)} autoComplete="tel" inputMode="tel" placeholder="98XXXXXXXX" required={!email} /></span></label><label className="auth-field"><span>Email address</span><span className="auth-input-wrap"><Mail size={17} aria-hidden="true"/><input type="email" value={email} onChange={e => setEmail(e.target.value)} autoComplete="email" placeholder="you@example.com" required={!phone} /></span></label></div>
        </>}
        {mode === "link" && <label className="auth-field"><span>Hospital ID (UHID)</span><span className="auth-input-wrap"><Hash size={17} aria-hidden="true"/><input value={uhid} onChange={e => setUhid(e.target.value)} autoComplete="off" placeholder="Enter your UHID" required /></span></label>}
        {mode !== "register" && <label className="auth-field"><span>{mode === "link" ? "Phone or email on your record" : "Phone or email"}</span><span className="auth-input-wrap">{login.includes("@") ? <Mail size={17} aria-hidden="true"/> : <Phone size={17} aria-hidden="true"/>}<input value={login} onChange={e => setLogin(e.target.value)} autoComplete="username" placeholder={mode === "link" ? "Contact recorded at the hospital" : "Your mobile number or email"} required /></span></label>}
        <label className="auth-field"><span>Password</span><span className="auth-input-wrap"><LockKeyhole size={17} aria-hidden="true"/><input type={showPassword ? "text" : "password"} value={password} onChange={e => setPassword(e.target.value)} autoComplete={mode === "login" ? "current-password" : "new-password"} minLength={8} placeholder={mode === "login" ? "Enter your password" : "Create a secure password"} required /><button className="password-toggle" type="button" onClick={() => setShowPassword(value => !value)} aria-label={showPassword ? "Hide password" : "Show password"} aria-pressed={showPassword}>{showPassword ? "Hide" : "Show"}</button></span></label>
        {mode !== "login" && <label className="portal-consent"><input type="checkbox" required /> <span>I agree to the hospital privacy notice and consent to use this portal.</span></label>}
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button className="auth-submit" disabled={busy}>{busy ? <><span className="auth-spinner" /> Please wait…</> : <>{mode === "login" ? "Sign in securely" : mode === "link" ? "Link record and continue" : "Create patient account"}<ChevronRight size={17} /></>}</button>
      </form>
      {mode === "register" && <p className="portal-footnote">Already registered at the hospital? Choose <button type="button" className="portal-inline-link" onClick={() => setMode("link")}>Link UHID</button> to connect your existing record.</p>}
      <p className="portal-footnote">For help with your patient account, please contact the hospital reception.</p>
  </div>;
}

export function PortalGuard() {
  const { patient, loading } = usePortalAuth();
  const location = useLocation();
  if (loading) return <div className="portal-loading" role="status">Checking your patient account…</div>;
  if (!patient) return <div className="portal-loading">Your patient session has ended. <Link to="/login" state={{ audience: "patient", from: location.pathname }}>Sign in again</Link></div>;
  return <PortalLayout />;
}

function PortalLayout() {
  const { patient, signOut } = usePortalAuth();
  const navigate = useNavigate();
  return <div className="portal-app">
    <header className="portal-topbar"><Link className="portal-brand" to="/portal"><span className="portal-brand-mark">+</span><span>Carepoint<small>Patient portal</small></span></Link><nav className="portal-nav"><NavLink end to="/portal">Overview</NavLink><NavLink to="/portal/book">Book appointment</NavLink><NavLink to="/portal/appointments">My appointments</NavLink></nav><div className="portal-user"><span className="portal-avatar"><CircleUserRound size={20}/></span><span className="portal-user-name">{patient?.name}<small>{patient?.uhid}</small></span><button className="portal-signout" onClick={() => { signOut(); navigate("/login", { replace: true, state: { audience: "patient" } }); }} aria-label="Sign out"><LogOut size={17}/></button></div></header>
    <main className="portal-main"><Outlet /></main>
    <footer className="portal-footer"><span>Carepoint · Patient portal</span><span>For emergencies, call your local emergency service or hospital.</span></footer>
  </div>;
}

export function PortalHomePage() {
  const { patient } = usePortalAuth();
  const [items, setItems] = useState<PortalAppointment[]>([]);
  const [error, setError] = useState("");
  useEffect(() => { portalAppointments().then(setItems).catch(e => setError(e.message)); }, []);
  const next = useMemo(() => items.filter(x => ["booked", "held"].includes(x.status)).sort((a,b) => a.start_at.localeCompare(b.start_at))[0], [items]);
  return <>
    <section className="portal-welcome"><div><p className="portal-eyebrow">PATIENT DASHBOARD</p><h1>Hello, {patient?.name?.split(" ")[0] ?? "there"}</h1><p>Manage your appointments and plan your next visit.</p></div><span className="portal-welcome-icon"><Stethoscope size={32}/></span></section>
    <div className="portal-quick-grid"><Link className="portal-quick-card" to="/portal/book"><span className="portal-quick-icon"><CalendarDays/></span><strong>Book an appointment</strong><span>Find a doctor and choose a time <ChevronRight size={16}/></span></Link><Link className="portal-quick-card" to="/portal/appointments"><span className="portal-quick-icon"><Clock3/></span><strong>My appointments</strong><span>View or manage your visits <ChevronRight size={16}/></span></Link></div>
    <section className="portal-panel"><div className="portal-panel-heading"><div><h2>Next appointment</h2><p>Your upcoming visit at a glance.</p></div><Link to="/portal/appointments">View all</Link></div>
      {error ? <ErrorNote>{error}</ErrorNote> : next ? <AppointmentCard item={next} /> : <div className="portal-empty"><CalendarDays size={25}/><strong>No upcoming appointment</strong><span>Choose a doctor and book a time that works for you.</span><Link className="portal-secondary" to="/portal/book">Find a doctor</Link></div>}
    </section>
    <p className="portal-privacy-note">Your account gives you access to your own patient information and appointments.</p>
  </>;
}

function AppointmentCard({ item }: { item: PortalAppointment }) {
  return <article className="portal-appointment-highlight"><span className="portal-appointment-icon"><CalendarDays/></span><div className="portal-appointment-copy"><strong>{item.doctor}</strong><span>{item.department}</span><span>{dateInNepal(item.start_at)} · {timeInNepal(item.start_at)}</span></div><span className={`portal-status portal-status-${item.status}`}>{item.status.replaceAll("_", " ")}</span></article>;
}

export function PortalBookingPage() {
  const [doctors, setDoctors] = useState<PortalDoctor[]>([]);
  const [doctorsLoading, setDoctorsLoading] = useState(true);
  const [doctorId, setDoctorId] = useState<number | "">("");
  const [rangeStart, setRangeStart] = useState(todayLocal());
  const [slotResult, setSlotResult] = useState<{ key: string; slots: PortalSlot[]; error: string } | null>(null);
  const [selectedSlot, setSelectedSlot] = useState<{ key: string; id: number } | null>(null);
  const [hold, setHold] = useState<PortalAppointment | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [doctorError, setDoctorError] = useState("");
  const requestKey = `${doctorId}:${rangeStart}`;
  const selected = selectedSlot?.key === requestKey ? selectedSlot.id : null;
  const slots = slotResult?.key === requestKey ? slotResult.slots : EMPTY_SLOTS;
  const slotsLoading = Boolean(doctorId) && slotResult?.key !== requestKey;
  const availabilityError = slotResult?.key === requestKey ? slotResult.error : doctorError;
  useEffect(() => {
    let active = true;
    portalDoctors().then(value => { if (active) setDoctors(value); }).catch(e => { if (active) setDoctorError(e.message); }).finally(() => { if (active) setDoctorsLoading(false); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    let active = true;
    if (doctorId) {
      portalSlots(doctorId, rangeStart, 14)
        .then(value => { if (active) setSlotResult({ key: requestKey, slots: value, error: "" }); })
        .catch(e => { if (active) setSlotResult({ key: requestKey, slots: [], error: e instanceof Error ? e.message : "Could not load available times." }); });
    }
    return () => { active = false; };
  }, [doctorId, rangeStart, requestKey]);
  const groupedSlots = useMemo(() => {
    const groups = new Map<string, PortalSlot[]>();
    slots.forEach(slot => {
      const date = nepalDateKey(slot.start_at);
      groups.set(date, [...(groups.get(date) ?? []), slot]);
    });
    return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [slots]);
  const rangeEnd = addDays(rangeStart, 13);
  async function book() {
    if (!selected) return;
    setBusy(true); setError("");
    try { setHold(await portalBook(selected)); setSelectedSlot(null); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not reserve this time."); }
    finally { setBusy(false); }
  }
  async function pay() {
    if (!hold) return;
    setBusy(true); setError("");
    try { setHold(await portalPay(hold.id)); }
    catch (e) { setError(e instanceof Error ? e.message : "Payment could not be completed."); }
    finally { setBusy(false); }
  }
  return <>
    <header className="portal-page-heading"><p className="portal-eyebrow">APPOINTMENTS</p><h1>Book a doctor</h1><p>Choose a doctor and an available time at the hospital.</p></header>
      {hold ? <section className="portal-panel portal-hold-panel"><span className="portal-quick-icon"><Clock3/></span><div><h2>{hold.status === "booked" ? "Appointment confirmed" : "Your time is reserved"}</h2><p>{hold.doctor} · {hold.department}</p><p>{dateInNepal(hold.start_at)} at {timeInNepal(hold.start_at)} · NPR {hold.fee_npr}</p>{hold.status === "held" && <><HoldCountdown expiresAt={hold.hold_expires_at ?? new Date().toISOString()} /><p className="portal-muted">Demo confirmation does not process a real payment.</p></>}{hold.status === "expired" && <ErrorNote>This reservation expired. Please choose another available time.</ErrorNote>}{error && <ErrorNote>{error}</ErrorNote>}<div className="portal-actions"><Link className="portal-secondary" to="/portal/appointments">View appointments</Link>{hold.status === "held" && <button className="portal-primary portal-inline-button" onClick={pay} disabled={busy}>{busy ? "Confirming…" : "Confirm demo booking"}</button>}</div></div></section> : <section className="portal-panel">
      <div className="portal-booking-fields"><label>Doctor<select value={doctorId} onChange={e => setDoctorId(e.target.value ? Number(e.target.value) : "")}><option value="">Select a doctor</option>{doctors.map(d => <option value={d.id} key={d.id}>{d.name}{d.specialty ? ` · ${d.specialty}` : ""}{d.department ? ` — ${d.department}` : ""}</option>)}</select></label></div>
      {error && !hold && <ErrorNote>{error}</ErrorNote>}
        {availabilityError && <ErrorNote>{availabilityError}</ErrorNote>}
      {doctorsLoading && <p className="portal-muted" role="status">Loading doctors…</p>}
      {!doctorsLoading && !doctors.length && !availabilityError && <div className="portal-empty compact"><span>No doctors with upcoming schedules are available at this facility.</span></div>}
      {doctorId && <div className="portal-slot-section">
        <div className="portal-availability-heading"><div><h2>Available appointment times</h2><p>Choose an available time. Dates and times are shown in Nepal time.</p></div><label className="portal-jump-date">Jump to date<input type="date" min={todayLocal()} value={rangeStart} onChange={e => e.target.value && setRangeStart(e.target.value)} /></label></div>
        <div className="portal-range-nav"><button type="button" className="portal-range-button" disabled={rangeStart <= todayLocal()} onClick={() => setRangeStart(value => addDays(value, -14))}>← Previous 14 days</button><span>{displayDay(rangeStart, { day: "numeric", month: "short" })} – {displayDay(rangeEnd, { day: "numeric", month: "short", year: "numeric" })}</span><button type="button" className="portal-range-button" onClick={() => setRangeStart(value => addDays(value, 14))}>Next 14 days →</button></div>
        {slotsLoading ? <p className="portal-loading-inline" role="status">Checking this doctor’s schedule…</p> : groupedSlots.length ? <div className="portal-date-slots">{groupedSlots.map(([day, daySlots]) => <section className="portal-date-slot-card" key={day}><header><div><strong>{displayDay(day)}</strong><span>{daySlots.length} available {daySlots.length === 1 ? "time" : "times"}</span></div><CalendarDays size={19} aria-hidden="true" /></header><div className="portal-slots">{daySlots.map(slot => <button type="button" key={slot.id} className={`portal-slot ${selected === slot.id ? "is-selected" : ""}`} onClick={() => setSelectedSlot({ key: requestKey, id: slot.id })} aria-pressed={selected === slot.id}>{timeInNepal(slot.start_at)}</button>)}</div></section>)}</div> : !availabilityError && <div className="portal-empty compact"><span>No free times in this 14-day window. Try another date range or check back later.</span></div>}
      </div>}
      <div className="portal-booking-bottom"><p>Fee shown after reserving a time <small>Booking confirmation currently uses demo mode; no payment is collected.</small></p><button className="portal-primary portal-inline-button" onClick={book} disabled={!selected || busy}>{busy ? "Reserving…" : "Reserve this time"}</button></div>
    </section>}
    <p className="portal-privacy-note">All dates and times are shown in Nepal time. Your booking is linked to your patient record.</p>
  </>;
}

export function PortalAppointmentsPage() {
  const [items, setItems] = useState<PortalAppointment[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const reload = () => portalAppointments().then(setItems).catch(e => setError(e.message)).finally(() => setLoading(false));
  useEffect(() => { void reload(); }, []);
  async function act(id: number, action: "pay" | "cancel") {
    setBusyId(id); setError("");
    try { if (action === "pay") await portalPay(id); else await portalCancel(id); await reload(); }
    catch (e) { setError(e instanceof Error ? e.message : "Action failed."); }
    finally { setBusyId(null); }
  }
  return <>
    <header className="portal-page-heading"><p className="portal-eyebrow">YOUR CARE</p><h1>My appointments</h1><p>Review your bookings and manage upcoming visits.</p></header>
    <section className="portal-panel"><div className="portal-panel-heading"><div><h2>Appointment history</h2><p>{items.length} {items.length === 1 ? "appointment" : "appointments"}</p></div><Link className="portal-primary portal-inline-button" to="/portal/book">Book appointment</Link></div>
      {error && <ErrorNote>{error}</ErrorNote>}
      {loading ? <p className="portal-muted">Loading appointments…</p> : !items.length ? <div className="portal-empty"><CalendarDays size={25}/><strong>No appointments yet</strong><span>Your booked visits will appear here.</span><Link className="portal-secondary" to="/portal/book">Find a doctor</Link></div> : <div className="portal-appointment-list">{items.map(item => <article className="portal-appointment-row" key={item.id}><span className="portal-appointment-icon"><CalendarDays/></span><div className="portal-appointment-copy"><strong>{item.doctor}</strong><span>{item.department}</span><span>{dateInNepal(item.start_at)} · {timeInNepal(item.start_at)}–{timeInNepal(item.end_at)}</span>{item.status === "held" && item.hold_expires_at && <span className="portal-hold-expiry">Reserved until {timeInNepal(item.hold_expires_at)}</span>}</div><span className={`portal-status portal-status-${item.status}`}>{item.status.replaceAll("_", " ")}</span><div className="portal-appointment-actions">{item.status === "held" && <button className="portal-secondary" disabled={busyId === item.id} onClick={() => void act(item.id, "pay")}>Confirm demo booking</button>}{["held", "booked"].includes(item.status) && <button className="portal-text-danger" disabled={busyId === item.id} onClick={() => void act(item.id, "cancel")}>Cancel</button>}</div></article>)}</div>}
    </section>
  </>;
}
