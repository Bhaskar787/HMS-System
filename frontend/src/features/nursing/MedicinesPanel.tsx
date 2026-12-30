import { useCallback, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import { ROUTE_OPTIONS } from "../emr/api";
import { LoadStatus, ReasonForm } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { fetchChart, recordDose, stopOrder, type ChartRow, type Dose, type DoseOutcome } from "./api";
import OrderForm from "./OrderForm";
import { canRecordUntimed, DOSE_OUTCOMES, doseNeedsReason, scheduleText, slotIsOpen } from "./presentation";

type Target = { slot: string | null; corrects: Dose | null };

/** The medication chart (MAR) for one day: every order, its dose times and all its records. */
export default function MedicinesPanel({ admissionId, isOpen, canRecord, canOrder, canStop }: {
  admissionId: string; isOpen: boolean; canRecord: boolean; canOrder: boolean; canStop: boolean;
}) {
  const [date, setDate] = useState("");
  const [ordering, setOrdering] = useState(false);
  const fetcher = useCallback(() => fetchChart(admissionId, date), [admissionId, date]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load the medication chart.", true);
  return <div className="er-stack">
    <Card className="er-stack"><div className="ipd-bar"><h2>Medication chart</h2>
      <label>Day<TextInput type="date" value={date || data?.date || ""} onChange={(event) => setDate(event.target.value)} /></label></div>
      {canOrder && !ordering && <div><Button type="button" onClick={() => setOrdering(true)}>Order a medicine</Button></div>}
      {ordering && <OrderForm admissionId={admissionId} onClose={() => setOrdering(false)} onSaved={() => { setOrdering(false); reload(); }} />}
      <LoadStatus data={data} problem={problem} reload={reload} label="Loading the chart…" />
      {data?.orders.length === 0 && <p className="field-help">No medicines ordered. The treating doctor orders them here.</p>}
      {data?.orders.map((row) => <OrderCard key={row.order.id} row={row} canRecord={canRecord} isOpen={isOpen} canStop={canStop} onChanged={reload} />)}
    </Card>
  </div>;
}

function OrderCard({ row, canRecord, isOpen, canStop, onChanged }: { row: ChartRow; canRecord: boolean; isOpen: boolean; canStop: boolean; onChanged: () => void }) {
  const [target, setTarget] = useState<Target | null>(null);
  const [stopping, setStopping] = useState(false);
  const { busy, save, error } = useSave();
  const { order } = row;
  const record = canRecord && isOpen;
  const slot = (time: string, outcome: DoseOutcome | "", due: boolean, withDate: boolean) => {
    const label = `${withDate ? formatHospitalDateTime(time) : formatHospitalTime(time)}${outcome ? ` · ${DOSE_OUTCOMES[outcome]}` : due ? " · Due" : ""}`;
    return <li key={time}>{record && slotIsOpen(outcome)
      ? <Button type="button" variant="secondary" className={`ipd-slot ${due ? "ipd-due" : ""}`} onClick={() => setTarget({ slot: time, corrects: null })}>{label}</Button>
      : <span className={`ipd-slot ${due ? "ipd-due" : ""}`}>{label}</span>}</li>;
  };
  return <article className={`ipd-order ${row.needs_second_nurse ? "ipd-alert" : ""} ${order.status === "stopped" ? "ipd-stopped" : ""}`} aria-label={order.drug_name}>
    <div className="er-who"><strong>{order.drug_name} {order.strength}</strong>
      <span>{order.dose} · {ROUTE_OPTIONS.find(([key]) => key === order.route)?.[1]} · {scheduleText(order)}</span>
      {order.instructions && <span>{order.instructions}</span>}
      <span className="field-help">Ordered by {order.prescriber_name} ({[order.prescriber_council, order.prescriber_registration_no].filter(Boolean).join(" ")}), from {formatHospitalDateTime(order.starts_at)}{order.ends_at && ` to ${formatHospitalDateTime(order.ends_at)}`}</span></div>
    <div className="ipd-actions">{row.needs_second_nurse && <Badge tone="warning">High alert: two nurses</Badge>}{order.is_controlled && <Badge tone="warning">Controlled</Badge>}
      {order.status === "stopped" && <Badge>Stopped</Badge>}</div>
    {order.status === "stopped" && order.stopped_at && <p className="field-help">Stopped by {order.stopped_by_name}, {formatHospitalDateTime(order.stopped_at)}: {order.stop_reason}</p>}
    {row.overdue.length > 0 && <><p>Not recorded on earlier days</p><ul className="ipd-slots">{row.overdue.map((time) => slot(time, "", true, true))}</ul></>}
    {row.slots.length > 0 && <ul className="ipd-slots">{row.slots.map((item) => slot(item.scheduled_for, item.outcome, item.is_due, false))}</ul>}
    {order.schedule === "times" && row.slots.length === 0 && <p className="field-help">No dose times on this day.</p>}
    <div className="ipd-actions">
      {record && canRecordUntimed(row) && !target && <Button type="button" variant="secondary" onClick={() => setTarget({ slot: null, corrects: null })}>Record a dose</Button>}
      {canStop && order.status === "active" && !stopping && <Button type="button" variant="quiet" onClick={() => setStopping(true)}>Stop this medicine</Button>}
    </div>
    {stopping && <ReasonForm label="Why is it stopped?" action="Stop" danger busy={busy} onCancel={() => setStopping(false)}
      onSubmit={(reason) => void save(() => stopOrder(order.id, reason)).then((done) => { if (done) { setStopping(false); onChanged(); } })} />}
    {error}
    {target && <DoseForm key={`${target.slot}-${target.corrects?.id}`} row={row} target={target} onClose={() => setTarget(null)} onSaved={() => { setTarget(null); onChanged(); }} onStale={onChanged} />}
    {row.records.length > 0 && <details><summary>All records ({row.records.length})</summary><ul className="er-history">{row.records.map((dose) => <li key={dose.id} className={dose.corrected ? "ipd-corrected" : ""}>
      <span>{DOSE_OUTCOMES[dose.outcome]}{dose.dose_given && ` ${dose.dose_given}`}, {formatHospitalDateTime(dose.acted_at)}{dose.scheduled_for && ` (due ${formatHospitalDateTime(dose.scheduled_for)})`}{dose.reason && `: ${dose.reason}`}</span>
      <span className="field-help">{dose.recorded_by_name}{dose.verified_by_name && `, verified by ${dose.verified_by_name}`}</span>
      <span className="ipd-actions">{dose.corrected && <Badge tone="warning">Corrected</Badge>}{dose.corrects_id && <Badge tone="info">Correction</Badge>}
        {canRecord && !dose.corrected && dose.outcome !== "error" && <Button type="button" variant="quiet" className="button-sm" onClick={() => setTarget({ slot: dose.scheduled_for, corrects: dose })}>Correct</Button>}</span>
    </li>)}</ul></details>}
  </article>;
}

function DoseForm({ row, target, onClose, onSaved, onStale }: { row: ChartRow; target: Target; onClose: () => void; onSaved: () => void; onStale: () => void }) {
  const { order } = row;
  const { corrects } = target;
  // What this nurse saw when they opened the form: a dose recorded since then stops the save.
  const [seen] = useState(row.record_count);
  const stale = seen !== row.record_count;
  const [outcome, setOutcome] = useState<DoseOutcome | "">(corrects ? "error" : "");
  const [form, setForm] = useState({ dose: order.dose, at: "", reason: "", username: "", password: "" });
  const set = (change: Partial<typeof form>) => setForm({ ...form, ...change });
  const { busy, save, error } = useSave();
  const given = outcome === "given";
  const second = given && row.needs_second_nurse;
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!outcome) return;
    void save(() => recordDose(order.id, {
      outcome, seen_records: seen, scheduled_for: target.slot, acted_at: hospitalTimeToIso(form.at), reason: form.reason,
      ...(given ? { dose_given: form.dose } : {}), ...(corrects ? { corrects_id: corrects.id } : {}),
      ...(second ? { second_nurse: { username: form.username, password: form.password } } : {}),
    })).then((done) => { if (done) { toast.success("Recorded."); onSaved(); } else { set({ password: "" }); onStale(); } });
  }
  return <form className="ipd-dose-form" onSubmit={submit} autoComplete="off">
    <strong>{corrects ? `Correct the record of ${formatHospitalDateTime(corrects.acted_at)}` : `Record ${order.drug_name}${target.slot ? `, due ${formatHospitalDateTime(target.slot)}` : ""}`}</strong>
    {stale && <p className="error" role="alert">A dose of this medicine was recorded while this form was open. Close it and check the chart.</p>}
    <div className="er-inline-form">
      <label>What happened?<SelectInput required value={outcome} onChange={(event) => setOutcome(event.target.value as DoseOutcome | "")}><option value="">Choose</option>
        {(Object.keys(DOSE_OUTCOMES) as DoseOutcome[]).filter((key) => key !== "error" || corrects).map((key) => <option key={key} value={key}>{DOSE_OUTCOMES[key]}</option>)}</SelectInput></label>
      {given && <label>Dose given<TextInput required maxLength={50} value={form.dose} onChange={(event) => set({ dose: event.target.value })} /></label>}
      <label>Time, if not {corrects ? "the same" : "now"}<TextInput type="datetime-local" value={form.at} onChange={(event) => set({ at: event.target.value })} /></label>
      {outcome && doseNeedsReason(outcome, corrects) && <label>Reason<TextInput required maxLength={300} value={form.reason} onChange={(event) => set({ reason: event.target.value })} /></label>}
    </div>
    {second && <fieldset className="er-inline-form ipd-second"><legend>A second nurse, from any department of this hospital, checks the medicine, dose and patient, then signs in here themselves</legend>
      <label>Second nurse's username<TextInput required autoComplete="off" maxLength={150} value={form.username} onChange={(event) => set({ username: event.target.value })} /></label>
      <label>Second nurse's password<TextInput required type="password" autoComplete="new-password" maxLength={128} value={form.password} onChange={(event) => set({ password: event.target.value })} /></label></fieldset>}
    {error}
    <div className="ipd-actions"><Button type="submit" disabled={busy || stale || !outcome}>{busy ? "Saving…" : "Save"}</Button><Button type="button" variant="quiet" disabled={busy} onClick={onClose}>Close</Button></div>
  </form>;
}
