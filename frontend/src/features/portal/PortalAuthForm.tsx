import { useState, type FormEvent } from "react";
import type { OtpPurpose } from "./api";
import { otpPayload } from "./otpPresentation";
import type { PatientOtp } from "./usePatientOtp";

/** Step 2 for patients: the six-digit SMS code. */
export function PatientCodeForm({ otp, onChange, onRegister }: {
  otp: PatientOtp; onChange: () => void; onRegister?: () => void;
}) {
  function submit(event: FormEvent) { event.preventDefault(); void otp.verify(); }
  return <>
    <div className="auth-heading"><h1>Enter your code</h1>
      <p>{otp.purpose === "login"
        ? <>If <strong>{otp.phone}</strong> is registered here, a 6-digit code is on its way by SMS.</>
        : <>We’ll text a 6-digit code to <strong>{otp.phone}</strong> if your details can be verified.</>}
        {" "}<button type="button" className="auth-link" disabled={otp.busy} onClick={onChange}>Change</button></p></div>
    <form className="auth-form" onSubmit={submit}>
      <label className="auth-field"><span>6-digit code</span><span className="auth-input-wrap auth-code">
        <input value={otp.code} onChange={event => otp.setCode(event.target.value.replace(/[^0-9]/g, "").slice(0, 6))}
          inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" minLength={6} maxLength={6}
          required autoFocus aria-invalid={Boolean(otp.error)} aria-describedby={otp.error ? "sign-in-error" : undefined} />
      </span></label>
      {otp.expired && <p role="status" className="auth-error">This code has expired. Request another code.</p>}
      {otp.error && <p id="sign-in-error" className="auth-error" role="alert">{otp.error}</p>}
      <button className="auth-submit" disabled={otp.busy || otp.expired || otp.code.length !== 6}>
        {otp.busy ? "Checking…" : "Sign in"}</button>
      <button type="button" className="auth-link" disabled={otp.busy || otp.resendSeconds > 0} onClick={() => void otp.resend()}>
        {otp.resendSeconds ? `Send again in ${otp.resendSeconds}s` : "Send a new code"}</button>
    </form>
    {onRegister && <p className="auth-aside">No code? You may not have an account yet.{" "}
      <button type="button" className="auth-link" onClick={onRegister}>Create an account</button></p>}
  </>;
}

/** New patient account, or online access for a patient the hospital already registered. */
export function PatientDetailsForm({ mode, initialPhone, otp, onMode, onBack }: {
  mode: Exclude<OtpPurpose, "login">; initialPhone: string; otp: PatientOtp;
  onMode: (mode: Exclude<OtpPurpose, "login">) => void; onBack: () => void;
}) {
  const [phone, setPhone] = useState(initialPhone);
  const [name, setName] = useState("");
  const [sex, setSex] = useState("U");
  const [dob, setDob] = useState("");
  const [uhid, setUhid] = useState("");
  const [ticket, setTicket] = useState("");
  const [consent, setConsent] = useState(false);
  const register = mode === "register";
  function submit(event: FormEvent) {
    event.preventDefault();
    void otp.send(mode, otpPayload(mode, { phone, name, sex, dob, uhid, ticket, consent }));
  }
  function change() { setConsent(false); setTicket(""); otp.reset(); onMode(register ? "link" : "register"); }
  return <>
    <div className="auth-heading"><h1>{register ? "Create your account" : "Connect your hospital record"}</h1>
      <p>{register ? "For patients. Book visits and see your appointments online."
        : "Visit the registration desk with your ID to get a recovery ticket, then enter it here."}</p></div>
    <form className="auth-form" onSubmit={submit}>
      {register ? <>
        <label className="auth-field"><span>Full name</span><span className="auth-input-wrap">
          <input value={name} onChange={event => setName(event.target.value)} autoComplete="name" maxLength={200} required autoFocus /></span></label>
        <div className="auth-field-pair">
          <label className="auth-field"><span>Date of birth</span><span className="auth-input-wrap">
            <input type="date" value={dob} onChange={event => setDob(event.target.value)} autoComplete="bday" required /></span></label>
          <label className="auth-field"><span>Sex</span><span className="auth-input-wrap">
            <select value={sex} onChange={event => setSex(event.target.value)}><option value="U">Prefer not to say</option>
              <option value="F">Female</option><option value="M">Male</option><option value="O">Other</option></select></span></label>
        </div>
      </> : <>
        <label className="auth-field"><span>Hospital ID (UHID)</span><span className="auth-input-wrap">
          <input value={uhid} onChange={event => setUhid(event.target.value)} autoComplete="off" required autoFocus /></span></label>
        <label className="auth-field"><span>Recovery ticket</span><span className="auth-input-wrap">
          <input value={ticket} onChange={event => setTicket(event.target.value)} autoComplete="off" required /></span></label>
      </>}
      <label className="auth-field"><span>Mobile number</span><span className="auth-input-wrap">
        <input value={phone} onChange={event => setPhone(event.target.value)} inputMode="tel" autoComplete="tel"
          placeholder="98XXXXXXXX" required /></span></label>
      <label className="auth-consent"><input type="checkbox" checked={consent}
        onChange={event => setConsent(event.target.checked)} required /><span>I agree to the hospital privacy notice and portal consent.</span></label>
      {otp.error && <p id="sign-in-error" className="auth-error" role="alert">{otp.error}</p>}
      <button className="auth-submit" disabled={otp.busy || otp.retrySeconds > 0}>
        {otp.busy ? "Sending code…" : otp.retrySeconds ? `Try again in ${otp.retrySeconds}s` : "Send code"}</button>
    </form>
    <p className="auth-aside">{register ? "Been to this hospital before?" : "New to this hospital?"}{" "}
      <button type="button" className="auth-link" disabled={otp.busy} onClick={change}>{register ? "Connect your record" : "Create an account"}</button></p>
    <p className="auth-aside">Already have an account?{" "}
      <button type="button" className="auth-link" disabled={otp.busy} onClick={onBack}>Sign in</button></p>
  </>;
}
