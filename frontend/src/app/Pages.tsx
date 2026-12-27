import { toast } from "sonner";
import { Link, useNavigate } from "react-router-dom";
import { useState, type FormEvent } from "react";
import { useAuth } from "../features/auth/AuthProvider";
import { changePassword } from "../features/auth/api";
import { passwordsMatch } from "../features/auth/credentialPresentation";
import { routes } from "./routePaths";
import { Button, Card, TextInput } from "../shared/components/ui";
import FeedbackMessage from "../shared/components/FeedbackMessage";

function PasswordField({ label, value, onChange, autoComplete }: {
  label: string; value: string; onChange: (value: string) => void; autoComplete: "current-password" | "new-password";
}) {
  const [visible, setVisible] = useState(false);
  return <label>{label}<span className="auth-input-wrap">
    <TextInput type={visible ? "text" : "password"} autoComplete={autoComplete} required value={value}
      onChange={(event) => onChange(event.target.value)} />
    <button type="button" className="password-toggle" aria-pressed={visible}
      aria-label={`${visible ? "Hide" : "Show"} ${label.toLowerCase()}`} onClick={() => setVisible(!visible)}>
      {visible ? "Hide" : "Show"}
    </button>
  </span></label>;
}

export function UnauthorizedPage() { return <main className="shell"><section className="card"><h1>Access not available</h1><p>Your account does not have permission for this page at the selected facility.</p><Link to={routes.home}>Return to home</Link></section></main>; }
export function NotFoundPage() { return <main className="shell"><section className="card"><h1>Page not found</h1><p>The requested HMS page does not exist.</p><Link to={routes.home}>Return to home</Link></section></main>; }
export function PasswordChangeRequiredPage() {
  const { signOut } = useAuth(); const navigate = useNavigate();
  const [current, setCurrent] = useState(""); const [next, setNext] = useState(""); const [confirm, setConfirm] = useState(""); const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) { event.preventDefault(); setError(""); if (!passwordsMatch(next, confirm)) { setError("The new passwords do not match."); return; } setBusy(true); try { await changePassword(current, next); const result = signOut(); navigate(routes.login, { replace: true }); await result.catch(() => toast.error("Signed out locally. Server revocation could not be confirmed.")); } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not change password"); } finally { setBusy(false); } }
  return <main className="shell"><Card><h1>Password change required</h1><p>Set a new password, then sign in again to continue to HMS.</p>{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}<form className="form-grid" onSubmit={(event) => void submit(event)}><PasswordField label="Current password" autoComplete="current-password" value={current} onChange={setCurrent} /><PasswordField label="New password" autoComplete="new-password" value={next} onChange={setNext} /><PasswordField label="Confirm new password" autoComplete="new-password" value={confirm} onChange={setConfirm} /><Button disabled={busy}>{busy ? "Updating…" : "Change password"}</Button></form><Button type="button" variant="quiet" onClick={() => void signOut().catch(() => toast.error("Signed out locally. Server revocation could not be confirmed."))}>Sign out</Button></Card></main>;
}
