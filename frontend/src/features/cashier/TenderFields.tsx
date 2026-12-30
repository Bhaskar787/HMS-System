import { Button, SelectInput, TextInput } from "../../shared/components/ui";
import type { Method, Tender } from "../billing/api";
import { amount, METHODS, rupees, tenderTotal } from "../billing/presentation";

/** One line per way of paying. Everything except cash needs its reference number. */
export function TenderFields({ rows, onChange, label = "How is it paid?" }: { rows: Tender[]; onChange: (rows: Tender[]) => void; label?: string }) {
  const set = (index: number, change: Partial<Tender>) => onChange(rows.map((row, at) => at === index ? { ...row, ...change } : row));
  const total = tenderTotal(rows);
  return <fieldset className="bill-tenders"><legend>{label}</legend>
    {rows.map((row, index) => <div key={index} className="er-inline-form">
      <label>Method<SelectInput value={row.method} onChange={(event) => set(index, { method: event.target.value as Method, reference: "" })}>
        {Object.entries(METHODS).map(([value, name]) => <option key={value} value={value}>{name}</option>)}</SelectInput></label>
      <label>Amount (Rs)<TextInput required inputMode="decimal" value={row.amount} onChange={(event) => set(index, { amount: event.target.value })} /></label>
      {row.method !== "cash" && <label>Reference number<TextInput required maxLength={80} value={row.reference} onChange={(event) => set(index, { reference: event.target.value })} /></label>}
      {rows.length > 1 && <Button type="button" variant="quiet" onClick={() => onChange(rows.filter((_, at) => at !== index))}>Remove</Button>}
    </div>)}
    <div className="ipd-actions">
      {rows.length < 6 && <Button type="button" variant="quiet" onClick={() => onChange([...rows, { method: "card", amount: "", reference: "" }])}>Split with another method</Button>}
      {rows.length > 1 && total !== null && <span className="bill-total">Total {rupees(amount(total))}</span>}
    </div>
  </fieldset>;
}
