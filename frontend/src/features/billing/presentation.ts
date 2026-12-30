import type { DepositEntry, Head, Invoice, InvoiceRow, Method, PayerKind, Refund, Tender } from "./api";

/* Wording and money helpers. The server decides every amount; the screens only add up what a person types. */

export const accountPath = (patientId: string) => `/billing/patients/${patientId}`;
export const invoicePath = (invoiceId: string) => `/billing/invoices/${invoiceId}`;

export const METHODS: Record<Method, string> = { cash: "Cash", card: "Card", qr: "QR", bank: "Bank transfer", cheque: "Cheque" };
export const HEADS: Record<Head, string> = {
  registration: "Registration", consultation: "Consultation", laboratory: "Laboratory", imaging: "Imaging", bed: "Bed", emergency: "Emergency",
  procedure: "Procedure and theatre", nursing: "Nursing", medicine: "Medicine and supplies", package: "Package", other: "Other",
};
export const PAYER_KINDS: Record<PayerKind, string> = { insurance: "Insurance", government: "Government scheme", corporate: "Company", other: "Other" };
export const INVOICE_KINDS: Record<InvoiceRow["kind"], string> = { op: "Outpatient bill", ip_interim: "Interim inpatient bill", ip_final: "Final inpatient bill" };
export const RECEIPT_TITLES = { payment: "Receipt", deposit: "Deposit receipt", refund: "Refund slip", deposit_refund: "Deposit refund slip" } as const;
export const DEPOSIT_KINDS: Record<DepositEntry["kind"], string> = {
  received: "Received", advance: "Paid above the bill", applied: "Used for a bill", from_bill: "Kept from an overpaid bill", refunded: "Given back",
};
export const REFUND_STATUS: Record<Refund["status"], string> = {
  requested: "Waiting for approval", approved: "Ready to pay", rejected: "Rejected", withdrawn: "Withdrawn", paid: "Paid",
};

/** Whole paisa, so that sums never pick up a rounding error. Null when it is not an amount with at most two decimals. */
export function paisa(value: string): number | null {
  const match = /^(-?)(\d{1,12})(?:\.(\d{1,2}))?$/.exec(value.trim());
  if (!match) return null;
  const whole = Number(match[2]) * 100 + Number((match[3] ?? "").padEnd(2, "0"));
  return match[1] ? -whole : whole;
}

export function amount(value: number): string {
  const digits = String(Math.abs(value)).padStart(3, "0");
  return `${value < 0 ? "-" : ""}${digits.slice(0, -2)}.${digits.slice(-2)}`;
}

/** 1234567.5 as "Rs 12,34,567.50", the way amounts are written in Nepal. */
export function rupees(value: string | number): string {
  const [whole, fraction = ""] = String(value).replace("-", "").split(".");
  const head = whole.slice(0, -3).replace(/\B(?=(\d{2})+$)/g, ",");
  return `${String(value).startsWith("-") ? "-" : ""}Rs ${head ? `${head},` : ""}${whole.slice(-3)}.${fraction.padEnd(2, "0").slice(0, 2)}`;
}

export const isZero = (value: string) => Number(value) === 0;
export const above = (value: string) => Number(value) > 0;

/** The sum of the typed tenders in paisa, or null while a line is unfinished. */
export function tenderTotal(rows: Tender[]): number | null {
  let total = 0;
  for (const row of rows) {
    const value = paisa(row.amount);
    if (value === null || value <= 0) return null;
    total += value;
  }
  return total;
}

/** Why this payment cannot be sent yet, or an empty string. The server checks again. */
export function tenderProblem(rows: Tender[], due: string | null, keepExcess: boolean): string {
  const total = tenderTotal(rows);
  if (total === null) return "Enter an amount above zero on every line.";
  if (rows.some((row) => row.method !== "cash" && !row.reference.trim())) return "Give the reference number for each payment that is not cash.";
  const limit = due === null ? null : paisa(due);
  if (limit !== null && total > limit && !keepExcess) return `Only ${rupees(due!)} is due.`;
  return "";
}

export function invoiceState(row: Pick<InvoiceRow, "status" | "total" | "credited" | "balance" | "credit_approved">): { label: string; tone: "neutral" | "success" | "warning" | "info" } {
  if (row.status === "draft") return { label: "Draft", tone: "info" };
  const balance = paisa(row.balance) ?? 0;
  if (balance < 0) return { label: "To give back", tone: "warning" };
  if (balance === 0) return (paisa(row.credited) ?? 0) > 0 && row.credited === row.total ? { label: "Cancelled by credit note", tone: "neutral" } : { label: "Paid", tone: "success" };
  return (paisa(row.credit_approved) ?? 0) >= balance ? { label: "On approved credit", tone: "info" } : { label: "Unpaid", tone: "warning" };
}

/** What stops this draft from becoming an invoice. The server checks the same things again. */
export function draftProblems(invoice: Pick<Invoice, "lines" | "discount_needs_approval">): string[] {
  return [...invoice.lines.filter((line) => line.problem).map((line) => `${line.description}: ${line.problem}`),
    ...(invoice.discount_needs_approval ? ["The discount is above the limit and waits for another person's approval."] : [])];
}

export function taxText(tax: { name: string; rate: string; is_inclusive: boolean }): string {
  return `${tax.name} ${Number(tax.rate)}%, ${tax.is_inclusive ? "already inside the price" : "added to the price"}`;
}
