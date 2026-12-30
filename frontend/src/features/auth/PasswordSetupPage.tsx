import { useEffect, useState, type FormEvent } from "react";
import { ArrowLeft, KeyRound, LockKeyhole, ShieldCheck } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { routes } from "../../app/routePaths";
import { AuthLayout } from "./AuthLayout";
import { useAuth } from "./AuthProvider";
import { passwordsMatch } from "./credentialPresentation";

function SetupField({ label, value, onChange }: {
  label: string; value: string; onChange: (value: string) => void;
}) {
  const [visible, setVisible] = useState(false);
  const inputId = `setup-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return <div className="auth-field">
    <label htmlFor={inputId}>{label}</label>
    <span className="auth-input-wrap">
      <LockKeyhole aria-hidden="true" />
      <input id={inputId} type={visible ? "text" : "password"} autoComplete="new-password" required aria-required="true"
        value={value} onChange={event => onChange(event.target.value)}
        placeholder={label === "New password" ? "Enter a new password" : "Re-enter your password"} />
      <button className="password-toggle" type="button" aria-pressed={visible}
        aria-label={`${visible ? "Hide" : "Show"} ${label.toLowerCase()}`}
        onClick={() => setVisible(!visible)}>{visible ? "Hide" : "Show"}</button>
    </span>
  </div>;
}

export function PasswordSetupPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const { completePasswordSetup } = useAuth();
  // Keep the authorization in memory. Reset links use a fragment and never send it to the server in the URL.
  const [token, setToken] = useState(() =>
    (location.state as { setupAuthorization?: string } | null)?.setupAuthorization
      ?? new URLSearchParams(window.location.hash.slice(1)).get("token") ?? "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (window.location.hash || location.state) {
      window.history.replaceState({ ...window.history.state, usr: null }, "", window.location.pathname);
    }
  }, [location.state]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !token) return;
    setError("");
    if (!passwordsMatch(password, confirm)) {
      setError("The passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await completePasswordSetup(token, password);
      setToken("");
      setPassword("");
      setConfirm("");
      navigate(routes.home, { replace: true });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not set your password.");
    } finally {
      setBusy(false);
    }
  }

  return <AuthLayout panelClass="auth-panel-setup" footerLabel="Secure staff access">
    <div className="setup-context"><span><KeyRound size={17} aria-hidden="true" /></span> Staff account security</div>
    <div className="auth-heading">
      <span className="auth-welcome">PASSWORD SETUP</span>
      <h2>Create your password</h2>
      <p>Choose a secure password to finish setting up your hospital account.</p>
    </div>
    {token ? <form className="auth-form" onSubmit={event => void submit(event)}>
        <SetupField label="New password" value={password} onChange={setPassword} />
        <SetupField label="Confirm password" value={confirm} onChange={setConfirm} />
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button className="auth-submit" type="submit" disabled={busy}>
          {busy ? "Setting password…" : <>Set password <span aria-hidden="true">→</span></>}
        </button>
      </form> : <p className="auth-error" role="alert">
        This setup link is missing or no longer available. Sign in with your invitation or contact your administrator for a new link.
      </p>}
    {token && <div className="auth-security-note"><ShieldCheck aria-hidden="true" />
      <span><strong>Secure password setup</strong><small>Use a strong password unique to your HMS account.</small></span>
    </div>}
    <button className="setup-back" type="button" onClick={() => navigate(routes.login, { replace: true })}>
      <ArrowLeft size={16} aria-hidden="true" /> Back to sign in
    </button>
  </AuthLayout>;
}
