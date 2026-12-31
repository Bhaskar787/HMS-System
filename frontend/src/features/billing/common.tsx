import { useState, type ReactNode } from "react";
import { Badge } from "../../shared/components/ui";
import type { InvoiceRow } from "./api";
import { invoiceState, rupees } from "./presentation";

export function InvoiceBadge({ row }: { row: InvoiceRow }) {
  const { label, tone } = invoiceState(row);
  return <Badge tone={tone}>{label}</Badge>;
}

/** Figures in a row, the important one last. */
export function Figures({ rows }: { rows: [label: string, value: string, alert?: boolean][] }) {
  return <dl className="er-counts bill-figures">{rows.map(([label, value, alert]) => <div key={label} className={alert ? "er-late" : ""}>
    <dt>{label}</dt><dd>{rupees(value)}</dd></div>)}</dl>;
}

/** A form that stays closed behind one button, so a page with many actions stays readable. */
export function Reveal({ label, danger = false, children }: { label: string; danger?: boolean; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  return open ? <div className="bill-panel er-stack">{children(() => setOpen(false))}</div>
    : <button type="button" className={`button button-${danger ? "danger" : "secondary"}`} onClick={() => setOpen(true)}>{label}</button>;
}
