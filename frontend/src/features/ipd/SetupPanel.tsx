import { useCallback, useState, type FormEvent, type ReactNode } from "react";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { addPlace, changePlace, fetchBoard, fetchSetup, saveChargeRule, type ChargeRule, type ChargeUnit, type PlaceKind } from "./api";
import { LoadStatus } from "./common";
import { useLoad, useSave } from "./hooks";
import { ruleText } from "./presentation";

/** Bed charging, classes, wards, rooms, beds and the discharge checklist. Nothing is preset. */
export default function SetupPanel() {
  const fetcher = useCallback(() => Promise.all([fetchSetup(), fetchBoard()]), []);
  const { data, problem, reload } = useLoad(fetcher, "Could not load the setup.");
  const { busy, save, error } = useSave();
  const [setup, beds] = data ?? [];
  const run = async (task: () => Promise<unknown>) => { const done = await save(task); if (done) reload(); return done; };
  const add = (kind: PlaceKind) => (body: Record<string, unknown>) => run(() => addPlace(kind, body));
  const toggle = (kind: PlaceKind, row: { id: string; is_active: boolean }) => <Button type="button" variant="quiet" className="button-sm" disabled={busy}
    onClick={() => void run(() => changePlace(kind, row.id, { is_active: !row.is_active }))}>{row.is_active ? "Take out of use" : "Put back in use"}</Button>;
  if (!setup || !beds) return <LoadStatus data={data} problem={problem} reload={reload} label="Loading setup…" />;
  const rooms = setup.wards.flatMap((ward) => ward.rooms.map((room) => ({ ...room, label: `${ward.name}, room ${room.code}` })));
  const classes = setup.bed_classes.filter((row) => row.is_active);
  return <div className="er-stack">
    {error}
    <LoadStatus data={data} problem={problem} reload={reload} label="" />
    <ChargeRuleCard current={setup.charge_rule} busy={busy} onSave={(rule) => run(() => saveChargeRule(rule))} />
    <Section title="Bed classes" empty="No classes yet. Bed time is charged by class, for example general or cabin." form={<AddForm action="Add class" fields={[["code", "Code"], ["name", "Name"]]} busy={busy} onAdd={add("bed-classes")} />}
      rows={setup.bed_classes.map((row) => <Row key={row.id} name={row.name} detail={row.code} active={row.is_active}>{toggle("bed-classes", row)}</Row>)} />
    <Section title="Wards" empty="No wards yet." form={<AddForm action="Add ward" fields={[["code", "Code"], ["name", "Name"]]} busy={busy} onAdd={add("wards")} />}
      rows={setup.wards.map((row) => <Row key={row.id} name={row.name} detail={`${row.code} · ${row.rooms.length} room${row.rooms.length === 1 ? "" : "s"}`} active />)} />
    {setup.wards.length > 0 && <Section title="Rooms" empty="No rooms yet." form={<AddForm action="Add room" fields={[["code", "Room number or code"]]} busy={busy} onAdd={add("rooms")}
      choices={[{ name: "ward_id", label: "Ward", options: setup.wards.map((row) => [row.id, row.name]) }]} />}
      rows={rooms.map((row) => <Row key={row.id} name={row.label} detail={row.name} active />)} />}
    {rooms.length > 0 && classes.length > 0 && <Section title="Beds" empty="No beds yet." form={<AddForm action="Add bed" fields={[["code", "Bed number or code"]]} busy={busy} onAdd={add("beds")}
      choices={[{ name: "room_id", label: "Room", options: rooms.map((row) => [row.id, row.label]) }, { name: "bed_class_id", label: "Class", options: classes.map((row) => [row.id, row.name]) }]} />}
      rows={beds.map((row) => <Row key={row.id} name={`${row.ward}, room ${row.room}, bed ${row.code}`} detail={row.bed_class} active={row.is_active}>{toggle("beds", row)}</Row>)} />}
    <Section title="Discharge checklist" empty="No lines yet. Without them, only the signed summary is needed for a discharge."
      form={<AddForm action="Add line" fields={[["label", "What must be checked"]]} busy={busy} onAdd={(body) => add("checklist-items")({ ...body, position: setup.checklist.length + 1 })}
        choices={[{ name: "is_required", label: "Must be done?", options: [["true", "Yes, before discharge"], ["false", "No, a reminder only"]] }]} />}
      rows={setup.checklist.map((row) => <Row key={row.id} name={row.label} detail={row.is_required ? "Required" : "Reminder"} active={row.is_active}>{toggle("checklist-items", row)}</Row>)} />
  </div>;
}

