import { useEffect, useState, type FormEvent } from "react";
import { Badge, Button, Card, LoadingState } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import {
  checkDispense, closePrescription, dispense, fetchPharmacyStores, fetchPrescription, returnLine, searchCatalogue,
  type CatalogueItem, type CheckResult, type DispensedLine, type PharmacyStore, type PrescriptionDetail, type PrescriptionLine,
} from "./api";
import { dispensableLines, emptyDraft, missingBeforeCheck, missingBeforeDispense, suggestedQuantity, toRequestLines, type LineDraft } from "./dispenseForm";
import { amount, errorText, newRequestId, NO_WITNESS } from "./helpers";
import { AllergyBadges, CheckLine, Messages, PatientLine, WitnessFields } from "./shared";
import { STATE_LABELS, STATE_TONES } from "./states";

export default function PrescriptionPanel({ id, onBack }: { id: number; onBack: () => void }) {
  const [rx, setRx] = useState<PrescriptionDetail | null>(null);
  const [stores, setStores] = useState<PharmacyStore[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([fetchPrescription(id), fetchPharmacyStores()])
      .then(([detail, rows]) => { if (active) { setRx(detail); setStores(rows); } })
      .catch((reason) => { if (active) setError(errorText(reason)); });
    return () => { active = false; };
  }, [id]);

  function saved(next: PrescriptionDetail, message: string) {
    setRx(next); setError(null); setNotice(message);
  }

  const back = <Button type="button" variant="secondary" onClick={onBack}>Back to prescriptions</Button>;
  if (!rx) return <Card>{error ? <Messages error={error} /> : <LoadingState label="Loading prescription…" />}<div className="rx-actions">{back}</div></Card>;
  const unfinished = rx.state === "waiting" || rx.state === "open";
  const canDispense = unfinished && dispensableLines(rx.lines).length > 0;
  const expired = rx.lines.filter((line) => line.expired && Number(line.remaining) > 0);
  return <>
    <Card>
      <div className="rx-head">
        <div className="rx-patient"><PatientLine patient={rx.patient} /></div>
        <Badge tone={STATE_TONES[rx.state]}>{STATE_LABELS[rx.state]}</Badge>
        {back}
      </div>
      <p className="hint">Prescribed {formatHospitalDateTime(rx.issued_at)} by {rx.prescriber} ({rx.prescriber_registration || "no registration number"}).{rx.advice && ` Advice: ${rx.advice}`}</p>
      {rx.cancel_reason && <p className="error">Cancelled by the doctor: {rx.cancel_reason}. It cannot be dispensed.</p>}
      {rx.close_reason && <p className="hint">Closed by the pharmacy: {rx.close_reason}</p>}
      {(unfinished || rx.state === "expired") && expired.length > 0 && <p className="error">{rx.state === "expired" ? "This prescription has expired." : `Expired: ${expired.map((line) => line.drug_name).join(", ")}.`} The doctor must write a new one.</p>}
      <AllergyBadges allergies={rx.allergies} />
      <ul className="rx-checks" aria-label="Safety checks">
        <CheckLine label="Allergies" check={rx.checks.allergies} />
        <CheckLine label="Interactions" check={rx.checks.interactions} />
        <CheckLine label="Children's dose" check={rx.checks.paediatric_dose} />
      </ul>
    </Card>
    <Messages error={error} notice={notice} />
    {canDispense
      ? stores.length
        ? <DispenseForm key={rx.lines.map((line) => line.remaining).join()} rx={rx} stores={stores} onDone={(next) => saved(next, "Dispensed. The charge is waiting for billing.")} />
        : <Card><h2>Dispense</h2><p className="hint">No active pharmacy store exists. Add one of type "Pharmacy outlet" in Stores & stock.</p></Card>
      : <Card><h2>Medicines</h2><ul className="rx-list">{rx.lines.map((line) => <li key={line.id}><LineText line={line} /></li>)}</ul></Card>}
    <History rx={rx} onSaved={saved} />
    {(unfinished || rx.state === "expired") && <CloseForm rx={rx} onSaved={saved} />}
  </>;
}

