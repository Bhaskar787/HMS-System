import { useState, type FormEvent, type ReactNode } from "react";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, SelectInput, TextInput } from "../../shared/components/ui";
import { takePayment } from "../cashier/api";
import { TenderFields } from "../cashier/TenderFields";
import { applyDeposit, keepAsDeposit } from "../deposits/api";
import { useLoad, useSave } from "../ipd/hooks";
import { addCreditNote, approveCredit, changeDraft, decideDiscount, fetchSetup, setDiscount, type Invoice, type Payer, type Receipt, type Tender } from "./api";
import { useMoneySave } from "./hooks";
import { above, amount, isZero, paisa, rupees, tenderProblem, tenderTotal } from "./presentation";

type Editing = { invoice: Invoice; onChange: (invoice: Invoice) => void; onReload: () => void };
type Acting<T> = { invoice: Invoice; onDone: (result: T) => void; onClose: () => void };

function Buttons({ children, busy, onClose }: { children: ReactNode; busy: boolean; onClose: () => void }) {
  return <div className="ipd-actions">{children}<Button type="button" variant="quiet" disabled={busy} onClick={onClose}>Close</Button></div>;
}

export function DiscountForm({ invoice, canWrite, canApprove, onChange, onReload }: Editing & { canWrite: boolean; canApprove: boolean }) {
  const [form, setForm] = useState({ kind: invoice.discount_kind || "percent", value: isZero(invoice.discount) ? "" : invoice.discount_value, reason: invoice.discount_reason });
  const { busy, save, error } = useSave();
  const send = (body: { kind: string; value: string; reason: string }) => void save(async () => onChange(await setDiscount(invoice.id, { version: invoice.version, ...body }))).then((done) => { if (!done) onReload(); });
  const decide = (approve: boolean) => void save(async () => onChange(await decideDiscount(invoice.id, invoice.version, approve))).then((done) => { if (!done) onReload(); });
  return <div className="er-stack"><h3>Discount</h3>
    {!isZero(invoice.discount) && <p>{rupees(invoice.discount)} given by {invoice.discount_by_name}: {invoice.discount_reason}{invoice.discount_approved_by_name && `. Approved by ${invoice.discount_approved_by_name}`}</p>}
    {error}
    {invoice.discount_needs_approval && canApprove && !invoice.discount_by_me && <div className="ipd-actions"><Button type="button" disabled={busy} onClick={() => decide(true)}>Approve this discount</Button>
      <Button type="button" variant="danger" disabled={busy} onClick={() => decide(false)}>Reject and remove</Button></div>}
    {canWrite && <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); send(form); }}>
      <label>Kind<SelectInput value={form.kind} onChange={(event) => setForm({ ...form, kind: event.target.value as "percent" | "amount" })}><option value="percent">Percent of the bill</option><option value="amount">Amount (Rs)</option></SelectInput></label>
      <label>{form.kind === "percent" ? "Percent" : "Amount (Rs)"}<TextInput required inputMode="decimal" value={form.value} onChange={(event) => setForm({ ...form, value: event.target.value })} /></label>
      <label>Reason<TextInput required maxLength={250} value={form.reason} onChange={(event) => setForm({ ...form, reason: event.target.value })} /></label>
      <Button type="submit" variant="secondary" disabled={busy || !form.reason.trim()}>Give discount</Button>
      {!isZero(invoice.discount) && <Button type="button" variant="quiet" disabled={busy} onClick={() => send({ kind: "", value: "0", reason: "" })}>Remove discount</Button>}
    </form>}
  </div>;
}

