import { useEffect, useRef, useState, type FormEvent } from "react";
import { applyCorrection, fetchCorrectionHistory, previewCorrection, type CorrectionChanges, type CorrectionHistory, type CorrectionPreview, type PatientDetail, type RegistrationOptions } from "./api";
import { correctionNeedsPassword } from "./patientCorrectionRules";
import { Button, Card } from "../../shared/components/ui";
import FeedbackMessage from "../../shared/components/FeedbackMessage";

type Props = { patient: PatientDetail; options: RegistrationOptions | null; permissions: string[]; onSaved: (patient: PatientDetail) => void; onCancel: () => void };


export function PatientCorrectionPanel({ patient, options, permissions, onSaved, onCancel }: Props) {
  const [mode, setMode] = useState("details");
  const [name, setName] = useState(patient.name);
  const [local, setLocal] = useState(patient.name_local);
  const [sex, setSex] = useState(patient.sex);
  const [dob, setDob] = useState(patient.dob ?? "");
  const [estimated, setEstimated] = useState(patient.dob_is_estimated);
  const [category, setCategory] = useState(patient.category_id?.toString() ?? "");
  const [reason, setReason] = useState("");
  const [contactId, setContactId] = useState("");
  const [identifierId, setIdentifierId] = useState("");
  const [identifierKind, setIdentifierKind] = useState("national_id");
  const [issuer, setIssuer] = useState("");
  const [value, setValue] = useState("");
  const [addressKind, setAddressKind] = useState("permanent");
  const [province, setProvince] = useState("");
  const [district, setDistrict] = useState("");
  const [localLevel, setLocalLevel] = useState("");
  const [ward, setWard] = useState("");
  const [street, setStreet] = useState("");
  const [review, setReview] = useState<{ changes: CorrectionChanges; preview: CorrectionPreview; reason: string } | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submitting = useRef(false);
  const can = (permission: string) => permissions.includes(permission);
  function changes(): CorrectionChanges {
    if (mode === "contact") return { contact: { id: Number(contactId), value } };
    if (mode === "identifier") return { identifier: { ...(identifierId ? { id: Number(identifierId) } : {}), kind: identifierKind, issuer, value } };
    if (mode === "address") return { address: { kind: addressKind, province: province ? Number(province) : null,
      district: district ? Number(district) : null, local_level: localLevel ? Number(localLevel) : null,
      ward_no: ward ? Number(ward) : null, street } };
    const result: CorrectionChanges = {};
    if (name !== patient.name) result.name = name;
    if (local !== patient.name_local) result.name_local = local;
    if (sex !== patient.sex) result.sex = sex;
    if (dob !== (patient.dob ?? "")) result.dob = dob || null;
    if (estimated !== patient.dob_is_estimated) result.dob_is_estimated = estimated;
    if ((category ? Number(category) : null) !== patient.category_id) result.category = category ? Number(category) : null;
    return result;
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting.current) return;
    const next = changes();
    if (!Object.keys(next).length) { setError("Change at least one field."); return; }
    submitting.current = true; setBusy(true); setError("");
    try {
      const preview = await previewCorrection(patient.id, next, reason.trim());
      setReview({ changes: next, preview, reason: reason.trim() });
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Could not prepare correction."); }
    finally { submitting.current = false; setBusy(false); }
  }
  async function confirm(event: FormEvent) {
    event.preventDefault();
    if (!review || submitting.current) return;
    submitting.current = true; setBusy(true); setError("");
    try {
      const updated = await applyCorrection(patient.id, review.changes, review.reason,
        review.preview.confirmation ?? undefined, password || undefined);
      setPassword(""); onSaved(updated);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Correction could not be saved. Review again.");
      setReview(null); setPassword("");
    } finally { submitting.current = false; setBusy(false); }
  }
  function changeMode(next: string) { setMode(next); setValue(""); setError(""); }
  return <Card className="patient-profile-section">
    <h2>Correct patient information</h2>
    <p>UUID and UHID are permanent. Corrections retain the original history.</p>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    {review ? <form className="patient-profile-form" onSubmit={event => void confirm(event)}>
      <h3>Review {review.preview.patient_uhid}</h3>
      {Object.entries(review.preview.values).map(([field, item]) => <p key={field}>{field.replaceAll("_", " ")} · {String(item.previous ?? "Not recorded")} → {String(item.proposed ?? "Not recorded")}</p>)}
      {review.preview.dependencies.map(item => <p key={item}>{item}</p>)}
      <p>Reason: {review.reason}</p>
      {correctionNeedsPassword(review.changes) && <label>Current password<input type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)}/></label>}
      <div className="patient-profile-actions"><Button disabled={busy || !review.preview.confirmation || (correctionNeedsPassword(review.changes) && !password)}>{busy ? "Saving…" : "Confirm correction"}</Button>
        <Button type="button" variant="secondary" disabled={busy} onClick={() => { setReview(null); setPassword(""); }}>Back to edit</Button></div>
    </form> : <form className="patient-profile-form" onSubmit={event => void submit(event)}>
      <label>Correction type<select value={mode} onChange={e => changeMode(e.target.value)}>
        <option value="details">Demographics</option><option value="address">Address</option>
        {can("registration.correct_patient_contact") && <option value="contact">Contact</option>}
        {can("registration.correct_patient_identifier") && <option value="identifier">Identifier</option>}
      </select></label>
      {mode === "details" && <>
        <label>Full name<input value={name} disabled={!can("registration.correct_patient")} onChange={e => setName(e.target.value)}/></label>
        <label>Local-language name<input value={local} disabled={!can("registration.correct_patient")} onChange={e => setLocal(e.target.value)}/></label>
        <label>Sex<select value={sex} disabled={!can("registration.correct_patient")} onChange={e => setSex(e.target.value as PatientDetail["sex"])}>
          {["M","F","O","U"].map(s => <option key={s} value={s}>{s}</option>)}</select></label>
        <label>Date of birth<input type="date" value={dob} disabled={!can("registration.correct_patient")} onChange={e => setDob(e.target.value)}/></label>
        <label><input type="checkbox" checked={estimated} disabled={!can("registration.correct_patient")} onChange={e => setEstimated(e.target.checked)}/> Estimated date</label>
        <label>Category<select value={category} disabled={!options} onChange={e => setCategory(e.target.value)}><option value="">No category</option>
          {options?.categories.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
      </>}
      {mode === "contact" && <>
        <p>Changing a login contact revokes ownership verification and sessions. Assisted verification and trusted OTP are required.</p>
        <label>Current contact<select required value={contactId} onChange={e => setContactId(e.target.value)}><option value="">Select contact</option>
          {patient.contacts.filter(c => c.is_current).map(c => <option key={c.id} value={c.id}>{c.kind} · {c.value}</option>)}</select></label>
        <label>Replacement contact<input required value={value} onChange={e => setValue(e.target.value)}/></label>
      </>}
      {mode === "identifier" && <>
        <p>Conflicting identifiers require review. This action never merges patients.</p>
        <label>Identifier to correct<select value={identifierId} onChange={e => {
          setIdentifierId(e.target.value); const item = patient.identifiers.find(i => String(i.id) === e.target.value);
          if (item) { setIdentifierKind(item.kind); setIssuer(item.issuer); }
        }}><option value="">Add identifier</option>{patient.identifiers.filter(i => i.is_active).map(i =>
          <option key={i.id} value={i.id}>{i.kind} · ••••{i.value_last4}</option>)}</select></label>
        <label>Type<select value={identifierKind} onChange={e => setIdentifierKind(e.target.value)}>
          {["citizenship","national_id","passport","hib","ssf","corporate","legacy"].map(k => <option key={k}>{k}</option>)}</select></label>
        <label>Issuer<input value={issuer} onChange={e => setIssuer(e.target.value)}/></label>
        <label>Identifier number<input required autoComplete="off" value={value} onChange={e => setValue(e.target.value)}/></label>
      </>}
      {mode === "address" && <>
        <label>Address type<select value={addressKind} onChange={e => setAddressKind(e.target.value)}><option value="permanent">Permanent</option><option value="temporary">Temporary</option></select></label>
        <label>Province<select value={province} onChange={e => { setProvince(e.target.value); setDistrict(""); setLocalLevel(""); }}><option value="">Select</option>
          {options?.provinces.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        <label>District<select value={district} onChange={e => { setDistrict(e.target.value); setLocalLevel(""); }}><option value="">Select</option>
          {options?.districts.filter(d => String(d.province_id) === province).map(d => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label>Local level<select value={localLevel} onChange={e => setLocalLevel(e.target.value)}><option value="">Select</option>
          {options?.local_levels.filter(l => String(l.district_id) === district).map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
        <label>Ward<input type="number" min="1" max="99" value={ward} onChange={e => setWard(e.target.value)}/></label>
        <label>Street<input value={street} onChange={e => setStreet(e.target.value)}/></label>
      </>}
      <label>Correction reason<textarea required minLength={8} maxLength={500} value={reason} onChange={e => setReason(e.target.value)}/></label>
      <div className="patient-profile-actions"><Button disabled={busy}>{busy ? "Preparing…" : "Review correction"}</Button>
        <Button type="button" variant="secondary" disabled={busy} onClick={onCancel}>Cancel</Button></div>
    </form>}
  </Card>;
}

export function PatientCorrectionHistory({ patientId }: { patientId: string }) {
  const [rows, setRows] = useState<CorrectionHistory[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    void fetchCorrectionHistory(patientId).then(data => { if (active) setRows(data); })
      .catch((failure: unknown) => { if (active) setError(failure instanceof Error ? failure.message : "History unavailable."); });
    return () => { active = false; };
  }, [patientId]);
  return <Card className="patient-profile-section"><h2>Correction history</h2>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    {rows?.length === 0 && <p>No corrections recorded.</p>}
    {rows?.map(row => <div className="patient-record-entry" key={row.version}>
      <strong>Version {row.version} · {row.fields.join(", ")}</strong><p>{row.reason}</p>
      <p>{row.actor} · {new Date(row.created_at).toLocaleString()}</p>
      {Object.entries(row.changes).map(([field, change]) => <p key={field}>{field} · {JSON.stringify(change)}</p>)}
    </div>)}
  </Card>;
}
