import { useCallback, useState } from "react";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, ConfirmDialog, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import {
  addSummaryNote, dischargePatient, fetchChecklist, fetchSummary, saveSummary, signSummary, tickChecklist,
  type AdmissionDetail, type ChecklistRow, type Outcome, type Summary, type SummarySections,
} from "./api";
import { LoadStatus, ReasonForm } from "./common";
import { useLoad, useSave } from "./hooks";
import { GatePassSlip } from "./LeavingPanel";
import { outcomeBlockers, outcomeChoices, OUTCOMES, SUMMARY_FIELDS, SUMMARY_LABELS } from "./presentation";

/** Checklist, summary, then how the patient leaves. Clearance and gate pass follow on their own screen. */
export default function DischargePanel({ data, canWrite, onChange, onReload }: {
  data: AdmissionDetail; canWrite: boolean; onChange: (data: AdmissionDetail) => void; onReload: () => void;
}) {
  const checklistFetcher = useCallback(() => fetchChecklist(data.id), [data.id]);
  const checklist = useLoad(checklistFetcher, "Could not load the checklist.");
  const admitted = data.status === "admitted";
  return <div className="er-stack">
    {data.gate_pass && <GatePassSlip pass={data.gate_pass} name={data.patient.name} uhid={data.patient.uhid} number={data.number} />}
    {data.discharge && <OutcomeCard data={data} />}
    <Card className="er-stack"><h2>Checklist</h2>
      <LoadStatus {...checklist} label="Loading the checklist…" />
      {checklist.data?.length === 0 && <p className="field-help">This hospital has not set up a checklist.</p>}
      {checklist.data && checklist.data.length > 0 && <ul className="er-results">{checklist.data.map((row) => <Tick key={row.item_id} row={row}
        canWrite={canWrite && admitted} admissionId={data.id} onChange={checklist.setData} />)}</ul>}
    </Card>
    <SummaryCard key={data.doctor_id} admissionId={data.id} onStatus={onReload} />
    {admitted && canWrite && <OutcomeForm data={data} checklist={checklist.data ?? []} onChange={onChange} />}
  </div>;
}

function Tick({ row, canWrite, admissionId, onChange }: { row: ChecklistRow; canWrite: boolean; admissionId: string; onChange: (rows: ChecklistRow[]) => void }) {
  const { busy, save, error } = useSave();
  return <li><label><input type="checkbox" checked={row.done} disabled={!canWrite || busy}
    onChange={(event) => { const { checked } = event.target; void save(async () => onChange(await tickChecklist(admissionId, row.item_id, checked))); }} />
    <span>{row.label}{!row.is_required && " (reminder)"}</span></label>
    {row.recorded_at && <span className="field-help">{row.recorded_by_name}, {formatHospitalDateTime(row.recorded_at)}{row.note && `: ${row.note}`}</span>}{error}</li>;
}

function SummaryCard({ admissionId, onStatus }: { admissionId: string; onStatus: () => void }) {
  const fetcher = useCallback(() => fetchSummary(admissionId), [admissionId]);
  const { data, setData, problem, reload } = useLoad(fetcher, "Could not load the discharge summary.");
  if (!data) return <Card className="er-stack"><h2>Discharge summary</h2><LoadStatus data={data} problem={problem} reload={reload} label="Loading the summary…" /></Card>;
  const change = (next: Summary) => { setData(next); onStatus(); };
  return <Card className="er-stack"><h2>Discharge summary</h2>
    {data.signed_at ? <SignedSummary admissionId={admissionId} data={data} onChange={change} />
      : data.can_write && data.sections ? <SummaryForm key={data.version} admissionId={admissionId} data={data} sections={data.sections} onChange={change} />
        : <p className="field-help">{data.version ? "The treating doctor is writing the summary." : "The treating doctor has not started the summary."} It appears here once signed.</p>}
  </Card>;
}

