import { useCallback, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, Card, ConfirmDialog, DataTable, PageHeader } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { useAuth } from "../auth/AuthProvider";
import { requestRefund } from "../cashier/api";
import { ReceiptSlip } from "../cashier/ReceiptSlip";
import { RefundForm } from "../deposits/DepositCard";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { discardDraft, fetchInvoice, fetchSetup, finaliseInvoice, type Invoice, type Receipt } from "./api";
import { Figures, InvoiceBadge, Reveal } from "./common";
import { BuyerForm, CreditForm, CreditNoteForm, DiscountForm, KeepExcess, PaymentForm, UseDeposit } from "./InvoiceForms";
import { above, accountPath, draftProblems, INVOICE_KINDS, isZero, METHODS, RECEIPT_TITLES, REFUND_STATUS, rupees, DEPOSIT_KINDS } from "./presentation";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import "./billing.css";

export default function InvoicePage() {
  const { invoiceId = "" } = useParams();
  const { user } = useAuth();
  const fetcher = useCallback(() => fetchInvoice(invoiceId), [invoiceId]);
  const { data, setData, problem, reload } = useLoad(fetcher, "Could not load this invoice.");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const can = (permission: string) => hasPermission(user, permission) && isModuleEnabled(user, permission.split(".")[0]);
  return <div className="page-stack">
    <PageHeader eyebrow={data ? INVOICE_KINDS[data.kind] : "Billing"} title={data ? data.number || "Draft invoice" : "Invoice"} description={data ? `${data.patient_name}, ${data.patient_uhid}${data.admission_number && `, admission ${data.admission_number}`}` : undefined}
      actions={data && <><InvoiceBadge row={data} /><Link className="button button-secondary" to={accountPath(data.patient_id)}>Patient account</Link></>} />
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading invoice…" />
    {receipt && <ReceiptSlip receipt={receipt} onClose={() => setReceipt(null)} />}
    {data && (data.status === "draft" ? <DraftActions invoice={data} canWrite={can("billing.write")} canApprove={can("billing.approve")} onChange={setData} onReload={reload} />
      : <MoneyActions invoice={data} can={can} onChange={setData} onReload={reload} onReceipt={(row) => { setReceipt(row); reload(); window.scrollTo({ top: 0 }); }} />)}
    {data && <InvoicePaper invoice={data} printable={!receipt} />}
    {data && <History invoice={data} onReceipt={(row) => { setReceipt(row); window.scrollTo({ top: 0 }); }} />}
  </div>;
}

function DraftActions({ invoice, canWrite, canApprove, onChange, onReload }: { invoice: Invoice; canWrite: boolean; canApprove: boolean; onChange: (invoice: Invoice) => void; onReload: () => void }) {
  const navigate = useNavigate();
  const [asking, setAsking] = useState<"finalise" | "discard" | null>(null);
  const { busy, save, error } = useSave();
  const setup = useLoad(fetchSetup, "Could not load payers.");
  const problems = draftProblems(invoice);
  const finalise = () => { setAsking(null); void save(async () => { onChange(await finaliseInvoice(invoice.id, invoice.version)); toast.success("Invoice issued."); }).then((done) => { if (!done) onReload(); }); };
  const discard = () => { setAsking(null); void save(async () => { await discardDraft(invoice.id); navigate(accountPath(invoice.patient_id)); }); };
  return <Card className="er-stack"><h2>Prepare the bill</h2>
    {problems.length > 0 && <FeedbackMessage kind="notice">{problems.join(" ")}</FeedbackMessage>}
    {error}
    {canWrite || canApprove ? <DiscountForm key={`d${invoice.version}`} invoice={invoice} canWrite={canWrite} canApprove={canApprove} onChange={onChange} onReload={onReload} /> : null}
    {canWrite && <>
      <BuyerForm key={`b${invoice.version}`} invoice={invoice} payers={setup.data?.payers ?? []} onChange={onChange} onReload={onReload} />
      <div className="ipd-actions"><Button type="button" disabled={busy || problems.length > 0} onClick={() => setAsking("finalise")}>Finalise {rupees(invoice.total)}</Button>
        <Button type="button" variant="danger" disabled={busy} onClick={() => setAsking("discard")}>Discard draft</Button></div></>}
    <ConfirmDialog open={asking === "finalise"} title={`Issue this invoice for ${rupees(invoice.total)}?`} description="It gets its number and cannot be changed afterwards. Only a credit note can correct it."
      confirmLabel="Issue invoice" onCancel={() => setAsking(null)} onConfirm={finalise} />
    <ConfirmDialog open={asking === "discard"} title="Discard this draft?" description="The charges wait to be billed again. No invoice number is used." confirmLabel="Discard" onCancel={() => setAsking(null)} onConfirm={discard} />
  </Card>;
}

