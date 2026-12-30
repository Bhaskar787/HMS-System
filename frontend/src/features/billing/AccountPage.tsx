import { useCallback, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, DataTable, EmptyState, PageHeader, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { useAuth } from "../auth/AuthProvider";
import { ReceiptSlip } from "../cashier/ReceiptSlip";
import { DepositCard } from "../deposits/DepositCard";
import { LoadStatus, ReasonForm } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { patientDate, patientSexLabel } from "../patients/patientFormatting";
import { addDeskCharge, createDraft, fetchAccount, fetchServices, fetchSetup, waiveCharge, type Charge, type ChargeGroup, type Payer, type Receipt, type Service } from "./api";
import { Figures, Reveal } from "./common";
import { useMoneySave } from "./hooks";
import { InvoiceTable } from "./lists";
import { amount, invoicePath, paisa, REFUND_STATUS, rupees } from "./presentation";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import "./billing.css";

/** One patient's money: what waits to be billed, the bills, the deposit and the refunds. */
export default function AccountPage() {
  const { patientId = "" } = useParams();
  const { user } = useAuth();
  const fetcher = useCallback(() => Promise.all([fetchAccount(patientId), fetchSetup()]), [patientId]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load this account.");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [account, setup] = data ?? [];
  const canWrite = hasPermission(user, "billing.write");
  const deposits = account?.deposits_on && isModuleEnabled(user, "cashier") && hasPermission(user, "deposits.read");
  const due = account?.invoices.filter((row) => row.status === "finalised").reduce((sum, row) => sum + Math.max(0, paisa(row.balance) ?? 0), 0) ?? 0;
  return <div className="page-stack">
    <PageHeader eyebrow="Billing" title={account?.patient.name ?? "Patient account"} description={account && `${account.patient.uhid}, ${patientSexLabel(account.patient.sex)}, born ${patientDate(account.patient.dob)}`}
      actions={<Link className="button button-secondary" to="/billing">All patients</Link>} />
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading account…" />
    {receipt && <ReceiptSlip receipt={receipt} onClose={() => setReceipt(null)} />}
    {account && setup && <>
      {!account.is_set_up && <FeedbackMessage kind="notice">The hospital has not saved its billing rules yet, so invoices cannot be finalised. Ask the accounts manager.</FeedbackMessage>}
      {account.cancelled_after_billing.map((row) => <FeedbackMessage key={row.id} kind="error">{row.description} was cancelled after it was billed ({row.source_cancel_reason}). A credit note is due on <Link to={invoicePath(row.invoice_id)}>{row.invoice_number}</Link>.</FeedbackMessage>)}
      <Figures rows={[["Due now", amount(due), due > 0], ["Deposit held", account.deposit]]} />
      {account.groups.length === 0 && <EmptyState title="Nothing is waiting to be billed" description="Work recorded by the departments appears here by itself." />}
      {account.groups.map((group) => <GroupCard key={group.admission?.id ?? "op"} group={group} patientId={patientId} canWrite={canWrite} canWaive={hasPermission(user, "billing.approve")}
        payers={setup.payers.filter((row) => row.is_active)} onChange={reload} />)}
      {canWrite && <Reveal label="Add a charge by hand">{(close) => <DeskCharge patientId={patientId} onClose={close} onDone={() => { close(); reload(); }} />}</Reveal>}
      {account.invoices.length > 0 && <Card className="er-stack"><h2>Invoices</h2><InvoiceTable rows={account.invoices} showPatient={false} /></Card>}
      {deposits && <DepositCard patientId={patientId} canWrite={hasPermission(user, "deposits.write")} onReceipt={(row) => { setReceipt(row); window.scrollTo({ top: 0 }); }} onChange={reload} />}
      {account.refunds.length > 0 && <Card className="er-stack"><h2>Refunds</h2><ul className="er-history">{account.refunds.map((row) => <li key={row.id}>
        <span><strong>{rupees(row.amount)}</strong> {REFUND_STATUS[row.status]}: {row.reason}</span>
        <span className="field-help">{row.invoice_number || "Deposit"} · asked by {row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}{row.decision_note && ` · ${row.decision_note}`}</span></li>)}</ul></Card>}
    </>}
  </div>;
}

function GroupCard({ group, patientId, payers, canWrite, canWaive, onChange }: {
  group: ChargeGroup; patientId: string; payers: Payer[]; canWrite: boolean; canWaive: boolean; onChange: () => void;
}) {
  const navigate = useNavigate();
  const [payer, setPayer] = useState("");
  const [left, setLeft] = useState<string[]>([]);
  const { busy, save, error } = useSave();
  const stay = group.admission;
  const draft = group.charges.find((row) => row.draft_id)?.draft_id;
  const free = group.charges.filter((row) => !row.draft_id);
  const chosen = free.filter((row) => !left.includes(row.id)).map((row) => row.id);
  const inBed = stay?.status === "admitted";
  const label = !stay ? "Make the bill" : inBed ? "Make an interim bill" : "Make the final bill";
  const start = () => void save(async () => {
    const invoice = await createDraft(patientId, { admission_id: stay?.id ?? null, payer_id: payer || null, ...(left.length ? { charge_ids: chosen } : {}) });
    navigate(invoicePath(invoice.id));
  });
  return <Card className="er-stack">
    <div className="ipd-bar"><div><h2>{stay ? `Admission ${stay.number}` : "Outpatient and other work"}</h2>
      {stay && <p className="field-help">{inBed ? "In bed" : "Left the ward"}, admitted {formatHospitalDateTime(stay.admitted_at)}{stay.closed_at && `, left ${formatHospitalDateTime(stay.closed_at)}`}</p>}</div>
      {group.unpriced > 0 && <Badge tone="warning">{group.unpriced} without a price</Badge>}</div>
    {group.charges.length === 0 ? <p className="field-help">No charge is waiting. An interim bill collects the bed days completed so far.</p>
      : <DataTable><thead><tr>{canWrite && !draft && <th><span className="sr-only">Bill now</span></th>}<th>What</th><th>When</th><th className="bill-num">Quantity</th><th className="bill-num">Price each</th>{canWaive && <th><span className="sr-only">Actions</span></th>}</tr></thead>
        <tbody>{group.charges.map((row) => <ChargeRow key={row.id} row={row} canWaive={canWaive && !row.draft_id} onChange={onChange}
          {...(canWrite && !draft ? { checked: !left.includes(row.id), onCheck: () => setLeft(left.includes(row.id) ? left.filter((id) => id !== row.id) : [...left, row.id]) } : {})} />)}</tbody></DataTable>}
    {group.charges.length > 0 && <p className="bill-total">Before discount: {rupees(group.total)}{group.unpriced > 0 && ", without the unpriced lines"}</p>}
    {error}
    {canWrite && (draft ? <div><Link className="button button-primary" to={invoicePath(draft)}>Open the draft bill</Link></div>
      : <div className="er-inline-form">{payers.length > 0 && <label>Prices of<SelectInput value={payer} onChange={(event) => setPayer(event.target.value)}><option value="">The hospital (general prices)</option>
        {payers.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>}
        <Button type="button" disabled={busy || (group.charges.length > 0 && chosen.length === 0)} onClick={start}>{busy ? "Preparing…" : label}</Button></div>)}
  </Card>;
}

function ChargeRow({ row, checked, onCheck, canWaive, onChange }: { row: Charge; checked?: boolean; onCheck?: () => void; canWaive: boolean; onChange: () => void }) {
  const [waiving, setWaiving] = useState(false);
  const { busy, save, error } = useSave();
  return <><tr>{onCheck && <td><label className="bill-check"><input type="checkbox" checked={checked} onChange={onCheck} aria-label={`Bill ${row.description} now`} /></label></td>}
    <td>{row.description}<small>{row.service_code}</small></td><td>{formatHospitalDateTime(row.occurred_at)}</td><td className="bill-num">{Number(row.quantity)}</td>
    <td className="bill-num">{row.price === null ? "" : rupees(row.price)}{row.problem && <small className="er-over">{row.problem}</small>}</td>
    {(canWaive || row.draft_id) && <td>{canWaive && <Button type="button" variant="quiet" className="button-sm" onClick={() => setWaiving(!waiving)}>Do not bill</Button>}</td>}</tr>
    {waiving && <tr><td colSpan={6}>{error}<ReasonForm label="Why is this not billed?" action="Cancel the charge" danger busy={busy} maxLength={250} onCancel={() => setWaiving(false)}
      onSubmit={(reason) => void save(() => waiveCharge(row.id, reason)).then((done) => { if (done) { toast.success("Charge cancelled."); onChange(); } })} /></td></tr>}</>;
}

function DeskCharge({ patientId, onDone, onClose }: { patientId: string; onDone: () => void; onClose: () => void }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<Service[] | null>(null);
  const [service, setService] = useState<Service | null>(null);
  const [quantity, setQuantity] = useState("1");
  const { busy, save, error } = useMoneySave();
  const search = (event: FormEvent) => { event.preventDefault(); void save(async () => setFound((await fetchServices(text.trim())).filter((row) => row.is_active))); };
  return <><h3>Add a charge by hand</h3>
    <p className="field-help">Only for work that no department records in the system. Lab orders, consultations, medicines and bed days arrive by themselves.</p>
    {service ? <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); void save((key) => addDeskCharge(patientId, { service_id: service.id, quantity }, key)).then((done) => { if (done) onDone(); }); }}>
      <p><strong>{service.name}</strong> {service.price === null ? "no price yet" : rupees(service.price)}</p>
      <label>Quantity<TextInput required inputMode="decimal" className="bill-qty" value={quantity} onChange={(event) => setQuantity(event.target.value)} /></label>
      <Button type="submit" disabled={busy}>Add charge</Button><Button type="button" variant="quiet" disabled={busy} onClick={() => setService(null)}>Choose another</Button></form>
      : <form className="er-search" onSubmit={search}><label>Find a service<TextInput required value={text} onChange={(event) => setText(event.target.value)} /></label>
        <Button type="submit" variant="secondary" disabled={busy}>Search</Button><Button type="button" variant="quiet" onClick={onClose}>Close</Button></form>}
    {error}
    {!service && found && (found.length === 0 ? <p className="field-help">No service matches. It has to be on the price list first.</p>
      : <ul className="er-results">{found.slice(0, 20).map((row) => <li key={row.id}><span><strong>{row.name}</strong> {row.code} · {row.price === null ? "no price yet" : rupees(row.price)}</span>
        <Button type="button" variant="secondary" className="button-sm" onClick={() => setService(row)}>Choose</Button></li>)}</ul>)}</>;
}
