import "./pharmacy.css";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Badge, Button, Card, DataTable, EmptyState, LoadingState, PageHeader } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { adjustControlled, fetchControlledBalances, fetchRegister, recordCount, type ControlledBalance, type RegisterPage } from "./api";
import { amount, errorText, NO_WITNESS } from "./helpers";
import { Messages, WitnessFields } from "./shared";

const ENTRY_LABELS: Record<string, string> = {
  grn: "Received", transfer_in: "Transfer in", transfer_out: "Transfer out", dispense: "Dispensed", return_in: "Returned to stock",
  return_destroy: "Returned, to destroy", adjustment: "Correction", consume: "Used",
};

export default function NarcoticsPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<ControlledBalance[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(() => {
    let active = true;
    fetchControlledBalances().then((next) => { if (active) { setRows(next); setError(null); } }).catch((reason) => { if (active) setError(errorText(reason)); });
    return () => { active = false; };
  }, []);
  useEffect(load, [load]);

  const key = (row: ControlledBalance) => `${row.store_id}:${row.item_id}`;
  const current = rows?.find((row) => key(row) === selected);
  const uncounted = rows?.filter((row) => !row.counted_today).length ?? 0;
  return <div className="page-stack pharmacy-page">
    <PageHeader eyebrow="PHARMACY & SUPPLY" title="Controlled drugs" description="The register of every movement, and the daily count by two people." />
    <Messages error={error} notice={notice} />
    {current ? <>
      <Card><div className="rx-head"><div className="rx-patient"><strong>{current.item_name}</strong><small>{current.store_code} · {current.store_name}</small></div>
        <span>Balance <strong>{amount(current.balance)}</strong> {current.issue_unit}</span><Button type="button" variant="secondary" onClick={() => setSelected(null)}>Back to all</Button></div></Card>
      <Register key={`${selected}-${current.balance}-${current.last_count?.id ?? ""}`} row={current} canCount={hasPermission(user, "narcotics.write")} canAdjust={hasPermission(user, "narcotics.adjust")}
        onSaved={(message) => { setNotice(message); load(); }} />
    </> : <Card>
      <h2>Balances</h2>
      {!rows ? !error && <LoadingState label="Loading balances…" /> : !rows.length ? <EmptyState title="No controlled drugs in stock" description="Items marked as controlled in the catalogue appear here once they are received." /> : <>
        <p className="hint">{uncounted ? `${uncounted} still to count today.` : "Everything is counted today."}</p>
        <DataTable className="rx-cards">
          <thead><tr><th>Drug</th><th>Store</th><th>Register balance</th><th>Today's count</th><th>Last count</th><th><span className="sr-only">Open</span></th></tr></thead>
          <tbody>{rows.map((row) => <tr key={key(row)}>
            <td data-label="Drug"><strong>{row.item_name}</strong><small>{row.sku}</small></td><td data-label="Store">{row.store_code}</td>
            <td data-label="Register balance"><strong>{amount(row.balance)}</strong> {row.issue_unit}</td>
            <td data-label="Today's count"><Badge tone={row.counted_today ? "success" : "warning"}>{row.counted_today ? "Counted" : "Not counted"}</Badge></td>
            <td data-label="Last count">{row.last_count ? <>{row.last_count.counted_on}<small>{Number(row.last_count.difference) ? `Difference ${amount(row.last_count.difference)}` : "Matched"}</small></> : "Never"}</td>
            <td><Button type="button" variant="secondary" aria-label={`Open register of ${row.item_name} in ${row.store_code}`} onClick={() => { setNotice(null); setSelected(key(row)); }}>Open</Button></td>
          </tr>)}</tbody>
        </DataTable></>}
    </Card>}
  </div>;
}

