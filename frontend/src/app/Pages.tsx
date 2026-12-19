import { Link, useNavigate } from "react-router-dom";
import { useState, type FormEvent } from "react";
import { useAuth } from "../features/auth/AuthProvider";
import { changePassword, setupPassword } from "../features/auth/api";
import { routes } from "./routePaths";
import { Button, Card, TextInput } from "../shared/components/ui";
import FeedbackMessage from "../shared/components/FeedbackMessage";

export function UnauthorizedPage() { return <main className="shell"><section className="card"><h1>Access not available</h1><p>Your account does not have permission for this page at the selected facility.</p><Link to={routes.home}>Return to home</Link></section></main>; }
export function NotFoundPage() { return <main className="shell"><section className="card"><h1>Page not found</h1><p>The requested HMS page does not exist.</p><Link to={routes.home}>Return to home</Link></section></main>; }
export function PasswordChangeRequiredPage() {
  const { signOut, reloadUser } = useAuth(); const navigate = useNavigate();
  const [current, setCurrent] = useState(""); const [next, setNext] = useState(""); const [confirm, setConfirm] = useState(""); const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) { event.preventDefault(); setError(""); if (next !== confirm) { setError("The new passwords do not match."); return; } setBusy(true); try { await changePassword(current, next); await reloadUser(); navigate(routes.home, { replace: true }); } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not change password"); } finally { setBusy(false); } }
  return <main className="shell"><Card><h1>Password change required</h1><p>Set a new password before continuing to HMS.</p>{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}<form className="form-grid" onSubmit={(event) => void submit(event)}><label>Current password<TextInput type="password" autoComplete="current-password" required value={current} onChange={(event) => setCurrent(event.target.value)} /></label><label>New password<TextInput type="password" autoComplete="new-password" required value={next} onChange={(event) => setNext(event.target.value)} /></label><label>Confirm new password<TextInput type="password" autoComplete="new-password" required value={confirm} onChange={(event) => setConfirm(event.target.value)} /></label><Button disabled={busy}>{busy ? "Updating…" : "Change password"}</Button></form><Button type="button" variant="quiet" onClick={() => void signOut()}>Sign out</Button></Card></main>;
}

export function PasswordSetupPage() {
  const token = new URLSearchParams(window.location.hash.slice(1)).get("token") ?? ""; const navigate = useNavigate();
  const [password, setPassword] = useState(""); const [confirm, setConfirm] = useState(""); const [error, setError] = useState(""); const [done, setDone] = useState(false); const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) { event.preventDefault(); setError(""); if (!token) { setError("This password setup link is missing its token."); return; } if (password !== confirm) { setError("The passwords do not match."); return; } setBusy(true); try { await setupPassword(token, password); setDone(true); window.history.replaceState(window.history.state, "", window.location.pathname); } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not set password"); } finally { setBusy(false); } }
  return <main className="shell"><Card><h1>{done ? "Password set" : "Set your HMS password"}</h1><p>{done ? "Your account is ready. Sign in with your username and the password you just set." : "Choose a secure password for your hospital account."}</p>{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}{!done && <form className="form-grid" onSubmit={(event) => void submit(event)}><label>New password<TextInput type="password" autoComplete="new-password" required value={password} onChange={(event) => setPassword(event.target.value)} /></label><label>Confirm password<TextInput type="password" autoComplete="new-password" required value={confirm} onChange={(event) => setConfirm(event.target.value)} /></label><Button disabled={busy}>{busy ? "Setting password…" : "Set password"}</Button></form>}<Button type="button" variant="secondary" onClick={() => navigate(routes.login)}>{done ? "Go to sign in" : "Back to sign in"}</Button></Card></main>;
}
