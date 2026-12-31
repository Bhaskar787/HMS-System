import { useCallback, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, DataTable, EmptyState, PageHeader, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { useAuth } from "../auth/AuthProvider";
import type { Receipt, Refund, Tender } from "../billing/api";
import { Figures, Reveal } from "../billing/common";
import { useMoneySave } from "../billing/hooks";
import { above, amount, isZero, METHODS, paisa, RECEIPT_TITLES, REFUND_STATUS, rupees, tenderProblem, tenderTotal } from "../billing/presentation";
import { LoadStatus, PatientPicker } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import {
  acceptHandover, closeShift, fetchMyShift, fetchReceipt, fetchRefunds, fetchShift, fetchShifts, openShift, payRefund, withdrawRefund,
  type MyShift, type Person, type Shift, type ShiftDetail,
} from "./api";
import { ReceiptSlip } from "./ReceiptSlip";
import { TenderFields } from "./TenderFields";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import "../billing/billing.css";

type Tab = "shift" | "refunds" | "shifts";

export default function CashierPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const works = hasPermission(user, "cashier.write");
  const tabs: [Tab, string][] = [...(works ? [["shift", "My shift"] as [Tab, string]] : []), ["refunds", "Refunds"], ["shifts", "Shifts and handover"]];
  const [tab, setTab] = useState<Tab>(tabs[0][0]);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const billing = isModuleEnabled(user, "billing") && hasPermission(user, "billing.read");
  return <div className="page-stack">
    <PageHeader eyebrow="Billing" title="Cashier" description="Your cash drawer, receipts, refunds and handover." />
    {receipt && <ReceiptSlip receipt={receipt} onClose={() => setReceipt(null)} />}
    {works && billing && <Card className="er-stack"><h2>Take a payment or deposit</h2>
      <PatientPicker onPick={(patient) => navigate(`/billing/patients/${patient.id}`)} /></Card>}
    <div className="tabs er-tabs" role="tablist" aria-label="Cashier sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>{label}</button>)}
    </div>
    {tab === "shift" && <MyShiftPanel onReceipt={setReceipt} />}
    {tab === "refunds" && <RefundsPanel canPay={works} onReceipt={setReceipt} />}
    {tab === "shifts" && <ShiftsPanel onReceipt={setReceipt} />}
  </div>;
}

function MyShiftPanel({ onReceipt }: { onReceipt: (receipt: Receipt) => void }) {
  const { data, setData, problem, reload } = useLoad(fetchMyShift, "Could not load your shift.");
  return <div className="er-stack">
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading your shift…" />
    {data && (data.shift ? <>
      <ShiftCard shift={data.shift} people={data.people} onClosed={reload} />
      <ReceiptTable shift={data.shift} onReceipt={onReceipt} />
    </> : <OpenShift onOpen={setData} />)}
  </div>;
}

function OpenShift({ onOpen }: { onOpen: (data: MyShift) => void }) {
  const [counter, setCounter] = useState("");
  const [cash, setCash] = useState("");
  const { busy, save, error } = useSave();
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(async () => onOpen(await openShift(counter, cash)));
  }
  return <Card className="er-stack"><h2>Open your shift</h2>
    <p className="field-help">Count the cash in the drawer first. Payments, deposits and refunds are only possible with an open shift.</p>
    <form className="er-inline-form" onSubmit={submit}>
      <label>Counter<TextInput required maxLength={60} value={counter} onChange={(event) => setCounter(event.target.value)} /></label>
      <label>Cash in the drawer (Rs)<TextInput required inputMode="decimal" value={cash} onChange={(event) => setCash(event.target.value)} /></label>
      <Button type="submit" disabled={busy || !counter.trim() || paisa(cash) === null}>Open shift</Button>
    </form>{error}</Card>;
}

