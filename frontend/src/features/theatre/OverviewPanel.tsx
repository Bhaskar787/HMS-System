import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { hospitalTimeToIso, isoToHospitalTime } from "../emergency/presentation";
import { LoadStatus, ReasonForm } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { cancelOperation, changeBooking, fetchSetup, recordConsent, takeOver, type Anaesthesia, type Consent, type OperationDetail, type Setup } from "./api";
import type { PanelProps } from "./OperationPage";
import { ANAESTHESIA, isWaiting } from "./presentation";
import { Slot } from "./Slot";

type Open = "" | "change" | "cancel" | "consent" | "surgeon" | "anaesthetist";

export default function OverviewPanel({ data, onChange, canBook, canRecord, isDoctor, canWrite }: PanelProps & { canBook: boolean; canRecord: boolean; isDoctor: boolean; canWrite: boolean }) {
  const [open, setOpen] = useState<Open>("");
  const { busy, save, error } = useSave();
  const run = (task: () => Promise<OperationDetail>, message: string) => void save(async () => onChange(await task())).then((done) => { if (done) { setOpen(""); toast.success(message); } });
  const waiting = isWaiting(data.status);
  const consentOpen = waiting || data.status === "signed_in";
  return <div className="er-stack">
    <Card className="er-stack"><h2>Booking</h2>
      <dl className="er-facts er-facts-row">
        {([["Surgeon", `${data.surgeon_name}${data.is_surgeon ? " (you)" : ""}`], ["Anaesthetist", data.anaesthetist_name || "None"], ["Anaesthesia", ANAESTHESIA[data.anaesthesia]],
          ["Department", data.department_name], ["Beforehand", data.details || "Nothing noted"],
          ...(data.entered_at ? [["Entered the theatre", formatHospitalDateTime(data.entered_at)]] : []), ...(data.left_at ? [["Left the theatre", formatHospitalDateTime(data.left_at)]] : [])] as [string, string][])
          .map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
      {!open && error}
      <div className="ipd-actions">
        {canBook && waiting && <Button type="button" variant="secondary" onClick={() => setOpen("change")}>{data.status === "postponed" ? "Give a new time" : "Change or postpone"}</Button>}
        {canBook && consentOpen && <Button type="button" variant="quiet" onClick={() => setOpen("cancel")}>Cancel the operation</Button>}
        {canWrite && data.entered_at && data.status !== "cancelled" && !data.is_surgeon && data.note_status !== "signed" && <Button type="button" variant="quiet" onClick={() => setOpen("surgeon")}>Take over as surgeon</Button>}
        {canWrite && data.entered_at && data.status !== "cancelled" && !data.is_surgeon && <Button type="button" variant="quiet" onClick={() => setOpen("anaesthetist")}>Take over as anaesthetist</Button>}
      </div>
      {open === "change" && <ChangeForm data={data} busy={busy} onClose={() => setOpen("")} onSave={(body) => run(() => changeBooking(data.id, body), "Booking changed. The pre-op checklist must be done for it.")} />}
      {open === "cancel" && <ReasonForm label="Why is it cancelled?" action="Cancel the operation" danger busy={busy} onCancel={() => setOpen("")} onSubmit={(reason) => run(() => cancelOperation(data.id, { reason }), "Operation cancelled.")} />}
      {(open === "surgeon" || open === "anaesthetist") && <ReasonForm key={open} label={`Why do you take over as ${open}?`} action="Take over" busy={busy} onCancel={() => setOpen("")}
        onSubmit={(reason) => run(() => takeOver(data.id, { theatre_role: open, reason }), "You have taken over.")} />}
      {open && open !== "consent" && error}
    </Card>
    <Card className="er-stack"><div className="ipd-bar"><h2>Consent</h2>
      {canRecord && consentOpen && open !== "consent" && <Button type="button" variant="secondary" onClick={() => setOpen("consent")}>Record consent or refusal</Button>}</div>
      {data.consent_problem && consentOpen && <FeedbackMessage kind="notice">{data.consent_problem}</FeedbackMessage>}
      {open === "consent" && <><ConsentForm data={data} busy={busy} isDoctor={isDoctor} onClose={() => setOpen("")} onSave={(body) => run(() => recordConsent(data.id, body), "Saved.")} />{error}</>}
      {data.consents.length === 0 ? <p className="field-help">Nothing recorded yet.</p>
        : <ul className="er-history">{data.consents.map((row) => <li key={row.id}><span>{consentText(row)}</span>{row.note && <span>{row.note}</span>}
          <span className="field-help">Explained by {row.explained_by_name}. Recorded by {row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}{row.witness && `. Witness: ${row.witness}`}</span></li>)}</ul>}
    </Card>
    <Card className="er-stack"><h2>Booking history</h2>
      <ul className="er-history">{data.booking_history.map((row, index) => <li key={row.id}>
        <span>{row.starts_at && row.ends_at ? `${formatHospitalDateTime(row.starts_at)} to ${formatHospitalTime(row.ends_at)}` : "Postponed without a time"}, {row.theatre}, {row.surgeon_name}{row.anaesthetist_name && `, ${row.anaesthetist_name}`}</span>
        <span>{row.reason || (index === 0 ? "First booking" : "")}</span><span className="field-help">{row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}</span></li>)}</ul>
    </Card>
  </div>;
}

function consentText(row: Consent): string {
  if (row.kind === "refused") return "Refused or withdrawn";
  if (row.kind === "emergency") return "Going ahead without consent, decided by the doctor";
  return `Given by ${row.given_by} (${row.relation})${row.covers_anaesthesia ? ", anaesthesia included" : ", anaesthesia not included"}`;
}

function ChangeForm({ data, busy, onClose, onSave }: { data: OperationDetail; busy: boolean; onClose: () => void; onSave: (body: Parameters<typeof changeBooking>[1]) => void }) {
  const { data: setup, problem, reload } = useLoad(fetchSetup, "Could not load theatres and doctors.");
  if (!setup) return <LoadStatus data={setup} problem={problem} reload={reload} label="Loading…" />;
  return <ChangeFields data={data} setup={setup} busy={busy} onClose={onClose} onSave={onSave} />;
}

function ChangeFields({ data, setup, busy, onClose, onSave }: { data: OperationDetail; setup: Setup; busy: boolean; onClose: () => void; onSave: (body: Parameters<typeof changeBooking>[1]) => void }) {
  const [slot, setSlot] = useState({
    theatre: data.theatre_id, surgeon: String(data.surgeon_id), anaesthetist: data.anaesthetist_id ? String(data.anaesthetist_id) : "", anaesthesia: data.anaesthesia as string,
    starts: isoToHospitalTime(data.starts_at), ends: isoToHospitalTime(data.ends_at),
  });
  const [reason, setReason] = useState("");
  function submit(event: FormEvent) {
    event.preventDefault();
    onSave({
      reason, theatre_id: slot.theatre, surgeon_id: Number(slot.surgeon), anaesthetist_id: slot.anaesthetist ? Number(slot.anaesthetist) : null,
      anaesthesia: slot.anaesthesia as Anaesthesia, starts_at: hospitalTimeToIso(slot.starts) ?? undefined, ends_at: hospitalTimeToIso(slot.ends) ?? undefined,
    });
  }
  return <form className="ipd-dose-form" onSubmit={submit}>
    <Slot setup={setup} value={slot} onChange={setSlot} required={false} />
    <p className="field-help">Clear both times to postpone without a new time. After any change the pre-op checklist is done again.</p>
    <label className="er-field">Reason<TextInput required maxLength={300} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
    <div className="ipd-actions"><Button type="submit" disabled={busy}>{slot.starts || slot.ends ? "Save the booking" : "Postpone"}</Button><Button type="button" variant="quiet" onClick={onClose}>Close</Button></div>
  </form>;
}

function ConsentForm({ data, busy, isDoctor, onClose, onSave }: { data: OperationDetail; busy: boolean; isDoctor: boolean; onClose: () => void; onSave: (body: Record<string, unknown>) => void }) {
  const [form, setForm] = useState({ kind: "" as Consent["kind"] | "", given_by: "", relation: "", witness: "", doctor: String(data.surgeon_id), covers_anaesthesia: false, note: "" });
  const set = (change: Partial<typeof form>) => setForm({ ...form, ...change });
  const { data: setup } = useLoad(fetchSetup, "Could not load the doctors.");
  const doctors = setup?.doctors ?? [{ id: data.surgeon_id, name: data.surgeon_name, specialty: "" }];
  function submit(event: FormEvent) {
    event.preventDefault();
    const { doctor, ...rest } = form;
    onSave({ ...rest, doctor_id: form.kind === "emergency" ? null : Number(doctor) });
  }
  return <form className="ipd-dose-form" onSubmit={submit}>
    <div className="form-grid">
      <label>Decision<SelectInput required value={form.kind} onChange={(event) => set({ kind: event.target.value as Consent["kind"] })}><option value="">Choose</option>
        <option value="given">Consent given</option><option value="refused">Refused or withdrawn</option>
        {isDoctor && data.urgency === "emergency" && <option value="emergency">Emergency, go ahead without consent</option>}</SelectInput></label>
      {form.kind !== "emergency" && <label>Explained by<SelectInput required value={form.doctor} onChange={(event) => set({ doctor: event.target.value })}>
        {doctors.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>}
      {form.kind === "given" && <>
        <label>Given by<TextInput required maxLength={200} value={form.given_by} onChange={(event) => set({ given_by: event.target.value })} /></label>
        <label>Relation to the patient, or self<TextInput required maxLength={60} value={form.relation} onChange={(event) => set({ relation: event.target.value })} /></label></>}
      {form.kind !== "emergency" && <label>Witness (optional)<TextInput maxLength={200} value={form.witness} onChange={(event) => set({ witness: event.target.value })} /></label>}
      <label>{form.kind === "given" ? "Note (optional)" : "Reason"}<TextInput required={form.kind !== "given"} maxLength={500} value={form.note} onChange={(event) => set({ note: event.target.value })} /></label>
    </div>
    {form.kind === "given" && <label className="check-option"><input type="checkbox" checked={form.covers_anaesthesia} onChange={(event) => set({ covers_anaesthesia: event.target.checked })} /> Anaesthesia was explained and is included</label>}
    {form.kind === "emergency" && <p className="field-help"><Badge tone="warning">Recorded in your name</Badge> You are the doctor who decides to go ahead.</p>}
    <div className="ipd-actions"><Button type="submit" disabled={busy}>Save</Button><Button type="button" variant="quiet" onClick={onClose}>Close</Button></div>
  </form>;
}
