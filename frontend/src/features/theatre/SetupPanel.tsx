import { useState, type FormEvent } from "react";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, Card, TextInput } from "../../shared/components/ui";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { AddForm, Row, Section } from "../ipd/SetupPanel";
import { addSetup, changeSetup, fetchSetup, saveChargeRule, type SetupKind } from "./api";
import { STAGES } from "./presentation";

/** Theatres, procedures, checklists and theatre time. Nothing is preset. */
export default function SetupPanel() {
  const { data, problem, reload } = useLoad(fetchSetup, "Could not load the setup.");
  const { busy, save, error } = useSave();
  const run = async (task: () => Promise<unknown>) => { const done = await save(task); if (done) reload(); return done; };
  const toggle = (kind: SetupKind, row: { id: string; is_active: boolean }) => <Button type="button" variant="quiet" className="button-sm" disabled={busy}
    onClick={() => void run(() => changeSetup(kind, row.id, { is_active: !row.is_active }))}>{row.is_active ? "Take out of use" : "Put back in use"}</Button>;
  if (!data) return <LoadStatus data={data} problem={problem} reload={reload} label="Loading setup…" />;
  return <div className="er-stack">
    {error}
    <LoadStatus data={data} problem={problem} reload={reload} label="" />
    {data.missing.length > 0 && <FeedbackMessage kind="notice">Before the first booking, set up: {data.missing.join("; ")}.</FeedbackMessage>}
    <TimeCard minutes={data.charge_rule?.block_minutes ?? null} busy={busy} onSave={(minutes) => run(() => saveChargeRule(minutes))} />
    {([["theatres", "Theatres", "theatre", data.theatres], ["procedures", "Procedures", "procedure", data.procedures]] as const).map(([kind, title, word, rows]) =>
      <Section key={kind} title={title} empty={`No ${title.toLowerCase()} yet.`} form={<AddForm action={`Add ${word}`} fields={[["code", "Code"], ["name", "Name"]]} busy={busy} onAdd={(body) => run(() => addSetup(kind, body))} />}
        rows={rows.map((row) => <Row key={row.id} name={row.name} detail={row.code} active={row.is_active}>{toggle(kind, row)}</Row>)} />)}
    {STAGES.map((stage) => {
      const lines = data.checklist.filter((row) => row.stage === stage.key);
      return <Section key={stage.key} title={`${stage.title}: ${stage.when.toLowerCase()}`} empty="No lines yet. The hospital writes its own; at least one is needed."
        form={<AddForm action="Add line" fields={[["label", "What must be confirmed"]]} busy={busy} onAdd={(body) => run(() => addSetup("checklist-lines", { ...body, stage: stage.key, position: lines.length + 1 }))}
          choices={[{ name: "is_required", label: "Must it be done?", options: [["true", "Yes, a no stops the patient"], ["false", "No, a reminder only"]] }]} />}
        rows={lines.map((row) => <Row key={row.id} name={row.label} detail={row.is_required ? "Required" : "Reminder"} active={row.is_active}>{toggle("checklist-lines", row)}</Row>)} />;
    })}
  </div>;
}

function TimeCard({ minutes, busy, onSave }: { minutes: number | null; busy: boolean; onSave: (minutes: number) => Promise<boolean> }) {
  const [value, setValue] = useState("");
  async function submit(event: FormEvent) { event.preventDefault(); if (await onSave(Number(value))) setValue(""); }
  return <Card className="er-stack"><h2>How theatre time is counted</h2>
    <p>{minutes ? `In started blocks of ${minutes} minute${minutes === 1 ? "" : "s"}, from entering to leaving the theatre.` : "Not chosen yet. The system does not assume a rule."}</p>
    <form className="er-inline-form" onSubmit={(event) => void submit(event)}>
      <label>Minutes in one block<TextInput type="number" required min={1} max={480} value={value} onChange={(event) => setValue(event.target.value)} /></label>
      <Button type="submit" disabled={busy}>{minutes ? "Change" : "Save"}</Button>
    </form>
    <p className="field-help">A change applies to bookings from now on.</p>
  </Card>;
}