function ShiftCard({ shift, people, onClosed }: { shift: ShiftDetail; people: Person[]; onClosed: () => void }) {
  const open = shift.status === "open";
  return <Card className="er-stack">
    <div className="ipd-bar"><div><h2>Shift {shift.number}</h2><p className="field-help">{shift.cashier_name}, {shift.counter}. Opened {formatHospitalDateTime(shift.opened_at)}
      {shift.closed_at && `, closed ${formatHospitalDateTime(shift.closed_at)} by ${shift.closed_by_name}`}.</p></div>
      <Badge tone={open ? "success" : "neutral"}>{open ? "Open" : "Closed"}</Badge></div>
    <Figures rows={[["Opening cash", shift.opening_cash], ["Cash in", shift.cash_in], ["Cash out", shift.cash_out],
      [open ? "Cash in the drawer now" : "Expected cash", shift.drawer_cash],
      ...(shift.counted_cash === null ? [] : [["Counted", shift.counted_cash], ["Difference", shift.variance!, !isZero(shift.variance!)]] as [string, string, boolean?][])]} />
    {shift.variance_reason && <p>Reason for the difference: {shift.variance_reason}</p>}
    {shift.methods.length > 0 && <ul className="er-history">{shift.methods.map((row) => <li key={row.method}><span><strong>{METHODS[row.method]}</strong> {rupees(row.net)}</span>
      {above(row.returned) && <span className="field-help">{rupees(row.received)} received, {rupees(row.returned)} given back</span>}</li>)}</ul>}
    {open ? <Reveal label="Close shift">{(close) => <CloseShift shift={shift} people={people} onClose={close} onDone={onClosed} />}</Reveal>
      : <Handover shift={shift} onDone={onClosed} />}
  </Card>;
}

function CloseShift({ shift, people, onDone, onClose }: { shift: ShiftDetail; people: Person[]; onDone: () => void; onClose: () => void }) {
  const [counted, setCounted] = useState("");
  const [reason, setReason] = useState("");
  const [to, setTo] = useState("");
  const { busy, save, error } = useSave();
  const value = paisa(counted);
  const difference = value === null ? 0 : value - (paisa(shift.drawer_cash) ?? 0);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (await save(() => closeShift(shift.id, { counted_cash: counted, variance_reason: reason, handed_to_id: to ? Number(to) : null }))) { toast.success("Shift closed."); onDone(); }
  }
  return <form className="er-stack" onSubmit={(event) => void submit(event)}><h3>Close shift</h3>
    <div className="bill-form">
      <label>Cash counted (Rs)<TextInput required inputMode="decimal" value={counted} onChange={(event) => setCounted(event.target.value)} /></label>
      {people.length > 0 && <label>Hand the cash to<SelectInput value={to} onChange={(event) => setTo(event.target.value)}><option value="">Nobody, it goes to the safe</option>
        {people.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>}
      {difference !== 0 && <label>Why is it {rupees(amount(Math.abs(difference)))} {difference < 0 ? "short" : "over"}?<TextInput required maxLength={300} value={reason} onChange={(event) => setReason(event.target.value)} /></label>}
    </div>
    <p className="field-help">A closed shift cannot be changed or opened again.</p>
    {error}
    <div className="ipd-actions"><Button type="submit" variant="danger" disabled={busy || value === null || (difference !== 0 && !reason.trim())}>Close shift for good</Button>
      <Button type="button" variant="quiet" disabled={busy} onClick={onClose}>Not yet</Button></div>
  </form>;
}

