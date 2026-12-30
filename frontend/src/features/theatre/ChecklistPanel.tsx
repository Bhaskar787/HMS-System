import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { confirmStage, fetchSetup, type Answer, type Stage } from "./api";
import type { PanelProps } from "./OperationPage";
import { ANSWERS, checklistProblem, nextStage, STAGES, type Draft } from "./presentation";

/** Pre-op, sign-in, time-out and sign-out, always in this order. */
export default function ChecklistPanel({ data, onChange, canRecord, isDoctor }: PanelProps & { canRecord: boolean; isDoctor: boolean }) {
  const next = nextStage(data);
  const done = (stage: Stage) => data.checklists.find((row) => row.stage === stage && row.booking_version === data.booking_version);
  return <div className="er-stack">
    <ol className="ot-stages">{STAGES.map((stage) => {
      const record = done(stage.key);
      return <li key={stage.key} className={record ? "ot-done" : stage.key === next ? "ot-now" : ""}><strong>{stage.title}</strong><span>{stage.when}</span>
        <span>{record ? `Confirmed by ${record.recorded_by_name}, ${formatHospitalDateTime(record.at)}` : stage.key === next ? "Next" : "Not done"}</span></li>;
    })}</ol>
    {data.status === "postponed" && <p className="field-help">Give the operation a new time first. Then the pre-op checklist can be done.</p>}
    {next && !canRecord && <p className="field-help">Theatre staff confirm the next checklist.</p>}
    {next && canRecord && <StageForm key={`${next}-${data.booking_version}`} data={data} onChange={onChange} stage={next} isDoctor={isDoctor} />}
    {data.checklists.length > 0 && <Card className="er-stack"><h2>Confirmed checklists</h2>
      {[...data.checklists].reverse().map((record) => <article key={record.id} className="ipd-note">
        <strong>{STAGES.find((stage) => stage.key === record.stage)?.title}</strong>
        {record.booking_version !== data.booking_version && <span><Badge>For an earlier booking</Badge></span>}
        <span className="field-help">{record.recorded_by_name}, {formatHospitalDateTime(record.at)}</span>
        <ul className="er-history">{record.answers.map((row) => <li key={row.id}><span>{row.label}: <strong>{ANSWERS[row.answer]}</strong>{row.answer === "no" && row.is_required && " (required)"}</span>{row.note && <span>{row.note}</span>}</li>)}</ul>
        {record.note && <span>Note: {record.note}</span>}
      </article>)}</Card>}
  </div>;
}

function StageForm({ data, onChange, stage, isDoctor }: PanelProps & { stage: Stage; isDoctor: boolean }) {
  const { data: setup, problem, reload } = useLoad(fetchSetup, "Could not load the checklist.");
  const [draft, setDraft] = useState<Draft>({});
  const [at, setAt] = useState("");
  const [note, setNote] = useState("");
  const { busy, save, error } = useSave();
  const info = STAGES.find((row) => row.key === stage)!;
  if (!setup) return <Card><LoadStatus data={setup} problem={problem} reload={reload} label="Loading the checklist…" /></Card>;
  const lines = setup.checklist.filter((row) => row.stage === stage && row.is_active);
  const emergencyDoctor = data.urgency === "emergency" && isDoctor;
  const missing = checklistProblem(lines, draft, stage, emergencyDoctor);
  const needsConsent = (stage === "sign_in" || stage === "time_out") && data.consent_problem;
  const set = (id: string, change: Partial<Draft[string]>) => setDraft({ ...draft, [id]: { ...(draft[id] ?? { answer: "", note: "" }), ...change } });
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(async () => onChange(await confirmStage(data.id, {
      stage, at: hospitalTimeToIso(at), note, answers: lines.map((line) => ({ line_id: line.id, ...draft[line.id] })),
    }))).then((done) => { if (done) toast.success(`${info.title} confirmed.`); });
  }
  return <Card className="er-stack"><h2>{info.title}: {info.when.toLowerCase()}</h2>
    {needsConsent && <FeedbackMessage kind="error">{data.consent_problem}</FeedbackMessage>}
    <form className="er-stack" onSubmit={submit}>
      <div className="ot-lines">{lines.map((line) => {
        const { answer = "", note: lineNote = "" } = draft[line.id] ?? {};
        return <fieldset key={line.id} className="ot-line"><legend>{line.label}{!line.is_required && " (reminder)"}</legend>
          <div className="ipd-actions">{(Object.keys(ANSWERS) as Answer[]).map((key) => <label key={key}><input type="radio" name={line.id} checked={answer === key} onChange={() => set(line.id, { answer: key })} />{ANSWERS[key]}</label>)}</div>
          {answer && answer !== "yes" && <label className="er-field">Note<TextInput required maxLength={300} value={lineNote} onChange={(event) => set(line.id, { note: event.target.value })} /></label>}
        </fieldset>;
      })}</div>
      <div className="er-inline-form"><label>Time, if not now<TextInput type="datetime-local" value={at} onChange={(event) => setAt(event.target.value)} /></label>
        <label>Note (optional)<TextInput maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} /></label></div>
      {missing && <p className="field-help">{missing}</p>}
      {error}
      <div><Button type="submit" disabled={busy || Boolean(missing) || Boolean(needsConsent)}>{busy ? "Saving…" : `Confirm ${info.title.toLowerCase()} in my name`}</Button></div>
    </form>
  </Card>;
}
