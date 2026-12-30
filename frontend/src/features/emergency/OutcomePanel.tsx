import { useEffect, useState } from "react";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, ConfirmDialog, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { errorText } from "../emr/api";
import { closeVisit, fetchSettings, type Department, type Outcome, type VisitDetail } from "./api";
import { hospitalTimeToIso, OUTCOMES } from "./presentation";

const SUMMARY: Record<Outcome, string> = {
  discharge: "Discharge advice", admit: "Why does the patient need admission?", refer: "Why is the patient referred?",
  lama: "Why is the patient leaving?", death: "Cause of death",
};
const EMPTY = { summary: "", follow_up: "", department_id: "", referred_to: "", risks_explained: false, signed_by_name: "", signed_by_relation: "", died_at: "", brought_dead: false };

/** How the visit ends. Recorded once; the bed is freed and nothing more can be added. */
export default function OutcomePanel({ visit, canWrite, onClosed }: { visit: VisitDetail; canWrite: boolean; onClosed: (visit: VisitDetail) => void }) {
  const [kind, setKind] = useState<Outcome | "">("");
  const [form, setForm] = useState(EMPTY);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const set = (change: Partial<typeof EMPTY>) => setForm({ ...form, ...change });

  useEffect(() => {
    if (kind !== "admit") return;
    let active = true;
    fetchSettings().then((data) => { if (active) setDepartments(data.departments); })
      .catch((reason) => { if (active) setProblem(errorText(reason, "Could not load departments.")); });
    return () => { active = false; };
  }, [kind]);

  async function save() {
    if (!kind) return;
    setConfirming(false); setBusy(true); setProblem("");
    const extra: Record<Outcome, Record<string, unknown>> = {
      discharge: { follow_up: form.follow_up }, admit: { department_id: Number(form.department_id) }, refer: { referred_to: form.referred_to },
      lama: { risks_explained: form.risks_explained, signed_by_name: form.signed_by_name, signed_by_relation: form.signed_by_relation },
      death: { died_at: hospitalTimeToIso(form.died_at), brought_dead: form.brought_dead },
    };
    try { onClosed(await closeVisit(visit.id, { kind, summary: form.summary, ...extra[kind] })); }
    catch (reason) { setProblem(errorText(reason, "Could not record the outcome.")); }
    finally { setBusy(false); }
  }

  if (visit.disposition) {
    const row = visit.disposition;
    return <section className="card er-stack" aria-labelledby="outcome-heading">
      <h2 id="outcome-heading">Outcome: {OUTCOMES[row.kind]}</h2>
      <dl className="er-facts">
        <div><dt>{SUMMARY[row.kind]}</dt><dd>{row.summary}</dd></div>
        {row.follow_up && <div><dt>Follow-up</dt><dd>{row.follow_up}</dd></div>}
        {row.referred_to && <div><dt>Referred to</dt><dd>{row.referred_to}</dd></div>}
        {visit.admission_request && <div><dt>Admission request</dt><dd>{visit.admission_request.department_name}, {visit.admission_request.status === "pending" ? "waiting" : visit.admission_request.status === "accepted" ? `admitted as ${visit.admission_request.admission_number}` : `cancelled: ${visit.admission_request.cancel_reason}`}</dd></div>}
        {row.kind === "lama" && <div><dt>Risks explained, signed by</dt><dd>{row.signed_by_name} ({row.signed_by_relation})</dd></div>}
        {row.died_at && <div><dt>Time of death</dt><dd>{formatHospitalDateTime(row.died_at)}{row.brought_dead ? " (brought dead)" : ""}</dd></div>}
        <div><dt>Recorded</dt><dd>{row.recorded_by_name}, {formatHospitalDateTime(row.decided_at)}</dd></div>
      </dl>
    </section>;
  }
  if (!canWrite) return null;

  const choices = (Object.keys(OUTCOMES) as Outcome[]).filter((key) => visit.is_my_patient || key === "lama");
  return <section className="card er-stack" aria-labelledby="outcome-heading">
    <h2 id="outcome-heading">Outcome</h2>
    {!visit.is_my_patient && <p className="field-help">Only the treating doctor can discharge, admit, refer or record a death.</p>}
    <form className="er-stack" onSubmit={(event) => { event.preventDefault(); setConfirming(true); }}>
      <label className="er-field">How does the visit end?<SelectInput required value={kind} onChange={(event) => { setKind(event.target.value as Outcome | ""); setProblem(""); }}>
        <option value="">Choose an outcome</option>{choices.map((key) => <option key={key} value={key}>{OUTCOMES[key]}</option>)}
      </SelectInput></label>
      {kind && <label className="er-field">{SUMMARY[kind]}<textarea className="text-input" required rows={3} maxLength={5000} value={form.summary} onChange={(event) => set({ summary: event.target.value })} /></label>}
      {kind === "discharge" && <label className="er-field">Follow-up (optional)<TextInput maxLength={300} value={form.follow_up} onChange={(event) => set({ follow_up: event.target.value })} /></label>}
      {kind === "admit" && <label className="er-field">Admit to<SelectInput required value={form.department_id} onChange={(event) => set({ department_id: event.target.value })}>
        <option value="">Choose a department</option>{departments.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>}
      {kind === "refer" && <label className="er-field">Referred to<TextInput required maxLength={200} value={form.referred_to} onChange={(event) => set({ referred_to: event.target.value })} /></label>}
      {kind === "lama" && <>
        <label className="check-option"><input type="checkbox" required checked={form.risks_explained} onChange={(event) => set({ risks_explained: event.target.checked })} />The risks of leaving were explained</label>
        <label className="er-field">Form signed by<TextInput required maxLength={200} value={form.signed_by_name} onChange={(event) => set({ signed_by_name: event.target.value })} /></label>
        <label className="er-field">Relation to the patient<TextInput required maxLength={60} placeholder="e.g. self, father" value={form.signed_by_relation} onChange={(event) => set({ signed_by_relation: event.target.value })} /></label>
      </>}
      {kind === "death" && <>
        <label className="er-field">Time of death<TextInput type="datetime-local" required value={form.died_at} onChange={(event) => set({ died_at: event.target.value })} /></label>
        <label className="check-option"><input type="checkbox" checked={form.brought_dead} onChange={(event) => set({ brought_dead: event.target.checked })} />Brought dead</label>
      </>}
      {problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage>}
      {kind && <div><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Review and close visit"}</Button></div>}
    </form>
    <ConfirmDialog open={confirming} title={kind ? `${OUTCOMES[kind]}: close ${visit.patient.name}'s visit?` : ""}
      description={`This cannot be undone. ${visit.bed ? `Bed ${visit.bed.code} is freed. ` : ""}Triage, vitals and prescriptions can no longer be added.`}
      confirmLabel="Close visit" confirmDisabled={busy} onConfirm={() => void save()} onCancel={() => setConfirming(false)} />
  </section>;
}
