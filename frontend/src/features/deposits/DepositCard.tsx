import { useCallback, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button, Card, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import type { Receipt, Tender } from "../billing/api";
import { Figures, Reveal } from "../billing/common";
import { useMoneySave } from "../billing/hooks";
import { above, DEPOSIT_KINDS, rupees, tenderProblem } from "../billing/presentation";
import { TenderFields } from "../cashier/TenderFields";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { fetchDeposits, receiveDeposit, requestDepositRefund } from "./api";

/** The money the hospital holds for one patient, and every movement of it. */
export function DepositCard({ patientId, canWrite, onReceipt, onChange }: {
  patientId: string; canWrite: boolean; onReceipt: (receipt: Receipt) => void; onChange: () => void;
}) {
  const fetcher = useCallback(() => fetchDeposits(patientId), [patientId]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load the deposit.");
  const changed = () => { reload(); onChange(); };
  return <Card className="er-stack"><h2>Deposit</h2>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading deposit…" />
    {data && <>
      <Figures rows={[["Held for the patient", data.balance], ...(data.available !== data.balance ? [["Free to use", data.available] as [string, string]] : [])]} />
      {canWrite && <div className="ipd-actions">
        <Reveal label="Receive deposit">{(close) => <ReceiveForm patientId={patientId} onClose={close} onDone={(receipt) => { close(); onReceipt(receipt); changed(); }} />}</Reveal>
        {above(data.available) && <Reveal label="Give deposit back">{(close) => <RefundForm limit={data.available} title="Give deposit back" onClose={close}
          onSubmit={(amount, reason) => requestDepositRefund(patientId, amount, reason)} onDone={() => { close(); changed(); }} />}</Reveal>}
      </div>}
      {data.entries.length > 0 && <ul className="er-history">{data.entries.map((row) => <li key={row.id}>
        <span><strong>{rupees(row.amount)}</strong> {DEPOSIT_KINDS[row.kind]}</span>
        <span className="field-help">{[row.receipt_number, row.invoice_number, formatHospitalDateTime(row.created_at), row.recorded_by_name].filter(Boolean).join(" · ")}</span></li>)}</ul>}
    </>}
  </Card>;
}

function ReceiveForm({ patientId, onDone, onClose }: { patientId: string; onDone: (receipt: Receipt) => void; onClose: () => void }) {
  const [rows, setRows] = useState<Tender[]>([{ method: "cash", amount: "", reference: "" }]);
  const [note, setNote] = useState("");
  const { busy, save, error } = useMoneySave();
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(async (key) => onDone(await receiveDeposit(patientId, rows, note, key)));
  }
  return <form className="er-stack" onSubmit={submit}><h3>Receive deposit</h3>
    <TenderFields rows={rows} onChange={setRows} />
    <label className="er-field">Note (optional)<TextInput maxLength={250} value={note} onChange={(event) => setNote(event.target.value)} /></label>
    {error}
    <div className="ipd-actions"><Button type="submit" disabled={busy || Boolean(tenderProblem(rows, null, true))}>{busy ? "Saving…" : "Receive"}</Button>
      <Button type="button" variant="quiet" disabled={busy} onClick={onClose}>Close</Button></div>
  </form>;
}

/** Ask to give money back. Above the hospital's limit another person approves; then a cashier pays it. */
export function RefundForm({ limit, title, onSubmit, onDone, onClose }: {
  limit: string; title: string; onSubmit: (amount: string, reason: string) => Promise<unknown>; onDone: () => void; onClose: () => void;
}) {
  const [value, setValue] = useState(limit);
  const [reason, setReason] = useState("");
  const { busy, save, error } = useSave();
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (await save(() => onSubmit(value, reason))) { toast.success("Refund recorded. Pay it from the Cashier page."); onDone(); }
  }
  return <form className="er-stack" onSubmit={(event) => void submit(event)}><h3>{title}</h3>
    <div className="bill-form"><label>Amount (at most {rupees(limit)})<TextInput required inputMode="decimal" value={value} onChange={(event) => setValue(event.target.value)} /></label>
      <label>Reason<TextInput required maxLength={250} value={reason} onChange={(event) => setReason(event.target.value)} /></label></div>
    {error}
    <div className="ipd-actions"><Button type="submit" disabled={busy || !reason.trim()}>Request refund</Button>
      <Button type="button" variant="quiet" disabled={busy} onClick={onClose}>Close</Button></div>
  </form>;
}