function LineText({ line }: { line: PrescriptionLine }) {
  return <div className="rx-line-text">
    <strong>{line.drug_name} {line.strength}</strong>{line.controlled && <Badge tone="warning">Controlled</Badge>}
    <small>{line.form} · {line.dose} · {line.route} · {line.frequency} · {line.duration_days} days{line.instructions && ` · ${line.instructions}`}</small>
    <small>Prescribed {amount(line.prescribed)}, left to dispense {amount(line.remaining)}{Number(line.remaining) > 0 && (line.expired ? ` · expired after ${line.valid_until}` : ` · valid until ${line.valid_until}`)}</small>
  </div>;
}

function DispenseForm({ rx, stores, onDone }: { rx: PrescriptionDetail; stores: PharmacyStore[]; onDone: (next: PrescriptionDetail) => void }) {
  const lines = dispensableLines(rx.lines);
  const [storeId, setStoreId] = useState(stores[0].id);
  const [drafts, setDrafts] = useState<Record<number, LineDraft>>(() => Object.fromEntries(lines.map((line) => [line.id, emptyDraft(line)])));
  const [check, setCheck] = useState<CheckResult | null>(null);
  const [requestId, setRequestId] = useState("");
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [witness, setWitness] = useState(NO_WITNESS);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  /** Changing what will be dispensed makes the last check worthless; typing a reason does not. */
  function edit(id: number, change: Partial<LineDraft>, keepCheck = false) {
    setDrafts((current) => ({ ...current, [id]: { ...current[id], ...change } }));
    if (!keepCheck) setCheck(null);
  }

  async function runCheck(event: FormEvent) {
    event.preventDefault();
    const missing = missingBeforeCheck(lines, drafts);
    if (missing) { setError(missing); return; }
    setBusy(true); setError(null);
    try {
      setCheck(await checkDispense(rx.id, { store_id: storeId, lines: toRequestLines(lines, drafts) }));
      setRequestId(newRequestId());
      setReasons({});
    } catch (reason) { setError(errorText(reason)); } finally { setBusy(false); }
  }

  async function submit() {
    if (!check) return;
    const missing = missingBeforeDispense(check, drafts, reasons, witness);
    if (missing) { setError(missing); return; }
    setBusy(true); setError(null);
    try {
      onDone(await dispense(rx.id, {
        store_id: storeId, request_id: requestId, lines: toRequestLines(lines, drafts),
        overrides: check.alerts.map((alert) => ({ key: alert.key, reason: reasons[alert.key] })),
        witness: check.needs_witness ? witness : null,
      }));
    } catch (reason) { setError(errorText(reason)); setWitness((current) => ({ ...current, password: "" })); } finally { setBusy(false); }
  }

  return <Card>
    <h2>Dispense</h2>
    <form className="rx-form" onSubmit={(event) => void runCheck(event)}>
      <div className="form-grid"><label>Pharmacy store<select value={storeId} onChange={(event) => {
        setStoreId(event.target.value); setCheck(null);
        setDrafts(Object.fromEntries(lines.map((line) => [line.id, emptyDraft(line)])));
      }}>{stores.map((store) => <option key={store.id} value={store.id}>{store.code} · {store.name}</option>)}</select></label></div>
      {lines.map((line) => <LineEditor key={`${storeId}-${line.id}`} line={line} storeId={storeId} draft={drafts[line.id]} child={rx.patient.age_years === null || rx.patient.age_years < 18}
        result={check?.lines.find((row) => row.prescription_item_id === line.id)} onEdit={(change, keep) => edit(line.id, change, keep)} />)}
      {!check && <Messages error={error} />}
      {!check && <div className="rx-actions"><Button type="submit" disabled={busy}>{busy ? "Checking…" : "Check stock and safety"}</Button></div>}
    </form>
    {check && <section className="rx-result" aria-label="Check result">
      <h3>{check.alerts.length ? `${check.alerts.length} safety ${check.alerts.length === 1 ? "alert" : "alerts"}` : "No alerts from the checks that ran"}</h3>
      {check.alerts.map((alert) => <div className="rx-alert" role="alert" key={alert.key}>
        <strong>{alert.title}</strong><p>{alert.message}</p>
        <label>Reason for dispensing anyway<input maxLength={250} value={reasons[alert.key] ?? ""} onChange={(event) => setReasons({ ...reasons, [alert.key]: event.target.value })} /></label>
      </div>)}
      <ul className="rx-checks">
        <CheckLine label="Allergies" check={check.checks.allergies} />
        <CheckLine label="Interactions" check={check.checks.interactions} />
        <CheckLine label="Children's dose" check={check.checks.paediatric_dose} />
      </ul>
      {check.needs_witness && <WitnessFields value={witness} onChange={setWitness} />}
      <Messages error={error} />
      <div className="rx-actions">
        <Button type="button" disabled={busy} onClick={() => void submit()}>{busy ? "Dispensing…" : check.alerts.length ? "Dispense despite alerts" : "Dispense"}</Button>
        <Button type="button" variant="secondary" disabled={busy} onClick={() => setCheck(null)}>Change</Button>
      </div>
    </section>}
  </Card>;
}

