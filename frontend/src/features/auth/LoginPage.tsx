import { useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router-dom";
import { toast } from "sonner";
import { AuthLayout } from "./AuthLayout";
import { identifierKind, signInErrorMessage } from "./signInIdentifier";
import { PatientCodeForm, PatientDetailsForm } from "../portal/PortalAuthForm";
import { usePortalAuth } from "../portal/PortalProvider";
import { patientPortalOptions } from "../portal/portalPresentation";
import { usePatientOtp } from "../portal/usePatientOtp";

type LoginPageProps = {
  /** Staff sign-in. Rejects with the reason when it fails. */
  onStaffSignIn: (username: string, password: string) => Promise<void>;
  /** Called after a patient session is saved. */
  onPatientSignedIn: () => void;
  staffName: string | null;
  /** Where to send a signed-in patient who was asked to sign in again. */
  patientReturn: string | null;
};

const PATIENT_ACCESS_CLOSED = "Online access for patients isn’t open yet. Please contact the hospital registration desk.";

export default function LoginPage({ onStaffSignIn, onPatientSignedIn, staffName, patientReturn }: LoginPageProps) {
  const portal = usePortalAuth();
  const [step, setStep] = useState<"identify" | "password" | "register" | "link">("identify");
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [offerPassword, setOfferPassword] = useState(false);
  const otp = usePatientOtp(tokens => { portal.accept(tokens); onPatientSignedIn(); });

  const options = portal.capabilities ? patientPortalOptions(portal.capabilities) : null;
  const kind = identifierKind(identifier);
  const portalPending = kind === "mobile" && (!options || portal.status === "initializing");

  function go(next: typeof step) {
    otp.reset(); setError(""); setPassword(""); setShowPassword(false); setOfferPassword(false); setStep(next);
  }

  function identify(event: FormEvent) {
    event.preventDefault();
    setError(""); setOfferPassword(false);
    if (kind === "username") { go("password"); return; }
    // A staff username may look like a number, so the password step stays reachable.
    setOfferPassword(true);
    if (kind === "incomplete-mobile") { setError("Check your mobile number. It should have 10 digits, like 98XXXXXXXX."); return; }
    if (!options?.signIn) { setError(PATIENT_ACCESS_CLOSED); return; }
    void otp.send("login", { phone: identifier.trim() });
  }

  async function signIn(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(""); setBusy(true);
    try { await onStaffSignIn(identifier.trim(), password); }
    catch (reason) { setError(signInErrorMessage(reason)); }
    finally { setBusy(false); }
  }

  if (portal.patient && patientReturn) return <Navigate to={patientReturn} replace />;

  if (otp.active) return <AuthLayout>
    <PatientCodeForm otp={otp} onChange={otp.reset}
      onRegister={otp.purpose === "login" && options?.register ? () => go("register") : undefined} />
  </AuthLayout>;

  if ((step === "register" || step === "link") && options?.register) return <AuthLayout>
    <PatientDetailsForm key={step} mode={step} initialPhone={kind === "mobile" ? identifier.trim() : ""}
      otp={otp} onMode={go} onBack={() => go("identify")} />
  </AuthLayout>;

  if (step === "password") return <AuthLayout>
    <div className="auth-heading"><h1>Enter your password</h1>
      <p>Signing in as <strong>{identifier.trim()}</strong>{" "}
        <button type="button" className="auth-link" disabled={busy} onClick={() => go("identify")}>Change</button></p></div>
    <form className="auth-form" onSubmit={event => void signIn(event)}>
      <input className="sr-only" type="text" value={identifier.trim()} autoComplete="username" readOnly tabIndex={-1} aria-hidden="true" />
      <div className="auth-field"><label htmlFor="sign-in-password">Password</label><span className="auth-input-wrap">
        <input id="sign-in-password" type={showPassword ? "text" : "password"} value={password}
          onChange={event => setPassword(event.target.value)} autoComplete="current-password" required autoFocus
          aria-invalid={Boolean(error)} aria-describedby={error ? "sign-in-error" : "password-help"} />
        <button className="password-toggle" type="button" onClick={() => setShowPassword(visible => !visible)}
          aria-label={showPassword ? "Hide password" : "Show password"} aria-pressed={showPassword}>{showPassword ? "Hide" : "Show"}</button>
      </span><small id="password-help">First time here? Enter the 8-digit code from your invitation email.</small></div>
      {error && <p id="sign-in-error" className="auth-error" role="alert">{error}</p>}
      <button className="auth-submit" disabled={busy}>{busy ? <><span className="auth-spinner" /> Signing in…</> : "Sign in"}</button>
    </form>
    <p className="auth-aside">Forgot your password? Ask your hospital administrator to reset it.</p>
  </AuthLayout>;

  const message = error || otp.error;
  return <AuthLayout>
    <div className="auth-heading"><h1>Sign in</h1></div>
    {staffName && <p className="auth-session">Signed in as {staffName}. <Link to="/">Open workspace</Link></p>}
    {portal.patient && <p className="auth-session">Signed in as {portal.patient.name}. <Link to="/portal">Open patient portal</Link></p>}
    {portal.status === "restricted" && <div className="auth-error" role="alert">Your previous patient session could not be verified.{" "}
      <button type="button" className="auth-link" onClick={() => void portal.signOut()
        .catch(() => toast.error("Signed out locally. Server revocation could not be confirmed."))}>Sign out of it</button></div>}
    <form className="auth-form" onSubmit={identify}>
      <label className="auth-field"><span>Mobile number or username</span><span className="auth-input-wrap">
        <input value={identifier} onChange={event => { setIdentifier(event.target.value); setError(""); setOfferPassword(false); }}
          autoComplete="username" autoCapitalize="none" spellCheck={false} required autoFocus
          aria-invalid={Boolean(message)} aria-describedby={message ? "sign-in-error" : "identifier-help"} />
      </span><small id="identifier-help">Patients: your mobile number. Hospital staff: your username.</small></label>
      {message && <p id="sign-in-error" className="auth-error" role="alert">{message}</p>}
      <button className="auth-submit" disabled={otp.busy || portalPending || (kind === "mobile" && (otp.retrySeconds > 0 || portal.status === "restricted"))}>
        {otp.busy ? "Sending code…" : kind === "mobile" && otp.retrySeconds ? `Try again in ${otp.retrySeconds}s` : "Continue"}</button>
      {offerPassword && !otp.busy && <button type="button" className="auth-link" onClick={() => go("password")}>Hospital staff? Use a password instead</button>}
    </form>
    {options?.register && <p className="auth-aside">New patient?{" "}
      <button type="button" className="auth-link" onClick={() => go("register")}>Create an account</button></p>}
  </AuthLayout>;
}
