import { useState } from "react";
import { CalendarDays, ShieldCheck, UserRound } from "lucide-react";
import { PortalAuthPage } from "../portal/PortalPages";

type LoginPageProps = {
  facility: string;
  onFacilityChange: (value: string) => void;
  onSubmit: (username: string, password: string) => Promise<void>;
  audience: "staff" | "patient";
  onAudienceChange: (audience: "staff" | "patient") => void;
  externalError?: string | null;
};

export default function LoginPage({ facility, onFacilityChange, onSubmit, audience, onAudienceChange, externalError }: LoginPageProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await onSubmit(username, password);
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Login failed";
      setError(message.includes("No active account found")
        ? "Sign-in failed. Use your staff username (not your email) and password. Ask your administrator to check that your login is active and that password setup is complete."
        : message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-screen">
      <section className="auth-story" aria-label="Hospital Management System">
        <div className="auth-brand">
          <span className="auth-brand-mark" aria-hidden="true">
            <svg viewBox="0 0 40 40" fill="none"><rect width="40" height="40" rx="13" fill="currentColor" /><path d="M18 9h4v9h9v4h-9v9h-4v-9H9v-4h9V9Z" fill="#123B47" /></svg>
          </span>
          <span><strong>HMS</strong><small>Hospital Management System</small></span>
        </div>
        <div className="auth-story-copy">
          <span className="auth-kicker"><span /> CONNECTED CARE OPERATIONS</span>
          <h1>One place for every step of care.</h1>
          <p>Bring your teams together around a clear patient record, coordinated appointments, and secure access at every facility.</p>
        </div>
        <div className="auth-preview" aria-hidden="true">
          <div className="preview-topline"><span className="preview-dot" /> ONE CONNECTED WORKSPACE<span className="preview-date">SECURE STAFF ACCESS</span></div>
          <div className="preview-row"><span className="preview-icon"><UserRound size={17} strokeWidth={1.8}/></span><span><strong>Patient access</strong><small>Registration and records</small></span><span className="preview-check" aria-hidden="true">✓</span></div>
          <div className="preview-row"><span className="preview-icon"><CalendarDays size={17} strokeWidth={1.8}/></span><span><strong>Appointments</strong><small>Schedules and queues</small></span><span className="preview-count">P1</span></div>
          <div className="preview-row preview-row-muted"><span className="preview-icon"><ShieldCheck size={18} strokeWidth={1.8}/></span><span><strong>Secure by role</strong><small>Access matched to your work</small></span><span className="preview-check" aria-hidden="true">✓</span></div>
        </div>
        <p className="auth-story-footer">BUILT FOR THE PEOPLE WHO CARE FOR PEOPLE</p>
      </section>

      <section className={`auth-panel ${audience === "patient" ? "auth-panel-patient" : ""}`}>
        <div className="auth-mobile-brand">
          <span className="auth-brand-mark" aria-hidden="true"><svg viewBox="0 0 40 40" fill="none"><rect width="40" height="40" rx="13" fill="currentColor" /><path d="M18 9h4v9h9v4h-9v9h-4v-9H9v-4h9V9Z" fill="#123B47" /></svg></span>
          <span><strong>HMS</strong><small>Hospital Management System</small></span>
        </div>
        <div className="auth-form-wrap">
          <div className="login-audience-switch" role="group" aria-label="Choose sign-in type"><button type="button" className={audience === "staff" ? "is-active" : ""} aria-pressed={audience === "staff"} onClick={() => onAudienceChange("staff")}>Staff</button><button type="button" className={audience === "patient" ? "is-active" : ""} aria-pressed={audience === "patient"} onClick={() => onAudienceChange("patient")}>Patient</button></div>
          {audience === "patient" ? <PortalAuthPage /> : <>
          <div className="auth-heading"><span className="auth-welcome">STAFF PORTAL</span><h2>Welcome back</h2><p>Sign in with your hospital account to continue.</p></div>
          <form className="auth-form" onSubmit={(event) => void submit(event)}>
            <label className="auth-field"><span>Facility code</span><span className="auth-input-wrap">
              <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 17V6.5L10 3l7 3.5V17M7 17v-4h6v4M7 8h.01M10 8h.01M13 8h.01M7 10.5h.01M10 10.5h.01M13 10.5h.01" /></svg>
              <input value={facility} onChange={(event) => onFacilityChange(event.target.value.toUpperCase())} placeholder="e.g. A01" autoComplete="off" required aria-describedby="facility-help" />
            </span><small id="facility-help">Enter the code for the hospital or branch you work at.</small></label>
            <label className="auth-field"><span>Username</span><span className="auth-input-wrap">
              <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="6.5" r="3" /><path d="M4 17c.4-3 2.4-4.5 6-4.5s5.6 1.5 6 4.5" /></svg>
              <input value={username} onChange={(event) => setUsername(event.target.value)} placeholder="Your staff username" autoComplete="username" required />
            </span></label>
            <label className="auth-field"><span>Password</span><span className="auth-input-wrap">
              <svg viewBox="0 0 20 20" aria-hidden="true"><rect x="4" y="8.5" width="12" height="9" rx="2" /><path d="M6.5 8.5V6a3.5 3.5 0 0 1 7 0v2.5M10 12v2" /></svg>
              <input type={showPassword ? "text" : "password"} value={password} onChange={(event) => setPassword(event.target.value)} placeholder="Enter your password" autoComplete="current-password" required />
              <button className="password-toggle" type="button" onClick={() => setShowPassword((visible) => !visible)} aria-label={showPassword ? "Hide password" : "Show password"} aria-pressed={showPassword}>{showPassword ? "Hide" : "Show"}</button>
            </span></label>
            {(error ?? externalError) && <p className="auth-error" role="alert">{error ?? externalError}</p>}
            <button className="auth-submit" type="submit" disabled={busy}>{busy ? <><span className="auth-spinner" /> Verifying your access…</> : <>Sign in securely <span aria-hidden="true">→</span></>}</button>
          </form>
          <div className="auth-security-note"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.5 16 5v4.7c0 3.7-2.5 6.4-6 7.8-3.5-1.4-6-4.1-6-7.8V5l6-2.5Z" /><path d="m7.5 9.8 1.7 1.7 3.5-3.6" /></svg><span><strong>Private staff access</strong><small>Your permissions are checked for this facility.</small></span></div>
          <p className="auth-help">Need help signing in? Contact your hospital administrator.</p>
          </>}
        </div>
        <footer className="auth-footer"><span>© 2026 Hospital Management System</span><span>{audience === "staff" ? "Authorized staff only" : "Private patient access"}</span></footer>
      </section>
    </main>
  );
}