/** Whose prices and name are on the bill. Saving also prices the lines again. */
export function BuyerForm({ invoice, payers, onChange, onReload }: Editing & { payers: Payer[] }) {
  const [form, setForm] = useState({ payer: invoice.payer_id ?? "", buyer_name: invoice.buyer_name, buyer_tax_number: invoice.buyer_tax_number });
  const { busy, save, error } = useSave();
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(async () => onChange(await changeDraft(invoice.id, { version: invoice.version, payer_id: form.payer || null, buyer_name: form.buyer_name, buyer_tax_number: form.buyer_tax_number }))).then((done) => { if (!done) onReload(); });
  }
  return <div className="er-stack"><h3>Prices and name on the bill</h3>{error}<form className="er-inline-form" onSubmit={submit}>
    <label>Prices of<SelectInput value={form.payer} onChange={(event) => setForm({ ...form, payer: event.target.value })}><option value="">The hospital (general prices)</option>
      {payers.filter((row) => row.is_active || row.id === invoice.payer_id).map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>
    <label>Bill to (if not the patient)<TextInput maxLength={200} value={form.buyer_name} onChange={(event) => setForm({ ...form, buyer_name: event.target.value })} /></label>
    <label>Their PAN<TextInput maxLength={20} value={form.buyer_tax_number} onChange={(event) => setForm({ ...form, buyer_tax_number: event.target.value })} /></label>
    <Button type="submit" variant="secondary" disabled={busy}>Save and price again</Button></form></div>;
}