function SignedSummary({ admissionId, data, onChange }: { admissionId: string; data: Summary; onChange: (data: Summary) => void }) {
  const { busy, save, error } = useSave();
  const [count, setCount] = useState(0);
  return <>
    <p><Badge tone="success">Signed</Badge> {data.signed_by_name}, {formatHospitalDateTime(data.signed_at!)}</p>
    <dl className="er-facts">{SUMMARY_FIELDS.filter((field) => data.sections?.[field]).map((field) => <div key={field}><dt>{SUMMARY_LABELS[field]}</dt><dd>{data.sections![field]}</dd></div>)}</dl>
    {data.addenda.length > 0 && <><h3>Added after signing</h3><ul className="er-history">{data.addenda.map((row) => <li key={row.id}>{row.text}
      <span className="field-help">{row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}</span></li>)}</ul></>}
    {data.can_write && <ReasonForm key={count} label="Add to the signed summary" action="Add" maxLength={5000} busy={busy}
      onSubmit={(text) => void save(async () => { onChange(await addSummaryNote(admissionId, text)); setCount(count + 1); })} />}
    {error}
  </>;
}

function SummaryForm({ admissionId, data, sections, onChange }: { admissionId: string; data: Summary; sections: SummarySections; onChange: (data: Summary) => void }) {
  const [form, setForm] = useState<SummarySections>(sections);
  const [signing, setSigning] = useState(false);
  const { busy, save, error } = useSave();
  const changed = data.version === 0 || SUMMARY_FIELDS.some((field) => form[field] !== sections[field]);
  const store = async () => changed ? saveSummary(admissionId, data.version, form) : data;
  const fill = () => void save(async () => {
    const { assembled } = await fetchSummary(admissionId);
    if (assembled) setForm(Object.fromEntries(SUMMARY_FIELDS.map((field) => [field, form[field] || assembled[field]])) as SummarySections);
  });
  return <form className="ipd-summary" onSubmit={(event) => { event.preventDefault(); void save(async () => { onChange(await store()); toast.success("Draft saved."); }); }}>
    <p className="field-help">{data.version ? `Draft, version ${data.version}.` : "Filled from this admission's record. Nothing is saved yet."} Check every line: only what was recorded is copied, and laboratory results are not included.</p>
    {SUMMARY_FIELDS.map((field) => <label key={field}>{SUMMARY_LABELS[field]}<textarea className="text-input" rows={field === "course" ? 6 : 3} maxLength={20000}
      value={form[field]} onChange={(event) => setForm({ ...form, [field]: event.target.value })} /></label>)}
    {error}
    <div className="ipd-actions"><Button type="submit" variant="secondary" disabled={busy || !changed}>Save draft</Button>
      <Button type="button" variant="quiet" disabled={busy} onClick={fill}>Fill empty sections from the record</Button>
      <Button type="button" disabled={busy} onClick={() => setSigning(true)}>Sign summary</Button></div>
    <ConfirmDialog open={signing} title="Sign the discharge summary?" description="It is locked under your name. Later you can only add to it." confirmLabel="Sign" confirmDisabled={busy}
      onCancel={() => setSigning(false)} onConfirm={() => { setSigning(false); void save(async () => {
        const saved = await store();
        try { onChange(await signSummary(admissionId, saved.version)); toast.success("Summary signed."); }
        catch (reason) { onChange(saved); toast.error("The draft is saved, but it is not signed."); throw reason; }
      }); }} />
  </form>;
}

function OutcomeCard({ data }: { data: AdmissionDetail }) {
  const row = data.discharge!;
  return <Card className="er-stack"><h2>{OUTCOMES[row.kind]}</h2><dl className="er-facts er-facts-row">
    {row.note && <div><dt>Note</dt><dd>{row.note}</dd></div>}
    {row.referred_to && <div><dt>Referred to</dt><dd>{row.referred_to}</dd></div>}
    {row.signed_by_name && <div><dt>Risks explained, signed by</dt><dd>{row.signed_by_name} ({row.signed_by_relation})</dd></div>}
    {row.died_at && <div><dt>Time of death</dt><dd>{formatHospitalDateTime(row.died_at)}</dd></div>}
    {row.last_seen_at && <div><dt>Last seen</dt><dd>{formatHospitalDateTime(row.last_seen_at)}</dd></div>}
    <div><dt>Recorded</dt><dd>{row.recorded_by_name}, {formatHospitalDateTime(row.at)}</dd></div>
    <div><dt>Bill and gate pass</dt><dd>{data.gate_pass ? `Gate pass ${data.gate_pass.number}` : row.kind === "absconded" ? "No gate pass is issued"
      : data.clearance ? `Exception by ${data.clearance.recorded_by_name}; gate pass not issued yet` : "Gate pass not issued yet"}</dd></div>
  </dl></Card>;
}