function Register({ row, canCount, canAdjust, onSaved }: { row: ControlledBalance; canCount: boolean; canAdjust: boolean; onSaved: (message: string) => void }) {
  const [page, setPage] = useState<RegisterPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { store_id, item_id } = row;
  useEffect(() => {
    let active = true;
    fetchRegister(store_id, item_id).then((next) => { if (active) setPage(next); }).catch((reason) => { if (active) setError(errorText(reason)); });
    return () => { active = false; };
  }, [store_id, item_id]);
  if (!page) return <Card>{error ? <Messages error={error} /> : <LoadingState label="Loading register…" />}</Card>;
  return <>
    {canCount && <CountForm row={row} onSaved={onSaved} />}
    {canAdjust && <AdjustForm row={row} batches={page.batches} onSaved={onSaved} />}
    <Card>
      <h2>Register</h2>
      <DataTable className="rx-cards">
        <thead><tr><th>No.</th><th>When</th><th>Entry</th><th>Quantity</th><th>Balance</th><th>Patient and doctor</th><th>Signed by</th></tr></thead>
        <tbody>{page.entries.map((entry) => <tr key={entry.id}>
          <td data-label="No.">{entry.sequence}</td><td data-label="When">{formatHospitalDateTime(entry.created_at)}</td>
          <td data-label="Entry">{ENTRY_LABELS[entry.entry_type] ?? entry.entry_type}<small>{entry.reference} · batch {entry.batch_no}{entry.reason && ` · ${entry.reason}`}</small></td>
          <td data-label="Quantity">{Number(entry.qty_delta) ? `${Number(entry.qty_delta) > 0 ? "+" : ""}${amount(entry.qty_delta)}` : `${amount(entry.quantity)} (not in balance)`}</td>
          <td data-label="Balance"><strong>{amount(entry.balance_after)}</strong></td>
          <td data-label="Patient and doctor">{entry.patient ?? "None"}{entry.prescriber && <small>{entry.prescriber}</small>}</td>
          <td data-label="Signed by">{entry.recorded_by ?? "system"}<small>{entry.witness ? `Witness ${entry.witness}` : "No witness needed"}</small></td>
        </tr>)}</tbody>
      </DataTable>
    </Card>
    <Card>
      <h2>Counts</h2>
      {page.counts.length ? <ul className="rx-list">{page.counts.map((count) => <li key={count.id}>
        <strong>{Number(count.difference) ? `Difference ${amount(count.difference)}` : "Matched"}: counted {amount(count.counted_quantity)}, register {amount(count.book_balance)}</strong>
        <small>{formatHospitalDateTime(count.created_at)} · {count.counted_by} with {count.witness}{count.discrepancy_note && ` · ${count.discrepancy_note}`}</small></li>)}</ul> : <p className="hint">Not counted yet.</p>}
    </Card>
  </>;
}

function useSignedForm(onSaved: (message: string) => void) {
  const [witness, setWitness] = useState(NO_WITNESS);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function send(task: () => Promise<unknown>, message: string) {
    setBusy(true); setError(null);
    try { await task(); onSaved(message); } catch (reason) { setError(errorText(reason)); setWitness((current) => ({ ...current, password: "" })); }
    setBusy(false);
  }
  return { witness, setWitness, busy, error, send };
}

function CountForm({ row, onSaved }: { row: ControlledBalance; onSaved: (message: string) => void }) {
  const { witness, setWitness, busy, error, send } = useSignedForm(onSaved);
  const [form, setForm] = useState({ counted_quantity: "", note: "" });
  const differs = form.counted_quantity !== "" && Number(form.counted_quantity) !== Number(row.balance);
  return <Card>
    <h2>Count the stock</h2>
    <form className="rx-form" onSubmit={(event: FormEvent) => { event.preventDefault(); void send(() => recordCount({ store_id: row.store_id, item_id: row.item_id, ...form, witness }), "Count recorded."); }}>
      <div className="form-grid">
        <label>Counted ({row.issue_unit})<input type="number" required min="0" step="0.01" value={form.counted_quantity} onChange={(event) => setForm({ ...form, counted_quantity: event.target.value })} /></label>
        {differs && <label>The register says {amount(row.balance)}. What was found, and who was told?<input required maxLength={250} value={form.note} onChange={(event) => setForm({ ...form, note: event.target.value })} /></label>}
      </div>
      <WitnessFields value={witness} onChange={setWitness} />
      <Messages error={error} />
      <div className="rx-actions"><Button type="submit" disabled={busy}>{differs ? "Record count with difference" : "Record count"}</Button></div>
    </form>
  </Card>;
}

function AdjustForm({ row, batches, onSaved }: { row: ControlledBalance; batches: RegisterPage["batches"]; onSaved: (message: string) => void }) {
  const { witness, setWitness, busy, error, send } = useSignedForm(onSaved);
  const [form, setForm] = useState({ batch_id: "", qty_delta: "", reason: "" });
  return <Card>
    <h2>Correct the stock after an investigation</h2>
    <form className="rx-form" onSubmit={(event: FormEvent) => { event.preventDefault(); void send(() => adjustControlled({ store_id: row.store_id, item_id: row.item_id, ...form, witness }), "Correction recorded in the register."); }}>
      <div className="form-grid">
        <label>Batch<select required value={form.batch_id} onChange={(event) => setForm({ ...form, batch_id: event.target.value })}><option value="">Choose</option>{batches.map((batch) => <option key={batch.id} value={batch.id}>{batch.batch_no} · {amount(batch.qty_on_hand)}</option>)}</select></label>
        <label>Change, for example -2 or 2<input type="number" required step="0.01" value={form.qty_delta} onChange={(event) => setForm({ ...form, qty_delta: event.target.value })} /></label>
        <label>Reason<input required maxLength={250} value={form.reason} onChange={(event) => setForm({ ...form, reason: event.target.value })} /></label>
      </div>
      <WitnessFields value={witness} onChange={setWitness} />
      <Messages error={error} />
      <div className="rx-actions"><Button type="submit" disabled={busy}>Record correction</Button></div>
    </form>
  </Card>;
}