export function PaymentForm({ invoice, canKeep, onDone, onClose, onReload }: Acting<Receipt> & { canKeep: boolean; onReload: () => void }) {
  const [rows, setRows] = useState<Tender[]>([{ method: "cash", amount: invoice.balance, reference: "" }]);
  const [keep, setKeep] = useState(false);
  const [note, setNote] = useState("");
  const { busy, save, error } = useMoneySave(onReload);
  const over = (tenderTotal(rows) ?? 0) - (paisa(invoice.balance) ?? 0);
  const problem = tenderProblem(rows, invoice.balance, keep);
  return <form className="er-stack" onSubmit={(event) => { event.preventDefault();
    void save(async (key) => onDone(await takePayment(invoice.id, { tenders: rows, keep_excess: keep && over > 0, payer_id: null, note }, key))); }}>
    <h3>Take payment, {rupees(invoice.balance)} due</h3>
    <TenderFields rows={rows} onChange={setRows} />
    {over > 0 && canKeep && <label className="bill-check"><input type="checkbox" checked={keep} onChange={(event) => setKeep(event.target.checked)} />Keep {rupees(amount(over))} above the bill as the patient's deposit</label>}
    <label className="er-field">Note (optional)<TextInput maxLength={250} value={note} onChange={(event) => setNote(event.target.value)} /></label>
    {problem && <p className="field-help">{problem}</p>}{error}
    <Buttons busy={busy} onClose={onClose}><Button type="submit" disabled={busy || Boolean(problem)}>{busy ? "Saving…" : "Receive payment"}</Button></Buttons>
  </form>;
}

function AmountForm({ title, limit, action, run, onDone, onClose, onReload }: {
  title: string; limit: string; action: string; run: (amount: string, key: string) => Promise<Invoice>; onDone: (invoice: Invoice) => void; onClose: () => void; onReload: () => void;
}) {
  const [value, setValue] = useState(limit);
  const { busy, save, error } = useMoneySave(onReload);
  return <form className="er-stack" onSubmit={(event) => { event.preventDefault(); void save(async (key) => onDone(await run(value, key))); }}>
    <h3>{title}</h3><label className="er-field">Amount (at most {rupees(limit)})<TextInput required inputMode="decimal" value={value} onChange={(event) => setValue(event.target.value)} /></label>{error}
    <Buttons busy={busy} onClose={onClose}><Button type="submit" disabled={busy || (paisa(value) ?? 0) <= 0}>{action}</Button></Buttons></form>;
}

export function UseDeposit({ invoice, ...rest }: Acting<Invoice> & { onReload: () => void }) {
  const limit = amount(Math.min(paisa(invoice.balance) ?? 0, paisa(invoice.deposit_available) ?? 0));
  return <AmountForm title="Pay from the deposit" limit={limit} action="Use deposit" run={(value, key) => applyDeposit(invoice.id, value, key)} {...rest} />;
}

export function KeepExcess({ invoice, ...rest }: Acting<Invoice> & { onReload: () => void }) {
  return <AmountForm title="Keep as the patient's deposit" limit={invoice.refundable} action="Move to deposit" run={(value, key) => keepAsDeposit(invoice.id, value, key)} {...rest} />;
}

export function CreditForm({ invoice, onDone, onClose }: Acting<Invoice>) {
  const setup = useLoad(fetchSetup, "Could not load payers.");
  const [form, setForm] = useState({ amount: invoice.balance, payer: invoice.payer_id ?? "", due: "", reason: "" });
  const { busy, save, error } = useSave();
  return <form className="er-stack" onSubmit={(event) => { event.preventDefault();
    void save(async () => onDone(await approveCredit(invoice.id, { amount: form.amount, reason: form.reason, payer_id: form.payer || null, due_date: form.due || null }))); }}>
    <h3>Allow this to be paid later</h3><p className="field-help">The bill stays due. An inpatient can get the gate pass once credit covers everything that is due. A new approval replaces the last one.</p>
    <div className="bill-form"><label>Amount (Rs)<TextInput required inputMode="decimal" value={form.amount} onChange={(event) => setForm({ ...form, amount: event.target.value })} /></label>
      <label>Who will pay<SelectInput value={form.payer} onChange={(event) => setForm({ ...form, payer: event.target.value })}><option value="">The patient</option>
        {setup.data?.payers.filter((row) => row.is_active).map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>
      <label>Due by (optional)<TextInput type="date" value={form.due} onChange={(event) => setForm({ ...form, due: event.target.value })} /></label>
      <label>Reason<TextInput required maxLength={250} value={form.reason} onChange={(event) => setForm({ ...form, reason: event.target.value })} /></label></div>
    {setup.problem && <FeedbackMessage kind="error">{setup.problem}</FeedbackMessage>}{error}
    <Buttons busy={busy} onClose={onClose}><Button type="submit" disabled={busy || !form.reason.trim()}>Approve credit</Button></Buttons></form>;
}

export function CreditNoteForm({ invoice, onDone, onClose, onReload }: Acting<Invoice> & { onReload: () => void }) {
  const lines = invoice.lines.filter((line) => above(line.creditable));
  const [mode, setMode] = useState<"all" | "again" | "part">("part");
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const { busy, save, error } = useSave();
  const chosen = lines.filter((line) => (paisa(quantities[line.id] ?? "") ?? 0) > 0).map((line) => ({ line_id: line.id, quantity: quantities[line.id] }));
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(async () => onDone(await addCreditNote(invoice.id, { reason, credited: invoice.credited, bill_again: mode === "again", ...(mode === "part" ? { lines: chosen } : {}) })))
      .then((done) => { if (!done) onReload(); });
  }
  return <form className="er-stack" onSubmit={submit}><h3>Credit note</h3>
    <p className="field-help">The invoice itself never changes. Money already paid can be given back or kept as deposit afterwards.</p>
    <label className="er-field">What is wrong?<SelectInput value={mode} onChange={(event) => setMode(event.target.value as typeof mode)}><option value="part">Some of it was not done or was returned</option>
      <option value="all">Cancel everything that is left</option>{isZero(invoice.credited) && <option value="again">Cancel it and bill the same work again</option>}</SelectInput></label>
    {mode === "part" && <ul className="er-results">{lines.map((line) => <li key={line.id}><span>{line.description}<span className="field-help">{Number(line.creditable)} of {Number(line.quantity)} can be credited</span></span>
      <label className="bill-check">Quantity<TextInput className="bill-qty" inputMode="decimal" placeholder="0" value={quantities[line.id] ?? ""} onChange={(event) => setQuantities({ ...quantities, [line.id]: event.target.value })} /></label></li>)}</ul>}
    <label className="er-field">Reason<TextInput required maxLength={250} value={reason} onChange={(event) => setReason(event.target.value)} /></label>{error}
    <Buttons busy={busy} onClose={onClose}><Button type="submit" variant="danger" disabled={busy || !reason.trim() || (mode === "part" && chosen.length === 0)}>Issue credit note</Button></Buttons></form>;
}