export function Section({ title, empty, rows, form }: { title: string; empty: string; rows: ReactNode[]; form: ReactNode }) {
  return <Card className="er-stack"><h2>{title}</h2>{rows.length ? <ul className="er-results">{rows}</ul> : <p className="field-help">{empty}</p>}{form}</Card>;
}

export function Row({ name, detail, active, children }: { name: string; detail: string; active: boolean; children?: ReactNode }) {
  return <li><span><strong>{name}</strong> {detail}</span><span className="ipd-actions">{!active && <Badge>Out of use</Badge>}{children}</span></li>;
}

export function AddForm({ action, fields, choices = [], busy, onAdd }: {
  action: string; fields: [string, string][]; choices?: { name: string; label: string; options: [string, string][] }[];
  busy: boolean; onAdd: (body: Record<string, unknown>) => Promise<boolean>;
}) {
  const [form, setForm] = useState<Record<string, string>>({});
  async function submit(event: FormEvent) {
    event.preventDefault();
    // Keep the chosen ward, room and class, so several beds can be added one after another.
    if (await onAdd(form)) setForm(Object.fromEntries(choices.map((choice) => [choice.name, form[choice.name]])));
  }
  return <form className="er-inline-form" onSubmit={(event) => void submit(event)}>
    {choices.map((choice) => <label key={choice.name}>{choice.label}<SelectInput required value={form[choice.name] ?? ""} onChange={(event) => setForm({ ...form, [choice.name]: event.target.value })}>
      <option value="">Choose</option>{choice.options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</SelectInput></label>)}
    {fields.map(([name, label]) => <label key={name}>{label}<TextInput required maxLength={name === "code" ? 20 : name === "label" ? 200 : 100} value={form[name] ?? ""} onChange={(event) => setForm({ ...form, [name]: event.target.value })} /></label>)}
    <Button type="submit" disabled={busy}>{action}</Button>
  </form>;
}

function ChargeRuleCard({ current, busy, onSave }: { current: ChargeRule | null; busy: boolean; onSave: (rule: ChargeRule) => Promise<boolean> }) {
  const [unit, setUnit] = useState<ChargeUnit | "">("");
  const [cutoff, setCutoff] = useState("");
  const [move, setMove] = useState<"first" | "last" | "">("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (unit && move && await onSave({ unit, move_rule: move, cutoff_hour: unit === "day_cutoff" ? Number(cutoff) : null })) { setUnit(""); setMove(""); setCutoff(""); }
  }
  return <Card className="er-stack"><h2>How bed time is charged</h2>
    {current ? <p>{ruleText(current)}</p> : <FeedbackMessage kind="notice">Nobody can be admitted until the hospital chooses this. The system does not assume a rule.</FeedbackMessage>}
    <form className="er-inline-form" onSubmit={(event) => void submit(event)}>
      <label>Count<SelectInput required value={unit} onChange={(event) => setUnit(event.target.value as ChargeUnit | "")}><option value="">Choose</option>
        <option value="day_cutoff">Days, with a cut-off hour</option><option value="day_24h">Periods of 24 hours from admission</option><option value="hour">Hours from admission</option></SelectInput></label>
      {unit === "day_cutoff" && <label>A new day starts at (hour, 0 to 23)<TextInput type="number" required min={0} max={23} value={cutoff} onChange={(event) => setCutoff(event.target.value)} /></label>}
      <label>When a patient changes class<SelectInput required value={move} onChange={(event) => setMove(event.target.value as "first" | "last" | "")}><option value="">Choose</option>
        <option value="first">Count the class at the start of that period</option><option value="last">Count the class at the end of that period</option></SelectInput></label>
      <Button type="submit" disabled={busy}>{current ? "Change" : "Save"}</Button>
    </form>
    <p className="field-help">A change applies to admissions from now on. Patients already admitted keep the rule they came in under.</p>
  </Card>;
}
