import { useEffect, useRef, useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { CalendarDays, ChevronRight, Hash, Phone, UserRound } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "../../shared/api/session";
import { requestPortalOtp, verifyPortalOtp, type OtpPurpose } from "./api";
import { usePortalAuth } from "./PortalProvider";
import { patientPortalOptions } from "./portalPresentation";
import { otpPayload, otpTiming, timedChallenge, type TimedChallenge } from "./otpPresentation";

export function PortalAuthPage() {
  const { accept, capabilities, patient, status, signOut } = usePortalAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState<OtpPurpose>("login");
  const [phone, setPhone] = useState("");
  const [name, setName] = useState("");
  const [sex, setSex] = useState("U");
  const [dob, setDob] = useState("");
  const [uhid, setUhid] = useState("");
  const [ticket, setTicket] = useState("");
  const [consent, setConsent] = useState(false);
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState<TimedChallenge | null>(null);
  const [now, setNow] = useState(Date.now);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const mounted = useRef(false);
  const [retryAt, setRetryAt] = useState(0);
  const [error, setError] = useState("");

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  useEffect(() => {
    if (!challenge && !retryAt) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [challenge, retryAt]);

  function resetChallenge() {
    setChallenge(null); setCode(""); setError("");
  }
  function changeMode(next: OtpPurpose) {
    setMode(next); resetChallenge(); setConsent(false); setTicket("");
  }
  function payload() {
    return otpPayload(mode, { phone, name, sex, dob, uhid, ticket, consent });
  }
  async function send() {
    if (inFlight.current || Date.now() < retryAt) return;
    inFlight.current = true;
    setBusy(true); setError("");
    try {
      const result = await requestPortalOtp(mode, payload());
      if (!mounted.current) return;
      const time = Date.now();
      setRetryAt(0);
      setNow(time);
      setChallenge(timedChallenge(result, time));
      setCode("");
    } catch (reason) {
      if (!mounted.current) return;
      if (reason instanceof ApiError && reason.retryAfter) {
        setNow(Date.now()); setRetryAt(Date.now() + reason.retryAfter * 1000);
      }
      setError(reason instanceof Error ? reason.message : "Could not send a code.");
    } finally { inFlight.current = false; setBusy(false); }
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (inFlight.current) return;
    if (!challenge) { await send(); return; }
    if (Date.now() >= challenge.expiresAt) { setError("This code has expired. Request another code."); return; }
    inFlight.current = true; setBusy(true); setError("");
    try {
      const tokens = await verifyPortalOtp(mode, challenge.challenge_id, code);
      if (!mounted.current) return;
      accept(tokens); resetChallenge(); setTicket(""); setCode("");
      const from = (location.state as { from?: string } | null)?.from;
      navigate(from?.startsWith("/portal") ? from : "/portal", { replace: true });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not verify the code.");
    } finally { inFlight.current = false; setBusy(false); }
  }
  const { remaining, expired } = otpTiming(challenge, now);
  const retrySeconds = Math.max(0, Math.ceil((retryAt - now) / 1000));
  if (status === "initializing") return <p role="status">Checking your patient session…</p>;
  if (status === "restricted") return <div role="alert"><p>Your previous patient session could not be verified. Sign out before starting another session.</p>
    <button type="button" onClick={() => void signOut().catch(() => toast.error("Signed out locally. Server revocation could not be confirmed."))}>Sign out</button></div>;
  if (patient) return <Navigate to="/portal" replace />;
  if (!capabilities) return <p role="status">Checking patient portal availability…</p>;
  const options = patientPortalOptions(capabilities);
  if (!options.signIn) return <p role="alert">Patient portal services are temporarily unavailable. Please contact the hospital registration desk.</p>;
  if (!options.register && mode !== "login") return <div><p role="alert">Online registration and linking are unavailable. Please contact the hospital registration desk.</p><button type="button" className="portal-inline-link" onClick={() => changeMode("login")}>Return to sign in</button></div>;
  return <div className="portal-auth-embedded">
    <div className="auth-heading"><span className="auth-welcome">PATIENT PORTAL</span>
      <h2>{challenge ? "Verify your mobile" : mode === "login" ? "Welcome back" : mode === "register" ? "Create your account" : "Link your hospital record"}</h2>
      <p>{challenge ? "Enter the six-digit code sent to your registered mobile." : "Use your mobile number to securely access the patient portal."}</p>
    </div>
    <div className="portal-auth-tabs" role="tablist" aria-label="Patient account options">
      {([["login", "Sign in"], ["register", "New account"], ["link", "Link UHID"]] as const).filter(([key]) => key === "login" || options.register).map(([key, label]) =>
        <button key={key} type="button" role="tab" aria-selected={mode === key} disabled={busy}
          className={mode === key ? "is-active" : ""} onClick={() => changeMode(key)}>{label}</button>)}
    </div>
    {!options.register && <p className="portal-muted">Online registration and linking are unavailable. Please contact the hospital registration desk.</p>}
    <form className="auth-form portal-form" onSubmit={event => void submit(event)}>
      {challenge ? <>
        <label className="auth-field"><span>Verification code</span><span className="auth-input-wrap">
          <input value={code} onChange={event => setCode(event.target.value.replace(/[^0-9]/g, "").slice(0, 6))}
            inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" minLength={6} maxLength={6}
            placeholder="Enter 6-digit code" required autoFocus />
        </span></label>
        {expired && <p role="status" className="auth-error">This code has expired. Request another code.</p>}
        <button className="auth-submit" disabled={busy || expired || code.length !== 6}>
          {busy ? "Verifying…" : <>Verify and continue <ChevronRight size={17}/></>}
        </button>
        <button type="button" className="portal-inline-link" disabled={busy || remaining > 0 || retrySeconds > 0} onClick={() => void send()}>
          {Math.max(remaining, retrySeconds) ? `Resend code in ${Math.max(remaining, retrySeconds)}s` : "Resend code"}
        </button>
        <button type="button" className="portal-inline-link" disabled={busy} onClick={resetChallenge}>Change details</button>
      </> : <>
        {mode === "register" && <>
          <label className="auth-field"><span>Full name</span><span className="auth-input-wrap"><UserRound size={17}/>
            <input value={name} onChange={event => setName(event.target.value)} autoComplete="name" maxLength={200} required /></span></label>
          <div className="portal-form-grid">
            <label className="auth-field"><span>Date of birth</span><span className="auth-input-wrap"><CalendarDays size={17}/>
              <input type="date" value={dob} onChange={event => setDob(event.target.value)} required /></span></label>
            <label className="auth-field"><span>Sex</span><span className="auth-input-wrap">
              <select value={sex} onChange={event => setSex(event.target.value)}><option value="U">Prefer not to say</option>
                <option value="F">Female</option><option value="M">Male</option><option value="O">Other</option></select>
            </span></label>
          </div>
        </>}
        {mode === "link" && <>
          <label className="auth-field"><span>Hospital ID (UHID)</span><span className="auth-input-wrap"><Hash size={17}/>
            <input value={uhid} onChange={event => setUhid(event.target.value)} required /></span></label>
          <label className="auth-field"><span>Hospital recovery ticket</span><span className="auth-input-wrap">
            <input value={ticket} onChange={event => setTicket(event.target.value)} autoComplete="off" required /></span></label>
          <p className="portal-footnote">Visit hospital registration with identification to verify your existing record and receive a ticket. You will also verify your mobile by OTP.</p>
        </>}
        <label className="auth-field"><span>Mobile number (Nepal +977)</span><span className="auth-input-wrap"><Phone size={17}/>
          <input value={phone} onChange={event => setPhone(event.target.value)} inputMode="tel" autoComplete="tel"
            placeholder="98XXXXXXXX" required /></span></label>
        {mode !== "login" && <label className="portal-consent"><input type="checkbox" checked={consent}
          onChange={event => setConsent(event.target.checked)} required /> <span>I agree to the hospital privacy notice and portal consent.</span></label>}
        <button className="auth-submit" disabled={busy || retrySeconds > 0}>{busy ? "Sending code…" : retrySeconds ? `Try again in ${retrySeconds}s` : <>Send OTP <ChevronRight size={17}/></>}</button>
      </>}
      {error && <p className="auth-error" role="alert">{error}</p>}
    </form>
    <p className="portal-footnote">For help with your patient account, contact hospital registration.</p>
  </div>;
}
