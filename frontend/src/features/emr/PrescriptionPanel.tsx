import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, ConfirmDialog, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import {
  cancelPrescription, errorText, fetchPrescriptions, FORM_OPTIONS, FREQUENCY_OPTIONS, issuePrescription, ROUTE_OPTIONS,
  suggestQuantity, type Frequency, type Prescription, type PrescriptionLine,
} from "./api";

const MAX_LINES = 20;

function emptyLine(): PrescriptionLine {
  return { drug_name: "", strength: "", form: "tablet", dose: "1 tablet", route: "oral", frequency: "BD",
    duration_days: 5, quantity: 10, instructions: "", controlled: false };
}

/**
 * Prescriptions for this visit. The doctor fills the lines and presses Issue
 * once; an issued prescription is never edited. A wrong one is cancelled with a reason and
 * a new one issued. Quantity is suggested from dose x frequency x days and can be changed.
 */
export default function PrescriptionPanel({ encounterId, canWrite }: { encounterId: number; canWrite: boolean }) {
  const [rows, setRows] = useState<Prescription[]>([]);
  const [lines, setLines] = useState<PrescriptionLine[]>([emptyLine()]);
  const [advice, setAdvice] = useState("");
  const [confirmIssue, setConfirmIssue] = useState(false);
  const [cancelling, setCancelling] = useState<Prescription | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchPrescriptions(encounterId)
      .then((data) => { if (!cancelled) setRows(data); })
      .catch((error) => { if (!cancelled) setProblem(errorText(error, "Could not load prescriptions")); });
    return () => { cancelled = true; };
  }, [encounterId]);

  function update(index: number, change: Partial<PrescriptionLine>) {
    setLines((current) => current.map((line, at) => {
      if (at !== index) return line;
      const next = { ...line, ...change };
      if ("dose" in change || "frequency" in change || "duration_days" in change) {
        const suggested = suggestQuantity(next.dose, next.frequency, next.duration_days);
        if (suggested !== null) next.quantity = suggested;
      }
      return next;
    }));
  }

  const ready = lines.length > 0 && lines.every((line) => line.drug_name.trim() && line.dose.trim()
    && line.duration_days >= 1 && line.quantity >= 1);

  async function issue() {
    setConfirmIssue(false);
    setBusy(true);
    try {
      await issuePrescription(encounterId, lines, advice);
      setLines([emptyLine()]);
      setAdvice("");
      setRows(await fetchPrescriptions(encounterId));
      toast.success("Prescription issued.");
    } catch (error) {
      toast.error(errorText(error, "Could not issue the prescription"));
    } finally {
      setBusy(false);
    }
  }

  async function cancel() {
    if (!cancelling) return;
    setBusy(true);
    try {
      await cancelPrescription(encounterId, cancelling.id, reason);
      setCancelling(null); setReason("");
      setRows(await fetchPrescriptions(encounterId));
      toast.success("Prescription cancelled. It stays in the history.");
    } catch (error) {
      toast.error(errorText(error, "Could not cancel the prescription"));
    } finally {
      setBusy(false);
    }
  }

  return <section className="card emr-panel" aria-labelledby="rx-heading">
    <div className="emr-panel-heading"><h2 id="rx-heading">Prescription</h2></div>
    {problem && <p className="error" role="alert">{problem}</p>}

    {rows.map((rx) => <div key={rx.id} className={`emr-rx ${rx.status === "cancelled" ? "emr-corrected" : ""}`}>
      <div className="emr-rx-head">
        <span className="page-eyebrow">Issued {formatHospitalDateTime(rx.issued_at)} · {rx.prescriber_name} ({rx.prescriber_council} {rx.prescriber_registration_no})</span>
        {rx.status === "cancelled" ? <Badge tone="warning">Cancelled</Badge> : <Badge tone="success">Issued</Badge>}
        {canWrite && rx.status === "issued" && <Button type="button" variant="quiet" className="button-sm" disabled={busy}
          onClick={() => setCancelling(rx)}>Cancel</Button>}
      </div>
      <ol>{rx.items.map((item) => <li key={item.line_no}>
        <strong>{item.drug_name} {item.strength}</strong> · {item.dose} · {item.frequency_label} · {item.duration_days} days · qty {item.quantity}
        {item.instructions && ` · ${item.instructions}`}{item.controlled && <> {" "}<Badge tone="warning">Controlled</Badge></>}
      </li>)}</ol>
      {rx.advice && <p className="field-help">Advice: {rx.advice}</p>}
      {rx.status === "cancelled" && <p className="field-help">Cancelled: {rx.cancel_reason}</p>}
    </div>)}
    {rows.length === 0 && !canWrite && <p className="field-help">No prescription for this visit.</p>}

    {canWrite && <div className="emr-rx-form">
      {lines.map((line, index) => <fieldset key={index} className="emr-rx-line">
        <legend>Medicine {index + 1}</legend>
        <label className="emr-span-2">Drug name<TextInput value={line.drug_name} maxLength={200} placeholder="e.g. Amoxicillin"
          onChange={(event) => update(index, { drug_name: event.target.value })} /></label>
        <label>Strength<TextInput value={line.strength} maxLength={50} placeholder="500 mg"
          onChange={(event) => update(index, { strength: event.target.value })} /></label>
        <label>Form<SelectInput value={line.form} onChange={(event) => update(index, { form: event.target.value })}>
          {FORM_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</SelectInput></label>
        <label>Dose<TextInput value={line.dose} maxLength={50} placeholder="1 tablet"
          onChange={(event) => update(index, { dose: event.target.value })} /></label>
        <label>Route<SelectInput value={line.route} onChange={(event) => update(index, { route: event.target.value })}>
          {ROUTE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</SelectInput></label>
        <label>How often<SelectInput value={line.frequency} onChange={(event) => update(index, { frequency: event.target.value as Frequency })}>
          {FREQUENCY_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</SelectInput></label>
        <label>Days<TextInput type="number" min={1} max={365} value={line.duration_days}
          onChange={(event) => update(index, { duration_days: Number(event.target.value) })} /></label>
        <label>Quantity<TextInput type="number" min={1} max={10000} value={line.quantity}
          onChange={(event) => update(index, { quantity: Number(event.target.value) })} /></label>
        <label className="emr-span-2">Instructions<TextInput value={line.instructions} maxLength={200} placeholder="e.g. after food"
          onChange={(event) => update(index, { instructions: event.target.value })} /></label>
        <label className="check-option"><input type="checkbox" checked={line.controlled}
          onChange={(event) => update(index, { controlled: event.target.checked })} /> Controlled drug</label>
        {lines.length > 1 && <Button type="button" variant="quiet" className="button-sm"
          onClick={() => setLines(lines.filter((_, at) => at !== index))}>Remove line</Button>}
      </fieldset>)}
      <div className="emr-actions">
        <Button type="button" variant="secondary" disabled={lines.length >= MAX_LINES}
          onClick={() => setLines([...lines, emptyLine()])}>Add medicine</Button>
      </div>
      <label className="emr-wide">General advice (optional)<TextInput value={advice} maxLength={500}
        placeholder="e.g. Plenty of fluids, review in 3 days" onChange={(event) => setAdvice(event.target.value)} /></label>
      <div className="emr-actions">
        <Button type="button" disabled={busy || !ready} onClick={() => setConfirmIssue(true)}>Issue prescription</Button>
        <span className="field-help">Drug names are typed for now; they will come from the pharmacy drug list later.</span>
      </div>
    </div>}

    <ConfirmDialog open={confirmIssue} title="Issue this prescription?" confirmLabel="Issue"
      description={`${lines.length} medicine${lines.length === 1 ? "" : "s"}. An issued prescription cannot be edited; to change it, cancel it and issue a new one.`}
      onConfirm={() => void issue()} onCancel={() => setConfirmIssue(false)} />
    <ConfirmDialog open={cancelling !== null} title="Cancel this prescription?" confirmLabel="Cancel prescription"
      description="It stays in the visit's history, marked cancelled, with your reason."
      onConfirm={() => { if (reason.trim()) void cancel(); else toast.error("Give a reason for cancelling."); }}
      onCancel={() => { setCancelling(null); setReason(""); }}>
      <label className="dialog-field">Reason<TextInput value={reason} maxLength={200} autoFocus
        onChange={(event) => setReason(event.target.value)} placeholder="e.g. Wrong strength" /></label>
    </ConfirmDialog>
  </section>;
}