function LineEditor({ line, storeId, draft, child, result, onEdit }: {
  line: PrescriptionLine; storeId: string; draft: LineDraft; child: boolean; result?: CheckResult["lines"][number];
  onEdit: (change: Partial<LineDraft>, keepCheck?: boolean) => void;
}) {
  const [text, setText] = useState(line.drug_name);
  const [items, setItems] = useState<CatalogueItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    searchCatalogue(storeId, line.drug_name).then((rows) => { if (active) setItems(rows); }).catch((reason) => { if (active) setError(errorText(reason)); });
    return () => { active = false; };
  }, [storeId, line.drug_name]);

  function search() {
    setError(null);
    searchCatalogue(storeId, text).then((rows) => { setItems(rows); onEdit({ item_id: "", batch_id: "" }); }).catch((reason) => setError(errorText(reason)));
  }

  const item = items?.find((row) => row.id === draft.item_id);
  const stock = item?.batches.reduce((sum, batch) => sum + Number(batch.qty_on_hand), 0) ?? 0;
  return <fieldset className="rx-line">
    <legend className="sr-only">{line.drug_name}</legend>
    <div className="rx-line-head">
      <label className="check-option"><input type="checkbox" checked={draft.include} onChange={(event) => onEdit({ include: event.target.checked })} /><span className="sr-only">Dispense {line.drug_name}</span></label>
      <LineText line={line} />
    </div>
    {draft.include && <>
      <div className="form-grid">
        <div className="rx-search"><label>Find in catalogue<input value={text} onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); search(); } }} /></label><Button type="button" variant="secondary" onClick={search}>Find</Button></div>
        <label>Stock item<select value={draft.item_id} onChange={(event) => onEdit({ item_id: event.target.value, batch_id: "", quantity: "", prescribed_units_each: "" })}>
          <option value="">{items === null ? "Loading…" : items.length ? "Choose the medicine" : "Nothing found: search by generic name"}</option>
          {items?.map((row) => <option key={row.id} value={row.id}>{row.name}{row.generic_name && ` (${row.generic_name})`}{row.batches.length ? "" : " · no stock here"}</option>)}
        </select></label>
        <label>Batch<select value={draft.batch_id} disabled={!item} onChange={(event) => onEdit({ batch_id: event.target.value })}>
          <option value="">First to expire (recommended)</option>
          {item?.batches.map((batch) => <option key={batch.batch_id} value={batch.batch_id}>{batch.batch_no} · exp {batch.expiry_date ?? "not set"} · {amount(batch.qty_on_hand)} left</option>)}
        </select></label>
        {item && <>
          <label>One {item.issue_unit} covers how much of the {amount(line.prescribed)} prescribed?<input type="number" min="0.01" step="0.01" value={draft.prescribed_units_each}
            onChange={(event) => onEdit({ prescribed_units_each: event.target.value, quantity: suggestedQuantity(line.remaining, event.target.value, line.controlled || item.is_narcotic) })} /><small className="hint">1 for a tablet. 100 for a 100 ml bottle prescribed in ml.</small></label>
          <label>Quantity to give ({item.issue_unit})<input type="number" min="0.01" step="0.01" value={draft.quantity} onChange={(event) => onEdit({ quantity: event.target.value })} /><small className="hint">{amount(String(stock))} {item.issue_unit} usable in this store.</small></label>
          {child && <label>Size of one dose (number only)<input type="number" min="0" step="0.001" value={draft.dose_amount} onChange={(event) => onEdit({ dose_amount: event.target.value })} /><small className="hint">Needed when a children's dose limit applies, in that limit's unit.</small></label>}
        </>}
      </div>
      {item && <div className="rx-flags">
        {item.is_narcotic && <Badge tone="warning">Controlled drug</Badge>}{item.is_high_alert && <Badge tone="warning">High alert</Badge>}{item.is_lasa && <Badge tone="warning">Look-alike / sound-alike</Badge>}
        <label className="check-option"><input type="checkbox" checked={draft.is_substitution} onChange={(event) => onEdit({ is_substitution: event.target.checked })} />This is a substitution</label>
      </div>}
      <Messages error={error} />
      {result && <div className="rx-allocation">
        {result.allocation.map((row) => <p key={row.batch_id}><strong>{amount(row.quantity)}</strong> from batch {row.batch_no}, expires {row.expiry_date ?? "not set"}, {row.unit_price ? `NPR ${row.unit_price} each` : "no MRP: billing sets the price"}</p>)}
        {Number(result.short_by) > 0 && <p className="error">Short by {amount(result.short_by)}. Give less or choose another batch.</p>}
        {result.notices.map((text) => <p className="rx-notice" key={text}>{text}</p>)}
        {result.needs_substitution_reason && <label>Reason for the substitution<input maxLength={250} value={draft.substitution_reason} onChange={(event) => onEdit({ substitution_reason: event.target.value }, true)} /></label>}
        {result.needs_batch_reason && <label>Reason for not using the batch that expires first<input maxLength={250} value={draft.batch_override_reason} onChange={(event) => onEdit({ batch_override_reason: event.target.value }, true)} /></label>}
        {result.needs_mismatch_reason && <label>The doctor {line.controlled ? "marked this controlled but the stock item is not" : "did not mark this controlled but the stock item is"}. Reason for going ahead<input maxLength={250} value={draft.controlled_mismatch_reason} onChange={(event) => onEdit({ controlled_mismatch_reason: event.target.value }, true)} /></label>}
      </div>}
    </>}
  </fieldset>;
}

