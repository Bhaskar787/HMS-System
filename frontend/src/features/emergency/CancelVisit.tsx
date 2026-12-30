import { useState } from "react";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, TextInput } from "../../shared/components/ui";
import { errorText } from "../emr/api";
import { cancelVisit } from "./api";

/** For a visit registered by mistake. The server refuses once any care is recorded. */
export default function CancelVisit({ visitId, onCancelled }: { visitId: string; onCancelled: () => void }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  async function submit() {
    setBusy(true); setProblem("");
    try { await cancelVisit(visitId, reason); onCancelled(); }
    catch (cause) { setProblem(errorText(cause, "Could not cancel the visit.")); setBusy(false); }
  }
  if (!open) return <div><Button type="button" variant="quiet" onClick={() => setOpen(true)}>Registered by mistake?</Button></div>;
  return <form className="er-stack" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
    <p className="field-help">Only possible before any care is recorded. The visit and its registration charge are cancelled; the patient record stays.</p>
    <div className="er-inline-form"><label>Why is this visit a mistake?<TextInput required autoFocus maxLength={200} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
      <Button type="submit" variant="danger" disabled={busy || !reason.trim()}>Cancel this visit</Button>
      <Button type="button" variant="quiet" disabled={busy} onClick={() => setOpen(false)}>Keep it</Button></div>
    {problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage>}
  </form>;
}
