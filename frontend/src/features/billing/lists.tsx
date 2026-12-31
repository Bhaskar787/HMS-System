import { useCallback, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, DataTable, EmptyState, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { decideDiscount, decideRefund, fetchAccounts, fetchApprovals, fetchFolios, fetchInvoice, fetchInvoices, type InvoiceRow, type Refund } from "./api";
import { InvoiceBadge } from "./common";
import { above, accountPath, INVOICE_KINDS, invoicePath, rupees } from "./presentation";

/** Patients with something to bill or collect, newest first; the search finds any patient. */
export function AccountsPanel() {
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const fetcher = useCallback(() => fetchAccounts(query), [query]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load patients.");
  return <div className="er-stack">
    <form className="er-search" onSubmit={(event) => { event.preventDefault(); setQuery(text.trim()); }}>
      <label>Find any patient by UHID, phone or name<TextInput value={text} onChange={(event) => { setText(event.target.value); if (!event.target.value) setQuery(""); }} /></label>
      <Button type="submit" variant="secondary">Search</Button>
    </form>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading patients…" />
    {data && (data.length === 0 ? <EmptyState title={query ? "No matching patient" : "Nothing to bill"} description={query ? "Check the spelling, or register the patient first." : "Work recorded by the departments appears here, ready to bill."} />
      : <Card><DataTable><thead><tr><th>Patient</th><th>Waiting to be billed</th><th className="bill-num">Due</th><th className="bill-num">Deposit</th><th><span className="sr-only">Open</span></th></tr></thead>
        <tbody>{data.map((row) => <tr key={row.patient.id}><td><Link to={accountPath(row.patient.id)}>{row.patient.name}</Link><small>{row.patient.uhid}</small></td>
          <td>{row.waiting ? `${row.waiting} charge${row.waiting === 1 ? "" : "s"}` : "None"}{row.drafts > 0 && <small>{row.drafts} draft invoice{row.drafts === 1 ? "" : "s"}</small>}</td>
          <td className={`bill-num ${above(row.due) ? "er-over" : ""}`}>{rupees(row.due)}</td><td className="bill-num">{rupees(row.deposit)}</td>
          <td><Link className="button button-secondary button-sm" to={accountPath(row.patient.id)}>Open account</Link></td></tr>)}</tbody></DataTable></Card>)}
  </div>;
}

export function FoliosPanel() {
  const { data, problem, reload } = useLoad(fetchFolios, "Could not load inpatient bills.");
  return <div className="er-stack">
    <p className="field-help">Patients in a bed, and those who left without a gate pass. The running cost includes bed time so far. A deposit below the hospital's level comes first.</p>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading inpatient bills…" />
    {data && (data.length === 0 ? <EmptyState title="No inpatients" description="Admitted patients appear here with their running bill." />
      : <Card><DataTable><thead><tr><th>Patient</th><th>Admission</th><th className="bill-num">Billed</th><th className="bill-num">Not billed yet</th><th className="bill-num">Due</th><th className="bill-num">Deposit</th><th className="bill-num">Left over</th></tr></thead>
        <tbody>{data.map((row) => <tr key={row.admission.id}><td><Link to={accountPath(row.patient.id)}>{row.patient.name}</Link><small>{row.patient.uhid}</small></td>
          <td>{row.admission.number}<small>{row.admission.status === "admitted" ? "In bed" : "Left the ward"}, since {formatHospitalDateTime(row.admission.admitted_at)}</small></td>
          <td className="bill-num">{rupees(row.billed)}</td><td className="bill-num">{rupees(row.unbilled)}{row.unpriced > 0 && <small className="er-over">{row.unpriced} without a price</small>}</td>
          <td className="bill-num">{rupees(row.due)}</td><td className="bill-num">{rupees(row.deposit)}</td>
          <td className={`bill-num ${row.is_low ? "er-over" : ""}`}>{rupees(row.left)}{row.is_low && <small className="er-over">Ask for a deposit</small>}</td></tr>)}</tbody></DataTable></Card>)}
  </div>;
}

export function InvoiceTable({ rows, showPatient = true }: { rows: InvoiceRow[]; showPatient?: boolean }) {
  return <DataTable><thead><tr><th>Invoice</th>{showPatient && <th>Patient</th>}<th>Date</th><th className="bill-num">Total</th><th className="bill-num">Due</th><th>State</th></tr></thead>
    <tbody>{rows.map((row) => <tr key={row.id}><td><Link to={invoicePath(row.id)}>{row.number || "Draft"}</Link><small>{INVOICE_KINDS[row.kind]}{row.payer_name && `, ${row.payer_name}`}</small></td>
      {showPatient && <td>{row.patient_name}<small>{row.patient_uhid}</small></td>}<td>{formatHospitalDateTime(row.finalised_at ?? row.created_at)}</td>
      <td className="bill-num">{rupees(row.total)}</td><td className="bill-num">{row.status === "draft" ? "" : rupees(row.balance)}</td><td><InvoiceBadge row={row} /></td></tr>)}</tbody></DataTable>;
}

export function InvoicesPanel() {
  const [form, setForm] = useState({ q: "", status: "unpaid", from: "", to: "" });
  const [query, setQuery] = useState<Record<string, string>>(form);
  const fetcher = useCallback(() => fetchInvoices(query), [query]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load invoices.");
  const set = (change: Partial<typeof form>) => setForm({ ...form, ...change });
  return <div className="er-stack">
    <form className="er-inline-form" onSubmit={(event: FormEvent) => { event.preventDefault(); setQuery({ ...form, q: form.q.trim() }); }}>
      <label>Invoice number, UHID or name<TextInput value={form.q} onChange={(event) => set({ q: event.target.value })} /></label>
      <label>Show<SelectInput value={form.status} onChange={(event) => set({ status: event.target.value })}><option value="unpaid">Unpaid</option><option value="draft">Drafts</option>
        <option value="finalised">All finalised</option><option value="">Everything</option></SelectInput></label>
      <label>From<TextInput type="date" value={form.from} onChange={(event) => set({ from: event.target.value })} /></label>
      <label>To<TextInput type="date" value={form.to} onChange={(event) => set({ to: event.target.value })} /></label>
      <Button type="submit" variant="secondary">Show</Button>
    </form>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading invoices…" />
    {data && (data.length === 0 ? <EmptyState title="No invoices" description="Nothing matches this filter." /> : <Card><InvoiceTable rows={data} /></Card>)}
    {data && data.length >= 200 && <p className="field-help">The newest 200 are shown. Narrow the dates to see others.</p>}
  </div>;
}

export function ApprovalsPanel() {
  const { data, problem, reload } = useLoad(fetchApprovals, "Could not load approvals.", true);
  return <div className="er-stack">
    <p className="field-help">Discounts and refunds above the hospital's limits. Nobody can approve what they gave or asked for themselves.</p>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading approvals…" />
    {data && data.discounts.length + data.refunds.length === 0 && <EmptyState title="Nothing to approve" description="New requests appear here by themselves." />}
    {data?.discounts.map((row) => <DiscountDecision key={row.id} row={row} onDone={reload} />)}
    {data?.refunds.map((row) => <RefundDecision key={row.id} row={row} onDone={reload} />)}
  </div>;
}

function DiscountDecision({ row, onDone }: { row: InvoiceRow; onDone: () => void }) {
  const { busy, save, error } = useSave();
  // Read the draft at the moment of the decision: approving counts only for the discount as it stands.
  const [seen, setSeen] = useState<Awaited<ReturnType<typeof fetchInvoice>> | null>(null);
  const decide = (approve: boolean) => void save(() => decideDiscount(row.id, seen!.version, approve)).then((done) => { if (done) onDone(); else setSeen(null); });
  return <Card className="er-stack"><div className="ipd-bar"><div className="er-who"><strong>{row.patient_name}</strong><span>{row.patient_uhid}</span>
    <span>Discount {rupees(row.discount)} on {rupees(row.gross)}</span></div><Badge tone="warning">Discount</Badge></div>
    {seen && <p>Given by {seen.discount_by_name}: {seen.discount_reason}. <Link to={invoicePath(row.id)}>See the bill</Link></p>}
    {error}
    <div className="ipd-actions">{seen ? seen.discount_by_me ? <span className="field-help">You gave this discount, so another person has to approve it.</span>
      : <><Button type="button" disabled={busy} onClick={() => decide(true)}>Approve {rupees(seen.discount)}</Button><Button type="button" variant="danger" disabled={busy} onClick={() => decide(false)}>Reject and remove</Button></>
      : <Button type="button" variant="secondary" disabled={busy} onClick={() => void save(async () => setSeen(await fetchInvoice(row.id)))}>Review</Button>}</div>
  </Card>;
}

function RefundDecision({ row, onDone }: { row: Refund; onDone: () => void }) {
  const { busy, save, error } = useSave();
  const [note, setNote] = useState("");
  const decide = (approve: boolean) => void save(() => decideRefund(row.id, approve, note)).then((done) => { if (done) onDone(); });
  return <Card className="er-stack"><div className="ipd-bar"><div className="er-who"><strong>{row.patient_name}</strong><span>{row.patient_uhid} · {row.invoice_number || "Deposit"}</span>
    <span>Refund {rupees(row.amount)}: {row.reason}</span><span className="field-help">Asked by {row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}</span></div><Badge tone="warning">Refund</Badge></div>
    {error}
    {row.requested_by_me ? <p className="field-help">You asked for this refund, so another person has to approve it.</p> : <div className="er-inline-form">
      <label>Note (needed to reject)<TextInput maxLength={250} value={note} onChange={(event) => setNote(event.target.value)} /></label>
      <Button type="button" disabled={busy} onClick={() => decide(true)}>Approve</Button>
      <Button type="button" variant="danger" disabled={busy || !note.trim()} onClick={() => decide(false)}>Reject</Button></div>}
  </Card>;
}
