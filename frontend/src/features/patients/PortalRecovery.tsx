import { useState, type FormEvent } from "react";
import { api } from "../../shared/api/client";

export function PortalRecovery({ patientId }: { patientId: string }) {
  const [open, setOpen] = useState(false);
  const [phone, setPhone] = useState("");
  const [reason, setReason] = useState("legacy_account");
  const [confirmed, setConfirmed] = useState(false);
  const [ticket, setTicket] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !confirmed) return;
    setBusy(true); setError("");
    try {
      const result = await api<{ recovery_ticket: string }>(`/api/v1/portal/recovery/${encodeURIComponent(patientId)}/`, {
        method: "POST", body: JSON.stringify({ phone, reason, in_person_verified: confirmed }),
      });
      setTicket(result.recovery_ticket);
      setPhone(""); setConfirmed(false);
    } catch (issue) { setError(issue instanceof Error ? issue.message : "Recovery authorization failed."); }
    finally { setBusy(false); }
  }
  function close() { setOpen(false); setTicket(""); setPhone(""); setConfirmed(false); setError(""); }
  return <section className="card">
    {!open ? <button type="button" className="button button-secondary" onClick={() => setOpen(true)}>Authorize portal recovery</button> : <>
      <h2>In-person portal recovery</h2>
      <p>Verify the patient's identity under hospital policy. The patient must still verify their mobile by OTP.</p>
      {ticket ? <><p>Hand this single-use ticket to the verified patient in person. They enter it under Link UHID.</p>
        <code className="portal-recovery-ticket">{ticket}</code>
        <button type="button" className="button button-secondary" onClick={close}>Done and hide ticket</button></> :
        <form className="patient-profile-form" onSubmit={event => void submit(event)}>
          <label>Patient mobile number<input value={phone} onChange={event => setPhone(event.target.value)} inputMode="tel" required /></label>
          <label>Recovery reason<select value={reason} onChange={event => setReason(event.target.value)}>
            <option value="legacy_account">Legacy account</option><option value="email_only">Email-only account</option>
            <option value="unverified_contact">Unverified contact</option><option value="identity_review">Identity review</option>
          </select></label>
          <label className="patient-check"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} required />
            I verified the patient's identity in person.</label>
          {error && <p role="alert">{error}</p>}
          <button className="button button-primary" disabled={busy || !confirmed}>{busy ? "Authorizing…" : "Issue recovery ticket"}</button>
          <button type="button" className="button button-secondary" onClick={close}>Cancel</button>
        </form>}
    </>}
  </section>;
}