const NOTE_LABELS: Record<Outcome, string> = {
  discharge: "Note (optional)", lama: "Why is the patient leaving?", refer: "Why is the patient referred?", death: "Cause of death", absconded: "What is known?",
};
const EMPTY = { note: "", referred_to: "", risks_explained: false, signed_by_name: "", signed_by_relation: "", at: "" };

function OutcomeForm({ data, checklist, onChange }: { data: AdmissionDetail; checklist: ChecklistRow[]; onChange: (data: AdmissionDetail) => void }) {
  const [kind, setKind] = useState<Outcome | "">("");
  const [form, setForm] = useState(EMPTY);
  const [confirming, setConfirming] = useState(false);
  const { busy, save, error } = useSave();
  const set = (change: Partial<typeof EMPTY>) => setForm({ ...form, ...change });
  const blockers = kind ? outcomeBlockers(kind, checklist, data.summary_status === "signed") : [];
  function submit() {
    if (!kind) return;
    setConfirming(false);
    const extra: Record<Outcome, Record<string, unknown>> = {
      discharge: {}, refer: { referred_to: form.referred_to }, death: { died_at: hospitalTimeToIso(form.at) }, absconded: { last_seen_at: hospitalTimeToIso(form.at) },
      lama: { risks_explained: form.risks_explained, signed_by_name: form.signed_by_name, signed_by_relation: form.signed_by_relation },
    };
    void save(async () => { onChange(await dischargePatient(data.id, { kind, note: form.note, ...extra[kind] })); toast.success("Recorded. The bed needs cleaning."); });
  }
  return <Card className="er-stack"><h2>The patient is leaving</h2>
    {!data.is_my_patient && <p className="field-help">Only the treating doctor can discharge, refer or record a death.</p>}
    <form className="er-stack" onSubmit={(event) => { event.preventDefault(); setConfirming(true); }}>
      <label className="er-field">How does the stay end?<SelectInput required value={kind} onChange={(event) => setKind(event.target.value as Outcome | "")}>
        <option value="">Choose</option>{outcomeChoices(data.is_my_patient).map((key) => <option key={key} value={key}>{OUTCOMES[key]}</option>)}</SelectInput></label>
      {blockers.length > 0 && <FeedbackMessage kind="notice">Still to do: {blockers.join("; ")}.</FeedbackMessage>}
      {kind && blockers.length === 0 && <>
        {kind === "refer" && <label className="er-field">Referred to<TextInput required maxLength={200} value={form.referred_to} onChange={(event) => set({ referred_to: event.target.value })} /></label>}
        <label className="er-field">{NOTE_LABELS[kind]}<textarea className="text-input" rows={3} required={kind !== "discharge"} maxLength={5000} value={form.note} onChange={(event) => set({ note: event.target.value })} /></label>
        {kind === "lama" && <>
          <label className="check-option"><input type="checkbox" required checked={form.risks_explained} onChange={(event) => set({ risks_explained: event.target.checked })} />The risks of leaving were explained</label>
          <label className="er-field">Form signed by<TextInput required maxLength={200} value={form.signed_by_name} onChange={(event) => set({ signed_by_name: event.target.value })} /></label>
          <label className="er-field">Relation to the patient<TextInput required maxLength={60} placeholder="e.g. self, father" value={form.signed_by_relation} onChange={(event) => set({ signed_by_relation: event.target.value })} /></label></>}
        {(kind === "death" || kind === "absconded") && <label className="er-field">{kind === "death" ? "Time of death" : "Last seen"}<TextInput type="datetime-local" required value={form.at} onChange={(event) => set({ at: event.target.value })} /></label>}
        <div><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Review and record"}</Button></div>
      </>}
      {error}
    </form>
    <ConfirmDialog open={confirming} title={kind ? `${OUTCOMES[kind]}: end ${data.patient.name}'s stay?` : ""} confirmLabel="End the stay" confirmDisabled={busy}
      description="This cannot be undone. The bed is freed for cleaning, active medicines are stopped and the bed time is charged." onConfirm={submit} onCancel={() => setConfirming(false)} />
  </Card>;
}