function Handover({ shift, onDone }: { shift: ShiftDetail; onDone: () => void }) {
  const [counted, setCounted] = useState("");
  const [note, setNote] = useState("");
  const { busy, save, error } = useSave();
  if (shift.acceptance) return <p>Cash {rupees(shift.acceptance.counted_cash)} accepted by {shift.acceptance.recorded_by_name}, {formatHospitalDateTime(shift.acceptance.created_at)}.
    {shift.acceptance.note && ` ${shift.acceptance.note}`}</p>;
  if (!shift.handed_to_name) return null;
  if (!shift.handed_to_me) return <FeedbackMessage kind="notice">Waiting for {shift.handed_to_name} to count and accept the cash.</FeedbackMessage>;
  const differs = paisa(counted) !== null && paisa(counted) !== paisa(shift.counted_cash!);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (await save(() => acceptHandover(shift.id, { counted_cash: counted, note }))) { toast.success("Handover accepted."); onDone(); }
  }
  return <form className="bill-panel er-stack" onSubmit={(event) => void submit(event)}><h3>Accept this cash</h3>
    <div className="bill-form"><label>Cash you counted (Rs)<TextInput required inputMode="decimal" value={counted} onChange={(event) => setCounted(event.target.value)} /></label>
      <label>{differs ? "Why is it different?" : "Note (optional)"}<TextInput required={differs} maxLength={300} value={note} onChange={(event) => setNote(event.target.value)} /></label></div>
    {error}
    <div><Button type="submit" disabled={busy || paisa(counted) === null || (differs && !note.trim())}>Accept cash</Button></div>
  </form>;
}

function ReceiptTable({ shift, onReceipt }: { shift: ShiftDetail; onReceipt: (receipt: Receipt) => void }) {
  if (shift.receipts.length === 0) return <EmptyState title="No receipts yet" description="Payments, deposits and refunds of this shift appear here." />;
  return <Card className="er-stack"><h2>Receipts</h2><DataTable><thead><tr><th>Number</th><th>Patient</th><th>For</th><th>Paid by</th><th className="bill-num">Amount</th><th>Time</th><th><span className="sr-only">Print</span></th></tr></thead>
    <tbody>{shift.receipts.map((row) => <tr key={row.id}><td>{row.number}</td><td>{row.patient_name}<small>{row.patient_uhid}</small></td>
      <td>{RECEIPT_TITLES[row.kind]}{row.invoice_number && <small>{row.invoice_number}</small>}</td>
      <td>{row.tenders.map((tender) => METHODS[tender.method]).join(", ")}</td>
      <td className="bill-num">{row.kind === "refund" || row.kind === "deposit_refund" ? "-" : ""}{rupees(row.amount)}</td><td>{formatHospitalTime(row.created_at)}</td>
      <td><Button type="button" variant="quiet" className="button-sm" onClick={() => { onReceipt(row); window.scrollTo({ top: 0 }); }}>Show</Button></td></tr>)}</tbody></DataTable></Card>;
}

function RefundsPanel({ canPay, onReceipt }: { canPay: boolean; onReceipt: (receipt: Receipt) => void }) {
  const { data, problem, reload } = useLoad(fetchRefunds, "Could not load refunds.", true);
  return <div className="er-stack">
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading refunds…" />
    {data && (data.length === 0 ? <EmptyState title="No refund is waiting" description="Ask for a refund from the invoice or the patient's deposit. It appears here to be paid." />
      : data.map((row) => <RefundCard key={row.id} row={row} canPay={canPay} onReload={reload} onPaid={(receipt) => { onReceipt(receipt); reload(); }} />))}
  </div>;
}

function RefundCard({ row, canPay, onPaid, onReload }: { row: Refund; canPay: boolean; onPaid: (receipt: Receipt) => void; onReload: () => void }) {
  const { busy, save, error } = useSave();
  return <Card className="er-stack">
    <div className="ipd-bar"><div className="er-who"><strong>{row.patient_name}</strong><span>{row.patient_uhid} · {row.invoice_number || "Deposit"}</span>
      <span>{row.reason}</span><span className="field-help">Asked by {row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}{row.decided_by_name && ` · approved by ${row.decided_by_name}`}</span></div>
      <div className="er-who"><strong>{rupees(row.amount)}</strong><Badge tone={row.status === "approved" ? "success" : "warning"}>{REFUND_STATUS[row.status]}</Badge></div></div>
    {error}
    {canPay && <div className="ipd-actions">
      {row.status === "approved" && <Reveal label="Pay refund">{(close) => <PayRefund row={row} onClose={close} onReload={onReload} onPaid={(receipt) => { close(); onPaid(receipt); }} />}</Reveal>}
      {row.requested_by_me && <Button type="button" variant="quiet" disabled={busy} onClick={() => void save(() => withdrawRefund(row.id)).then((done) => { if (done) onReload(); })}>Withdraw</Button>}
    </div>}
  </Card>;
}

