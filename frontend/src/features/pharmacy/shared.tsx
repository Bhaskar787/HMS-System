import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge } from "../../shared/components/ui";
import type { AllergyRecord, PatientSummary, SafetyCheck, WitnessCredentials } from "./api";

const ATTENTION: SafetyCheck["status"][] = ["not_recorded", "not_configured", "partial", "recorded"];

/** One safety check in words. A check with no rules behind it is a warning, never a tick. */
export function CheckLine({ label, check }: { label: string; check: SafetyCheck }) {
  const warn = ATTENTION.includes(check.status);
  return <li className={`rx-check ${warn ? "rx-check-warn" : ""}`}><strong>{label}</strong><span>{check.message}</span></li>;
}

export function PatientLine({ patient }: { patient: PatientSummary }) {
  const age = patient.age_years === null ? "age unknown" : `${patient.age_years} y${patient.dob_is_estimated ? " (estimated)" : ""}`;
  return <><strong>{patient.name}</strong><small>{patient.uhid} · {patient.sex} · {age}</small></>;
}

export function AllergyBadges({ allergies }: { allergies: AllergyRecord[] }) {
  const known = allergies.filter((row) => !row.none_known);
  if (!known.length) return null;
  return <p className="rx-allergies" role="note"><strong>Allergies:</strong> {known.map((row) =>
    <Badge key={row.id} tone="warning">{row.substance}{row.severity !== "unknown" ? ` (${row.severity})` : ""}{row.reaction ? `: ${row.reaction}` : ""}</Badge>)}</p>;
}

/** The second person types their own sign-in. It is sent once and never stored. */
export function WitnessFields({ value, onChange }: { value: WitnessCredentials; onChange: (next: WitnessCredentials) => void }) {
  return <fieldset className="rx-witness">
    <legend>Witness signature</legend>
    <p className="hint">Controlled drug: another pharmacist, a nurse or a doctor signs here with their own username and password.</p>
    <div className="form-grid">
      <label>Witness username<input autoComplete="off" value={value.username} onChange={(event) => onChange({ ...value, username: event.target.value })} /></label>
      <label>Witness password<input type="password" autoComplete="new-password" value={value.password} onChange={(event) => onChange({ ...value, password: event.target.value })} /></label>
    </div>
  </fieldset>;
}

export function Messages({ error, notice }: { error: string | null; notice?: string | null }) {
  return <>{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}{notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}</>;
}