function MoneyActions({ invoice, can, onChange, onReload, onReceipt }: {
  invoice: Invoice; can: (permission: string) => boolean; onChange: (invoice: Invoice) => void; onReload: () => void; onReceipt: (receipt: Receipt) => void;
}) {
  const due = above(invoice.balance);
  const deposits = can("deposits.write");
  const actions = [
    due && can("cashier.write") && <Reveal key="pay" label="Take payment">{(close) => <PaymentForm invoice={invoice} canKeep={deposits} onClose={close} onReload={onReload} onDone={(row) => { close(); onReceipt(row); }} />}</Reveal>,
    due && deposits && above(invoice.deposit_available) && <Reveal key="use" label="Use deposit">{(close) => <UseDeposit invoice={invoice} onClose={close} onReload={onReload} onDone={(row) => { close(); onChange(row); }} />}</Reveal>,
    above(invoice.refundable) && can("cashier.write") && <Reveal key="refund" label="Refund">{(close) => <RefundForm limit={invoice.refundable} title="Give money back" onClose={close}
      onSubmit={async (amount, reason) => onChange(await requestRefund(invoice.id, amount, reason))} onDone={close} />}</Reveal>,
    above(invoice.refundable) && deposits && <Reveal key="keep" label="Keep as deposit">{(close) => <KeepExcess invoice={invoice} onClose={close} onReload={onReload} onDone={(row) => { close(); onChange(row); }} />}</Reveal>,
    due && can("billing.approve") && <Reveal key="credit" label="Approve credit">{(close) => <CreditForm invoice={invoice} onClose={close} onDone={(row) => { close(); onChange(row); }} />}</Reveal>,
    can("billing.credit_note") && invoice.lines.some((line) => above(line.creditable)) && <Reveal key="note" label="Credit note" danger>{(close) => <CreditNoteForm invoice={invoice} onClose={close} onReload={onReload} onDone={(row) => { close(); onChange(row); }} />}</Reveal>,
  ].filter(Boolean);
  return <Card className="er-stack bill-no-print">
    <Figures rows={[["Total", invoice.total], ...(isZero(invoice.credited) ? [] : [["Credited", invoice.credited] as [string, string]]), ["Paid", invoice.paid],
      Number(invoice.balance) < 0 ? ["To give back", invoice.balance.replace("-", ""), true] : ["Due", invoice.balance, due]]} />
    {above(invoice.credit_approved) && due && <p>Credit of {rupees(invoice.credit_approved)} is approved. The amount stays due.</p>}
    <div className="ipd-actions">{actions}<Button type="button" variant="secondary" onClick={() => window.print()}>Print invoice</Button></div>
  </Card>;
}