function PayRefund({ row, onPaid, onReload, onClose }: { row: Refund; onPaid: (receipt: Receipt) => void; onReload: () => void; onClose: () => void }) {
  const [rows, setRows] = useState<Tender[]>([{ method: "cash", amount: row.amount, reference: "" }]);
  const { busy, save, error } = useMoneySave(onReload);
  const exact = tenderTotal(rows) === paisa(row.amount);
  return <form className="er-stack" onSubmit={(event) => { event.preventDefault(); void save(async (key) => onPaid(await payRefund(row.id, rows, key))); }}>
    <h3>Pay {rupees(row.amount)} back</h3><TenderFields rows={rows} onChange={setRows} label="How is it given back?" />{error}
    <div className="ipd-actions"><Button type="submit" disabled={busy || !exact || Boolean(tenderProblem(rows, null, true))}>{busy ? "Saving…" : "Paid to the patient"}</Button>
      <Button type="button" variant="quiet" disabled={busy} onClick={onClose}>Close</Button></div>
  </form>;
}

function ShiftsPanel({ onReceipt }: { onReceipt: (receipt: Receipt) => void }) {
  const [chosen, setChosen] = useState<string | null>(null);
  const { data, problem, reload } = useLoad(fetchShifts, "Could not load shifts.");
  if (chosen) return <ShiftView id={chosen} onReceipt={onReceipt} onBack={() => { setChosen(null); reload(); }} />;
  const state = (row: Shift) => row.status === "open" ? <Badge tone="success">Open</Badge>
    : row.handed_to_name && !row.acceptance ? <Badge tone="warning">{row.handed_to_me ? "Waiting for you" : "Handover not accepted"}</Badge> : <Badge>Closed</Badge>;
  return <div className="er-stack">
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading shifts…" />
    {data && (data.length === 0 ? <EmptyState title="No shifts yet" description="Your shifts and the cash handed to you appear here." />
      : <Card><DataTable><thead><tr><th>Shift</th><th>Cashier</th><th>Opened</th><th className="bill-num">Expected</th><th className="bill-num">Counted</th><th className="bill-num">Difference</th><th>State</th><th><span className="sr-only">Open</span></th></tr></thead>
        <tbody>{data.map((row) => <tr key={row.id}><td>{row.number}<small>{row.counter}</small></td><td>{row.cashier_name}</td><td>{formatHospitalDateTime(row.opened_at)}</td>
          {[row.expected_cash, row.counted_cash, row.variance].map((value, index) => <td key={index} className={`bill-num ${index === 2 && value && !isZero(value) ? "er-over" : ""}`}>{value === null ? "" : rupees(value)}</td>)}
          <td>{state(row)}</td><td><Button type="button" variant="quiet" className="button-sm" onClick={() => setChosen(row.id)}>View</Button></td></tr>)}</tbody></DataTable></Card>)}
  </div>;
}

function ShiftView({ id, onBack, onReceipt }: { id: string; onBack: () => void; onReceipt: (receipt: Receipt) => void }) {
  const fetcher = useCallback(() => fetchShift(id), [id]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load the shift.");
  const [failed, setFailed] = useState("");
  // The list in a shift may name patients this person cannot open; the slip is read again under their own access.
  const show = (row: Receipt) => { setFailed(""); fetchReceipt(row.id).then(onReceipt).catch(() => setFailed("You cannot open this receipt.")); };
  return <div className="er-stack"><div><Button type="button" variant="quiet" onClick={onBack}>Back to all shifts</Button></div>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading shift…" />
    {failed && <FeedbackMessage kind="error">{failed}</FeedbackMessage>}
    {data && <><ShiftCard shift={data} people={[]} onClosed={reload} /><ReceiptTable shift={data} onReceipt={show} /></>}</div>;
}