type Saved = (next: PrescriptionDetail, message: string) => void;

function History({ rx, onSaved }: { rx: PrescriptionDetail; onSaved: Saved }) {
  const [returning, setReturning] = useState<string | null>(null);
  if (!rx.dispenses.length) return null;
  return <Card>
    <h2>Already dispensed</h2>
    <ul className="rx-list">{rx.dispenses.map((row) => <li key={row.id}>
      <strong>{row.number}</strong><small>{formatHospitalDateTime(row.created_at)} · {row.store_code} · {row.dispensed_by}{row.witness && ` · witness ${row.witness}`}</small>
      {row.overrides.map((item) => <small key={item.message}>Alert accepted: {item.message} Reason: {item.reason}</small>)}
      {row.lines.map((line) => <div className="rx-dispensed" key={line.id}>
        <div><span>{line.item_name}: <strong>{amount(line.quantity)}</strong> {line.issue_unit} from {line.batch_no}{Number(line.returned) > 0 && `, ${amount(line.returned)} returned`}</span>
          <small>{Number(line.pack_excess) > 0 && `Sealed pack: ${amount(line.pack_excess)} more than prescribed · `}{line.unit_price ? `NPR ${line.unit_price} each` : "Price set by billing"} · charge {line.charge_status}{line.substitution_reason && ` · substitution: ${line.substitution_reason}`}{line.batch_override_reason && ` · batch choice: ${line.batch_override_reason}`}{line.controlled_mismatch_reason && ` · controlled flag: ${line.controlled_mismatch_reason}`}</small>
          {line.returns.some((r) => r.credit_note_number || r.refund_amount) && (
            <small>
              {line.returns.map((r) => [
                r.number,
                r.credit_note_number && `Credit note ${r.credit_note_number} (NPR ${r.credit_note_total ?? "0"})`,
                r.refund_amount && `Cashier refund NPR ${r.refund_amount} (${r.refund_status})`,
              ].filter(Boolean).join(" · ")).join(" | ")}
            </small>
          )}
        </div>
        {Number(line.returned) < Number(line.quantity) && returning !== line.id && <Button type="button" variant="secondary" onClick={() => setReturning(line.id)}>Return</Button>}
        {returning === line.id && <ReturnForm line={line} onCancel={() => setReturning(null)} onSaved={(next, message) => { setReturning(null); onSaved(next, message); }} />}
      </div>)}
    </li>)}</ul>
  </Card>;
}