/** The invoice as printed. */
function InvoicePaper({ invoice, printable }: { invoice: Invoice; printable: boolean }) {
  const draft = invoice.status === "draft";
  const totals: [string, string][] = [["Total before discount", invoice.gross], ...(isZero(invoice.discount) ? [] : [["Discount", `-${invoice.discount}`] as [string, string]]),
    ...(isZero(invoice.tax) ? [] : [["Taxable amount", invoice.taxable], ["Tax", invoice.tax]] as [string, string][]), ["Total", invoice.total]];
  return <Card className={`bill-paper ${printable ? "bill-print" : ""}`}>
    {invoice.seller && <div className="bill-paper-head"><h2>{invoice.seller.legal_name}</h2><p>{invoice.seller.address}</p><p>PAN/VAT {invoice.seller.tax_number}</p></div>}
    {draft && <FeedbackMessage kind="notice">Draft. Not an invoice.</FeedbackMessage>}
    <dl className="er-facts er-facts-row">
      <div><dt>Invoice</dt><dd>{invoice.number || "No number yet"}</dd></div>
      {!draft && <div><dt>Date</dt><dd>{invoice.issued_date_bs} BS ({formatHospitalDateTime(invoice.finalised_at!)})</dd></div>}
      <div><dt>Patient</dt><dd>{invoice.issued_name || invoice.patient_name}, {invoice.patient_uhid}</dd></div>
      {invoice.admission_number && <div><dt>Admission</dt><dd>{invoice.admission_number}</dd></div>}
      {invoice.buyer_name && <div><dt>Bill to</dt><dd>{invoice.buyer_name}{invoice.buyer_tax_number && `, PAN ${invoice.buyer_tax_number}`}</dd></div>}
      {invoice.payer_name && <div><dt>Prices of</dt><dd>{invoice.payer_name}</dd></div>}
      {!draft && <div><dt>Issued by</dt><dd>{invoice.issued_by_name}</dd></div>}
    </dl>
    <DataTable><thead><tr><th>Description</th><th className="bill-num">Quantity</th><th className="bill-num">Rate</th><th className="bill-num">Amount</th></tr></thead>
      <tbody>{invoice.lines.map((line) => <tr key={line.id}><td>{line.description}<small>{line.code}{line.tax_name && ` · ${line.tax_name} ${Number(line.tax_rate)}%`}
        {above(line.covered) && ` · ${Number(line.covered)} included in the package`}</small></td>
        <td className="bill-num">{Number(line.quantity)}</td><td className="bill-num">{line.unit_price === null ? <span className="er-over">Not set</span> : rupees(line.unit_price)}</td><td className="bill-num">{rupees(line.gross)}</td></tr>)}</tbody>
      <tfoot>{totals.map(([label, value]) => <tr key={label}><th colSpan={3} className="bill-num">{label}</th><td className="bill-num">{rupees(value)}</td></tr>)}</tfoot></DataTable>
    {invoice.credit_notes.length > 0 && <p>Credit notes: {invoice.credit_notes.map((row) => `${row.number} (${rupees(row.total)})`).join(", ")}. Net {rupees((Number(invoice.total) - Number(invoice.credited)).toFixed(2))}.</p>}
  </Card>;
}

function History({ invoice, onReceipt }: { invoice: Invoice; onReceipt: (receipt: Receipt) => void }) {
  const by = (row: { recorded_by_name: string; created_at: string }) => `${row.recorded_by_name}, ${formatHospitalDateTime(row.created_at)}`;
  const open = invoice.refunds.filter((row) => row.status !== "paid");
  if (invoice.receipts.length + invoice.deposit_entries.length + invoice.credit_notes.length + invoice.credit_approvals.length + open.length === 0) return null;
  return <Card className="er-stack"><h2>What happened to this bill</h2><ul className="er-history">
    {invoice.receipts.map((row) => <li key={row.id}><span><strong>{rupees(row.amount)}</strong> {RECEIPT_TITLES[row.kind]} {row.number}, {row.tenders.map((tender) => METHODS[tender.method]).join(" and ")}</span>
      <span className="field-help">{by(row)}</span><span><Button type="button" variant="quiet" className="button-sm" onClick={() => onReceipt(row)}>Show slip</Button></span></li>)}
    {invoice.deposit_entries.map((row) => <li key={row.id}><span><strong>{rupees(row.amount.replace("-", ""))}</strong> {DEPOSIT_KINDS[row.kind]}</span><span className="field-help">{by(row)}</span></li>)}
    {invoice.credit_notes.map((row) => <li key={row.id}><span><strong>{rupees(row.total)}</strong> Credit note {row.number}: {row.reason}{row.bill_again && " (to be billed again)"}</span>
      <span className="field-help">{row.lines.map((line) => `${line.description} × ${Number(line.quantity)}`).join(", ")} · {by(row)}</span></li>)}
    {invoice.credit_approvals.map((row) => <li key={row.id}><span><strong>{rupees(row.amount)}</strong> may be paid later{row.payer_name && ` by ${row.payer_name}`}{row.due_date && `, due ${row.due_date}`}: {row.reason}</span><span className="field-help">{by(row)}</span></li>)}
    {open.map((row) => <li key={row.id}><span><strong>{rupees(row.amount)}</strong> refund, {REFUND_STATUS[row.status].toLowerCase()}: {row.reason}</span><span className="field-help">{by(row)}{row.decision_note && ` · ${row.decision_note}`}</span></li>)}
  </ul></Card>;
}