function ReturnForm({ line, onCancel, onSaved }: { line: DispensedLine; onCancel: () => void; onSaved: Saved }) {
  const [form, setForm] = useState({ quantity: "", condition: "", dispense_again: false, reason: "" });
  const [requestId] = useState(newRequestId);
  const [witness, setWitness] = useState(NO_WITNESS);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true); setError(null);
    try {
      onSaved(await returnLine(line.id, {
        request_id: requestId, quantity: form.quantity, is_resaleable: form.condition === "good", dispense_again: form.dispense_again,
        reason: form.reason, witness: line.is_narcotic ? witness : null,
      }), "Return recorded.");
    } catch (reason) { setError(errorText(reason)); setBusy(false); }
  }
  return <form className="rx-form rx-return" onSubmit={(event) => void submit(event)}>
    <div className="form-grid">
      <label>Quantity returned ({line.issue_unit})<input type="number" required min="0.01" step="0.01" max={Number(line.quantity) - Number(line.returned)} value={form.quantity} onChange={(event) => setForm({ ...form, quantity: event.target.value })} /></label>
      <label>Condition<select required value={form.condition} onChange={(event) => setForm({ ...form, condition: event.target.value })}><option value="">Choose</option><option value="good">Sealed and fit to sell again</option><option value="bad">Not fit to sell: keep apart to destroy</option></select></label>
      <label>Reason<input required maxLength={250} value={form.reason} onChange={(event) => setForm({ ...form, reason: event.target.value })} /></label>
    </div>
    <label className="check-option"><input type="checkbox" checked={form.dispense_again} onChange={(event) => setForm({ ...form, dispense_again: event.target.checked })} />Dispensing mistake: allow this quantity to be dispensed again</label>
    {line.is_narcotic && <WitnessFields value={witness} onChange={setWitness} />}
    <Messages error={error} />
    <div className="rx-actions"><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Record return"}</Button><Button type="button" variant="secondary" onClick={onCancel}>Cancel</Button></div>
  </form>;
}

function CloseForm({ rx, onSaved }: { rx: PrescriptionDetail; onSaved: Saved }) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  return <Card>
    <h2>Will the rest not be dispensed here?</h2>
    <form className="rx-form" onSubmit={(event) => {
      event.preventDefault();
      closePrescription(rx.id, reason).then((next) => onSaved(next, "Prescription closed.")).catch((problem) => setError(errorText(problem)));
    }}>
      <label>Reason, for example bought outside or stopped by the doctor<input required maxLength={250} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
      <Messages error={error} />
      <div className="rx-actions"><Button type="submit" variant="secondary">Close prescription</Button></div>
    </form>
  </Card>;
}
