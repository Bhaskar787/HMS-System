import { api } from "../../shared/api/client";

/* Billing, cashier and deposits API (backend: apps/billing). Amounts are decimal strings. */

export function send<T>(path: string, method = "GET", body?: unknown, key?: string): Promise<T> {
  return api<T>(`/api/v1/${path}`, {
    method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}), ...(key ? { headers: { "Idempotency-Key": key } } : {}),
  });
}

type Recorded = { created_at: string; recorded_by_name: string };
export type Method = "cash" | "card" | "qr" | "bank" | "cheque";
export type Head = "registration" | "consultation" | "laboratory" | "imaging" | "bed" | "emergency" | "procedure" | "nursing" | "medicine" | "package" | "other";
export type PayerKind = "insurance" | "government" | "corporate" | "other";

export type Tax = { id: string; name: string; rate: string; is_inclusive: boolean; is_active: boolean };
export type Payer = { id: string; code: string; name: string; kind: PayerKind; tax_number: string; is_active: boolean };
export type SettingsFields = {
  legal_name: string; address: string; tax_number: string; medicine_tax_id: string | null; discount_limit_percent: string; refund_limit: string;
  low_deposit_level: string | null;
};
export type Setup = { settings: (SettingsFields & Recorded) | null; taxes: Tax[]; payers: Payer[] };
export type PackageItem = { service_id: string; name: string; quantity: string };
export type Service = {
  id: string; code: string; name: string; head: Head; tax_id: string | null; tax_name: string; is_active: boolean; price: string | null;
  package_items: PackageItem[];
};
export type Price = Recorded & { id: string; amount: string | null; payer_id: string | null; payer_name: string; effective_from: string };
export type Unpriced = { code: string; description: string; source_module: string; waiting: number; has_price: boolean; problem: string };

export type AccountPatient = { id: string; uhid: string; name: string; sex: string; dob: string | null; status: string };
export type AccountRow = { patient: AccountPatient; waiting: number; drafts: number; due: string; deposit: string };
export type Charge = {
  id: string; service_code: string; description: string; quantity: string; price: string | null; problem: string; occurred_at: string;
  source_module: string; draft_id: string | null;
};
export type Stay = { id: string; number: string; status: "admitted" | "discharged" | "cancelled"; admitted_at: string; closed_at: string | null };
export type ChargeGroup = { admission: Stay | null; charges: Charge[]; total: string; unpriced: number };
export type InvoiceRow = {
  id: string; number: string; kind: "op" | "ip_interim" | "ip_final"; status: "draft" | "finalised"; patient_id: string; patient_name: string;
  patient_uhid: string; payer_name: string; admission_id: string | null; admission_number: string; gross: string; discount: string; tax: string;
  total: string; credited: string; paid: string; balance: string; credit_approved: string; created_at: string; finalised_at: string | null;
};
export type Refund = Recorded & {
  id: string; patient_id: string; patient_name: string; patient_uhid: string; invoice_id: string | null; invoice_number: string; amount: string;
  reason: string; status: "requested" | "approved" | "rejected" | "withdrawn" | "paid"; needs_approval: boolean; requested_by_me: boolean;
  decided_by_name: string; decision_note: string; receipt_id: string | null;
};
export type LateCancel = {
  id: string; description: string; quantity: string; source_cancel_reason: string; source_cancelled_at: string; invoice_id: string; invoice_number: string;
};
export type Account = {
  patient: AccountPatient; is_set_up: boolean; deposits_on: boolean; deposit: string; deposit_available: string; groups: ChargeGroup[];
  cancelled_after_billing: LateCancel[]; invoices: InvoiceRow[]; refunds: Refund[];
};

export type InvoiceLine = {
  id: string; charge_id: string; code: string; description: string; head: Head; quantity: string; covered: string; unit_price: string | null;
  problem: string; gross: string; discount: string; tax_name: string; tax_rate: string; tax_inclusive: boolean; net: string; tax: string;
  total: string; creditable: string;
};
export type CreditNote = Recorded & {
  id: string; number: string; reason: string; bill_again: boolean; net: string; tax: string; total: string;
  lines: { id: string; description: string; quantity: string; net: string; tax: string; total: string }[];
};
export type Tender = { method: Method; amount: string; reference: string };
export type Receipt = Recorded & {
  id: string; number: string; kind: "payment" | "deposit" | "refund" | "deposit_refund"; patient_id: string; patient_name: string; patient_uhid: string;
  invoice_id: string | null; invoice_number: string; payer_name: string; amount: string; to_invoice: string; to_deposit: string; cash: string;
  note: string; tenders: Tender[];
};
export type DepositEntry = Recorded & {
  id: string; kind: "received" | "advance" | "applied" | "from_bill" | "refunded"; amount: string; receipt_id: string | null; receipt_number: string; invoice_id: string | null; invoice_number: string;
};
export type Invoice = InvoiceRow & {
  version: number; payer_id: string | null; taxable: string; fiscal_year: string; buyer_name: string; buyer_tax_number: string; lines: InvoiceLine[];
  seller: { legal_name: string; address: string; tax_number: string } | null; issued_name: string; issued_date_bs: string; issued_by_name: string;
  discount_kind: "" | "percent" | "amount"; discount_value: string; discount_reason: string; discount_by_name: string; discount_by_me: boolean;
  discount_approved_by_name: string; discount_needs_approval: boolean; refundable: string; deposit_available: string; credit_notes: CreditNote[];
  receipts: Receipt[]; deposit_entries: DepositEntry[]; refunds: Refund[];
  credit_approvals: (Recorded & { id: string; amount: string; payer_name: string; due_date: string | null; reason: string })[];
};
export type Folio = {
  admission: Stay; patient: AccountPatient; billed: string; unbilled: string; unpriced: number; due: string; deposit: string; left: string; is_low: boolean;
};

const billing = <T>(path: string, method?: string, body?: unknown, key?: string) => send<T>(`billing/${path}`, method, body, key);
const find = (query: Record<string, string>) => {
  const text = new URLSearchParams(Object.entries(query).filter(([, value]) => value)).toString();
  return text && `?${text}`;
};

export const fetchSetup = () => billing<Setup>("setup/");
export const saveSettings = (body: SettingsFields) => billing<Setup>("setup/", "PUT", body);
export const addTax = (body: { name: string; rate: string; is_inclusive: boolean }) => billing<Tax>("taxes/", "POST", body);
export const retireTax = (id: string) => billing<Tax>(`taxes/${id}/retire/`, "POST");
export const addPayer = (body: Partial<Payer>) => billing<Payer>("payers/", "POST", body);
export const changePayer = (id: string, body: Partial<Payer>) => billing<Payer>(`payers/${id}/`, "PATCH", body);
export const fetchServices = (q: string) => billing<Service[]>(`services/${find({ q })}`);
export const addService = (body: Record<string, unknown>) => billing<Service>("services/", "POST", body);
export const changeService = (id: string, body: Record<string, unknown>) => billing<Service>(`services/${id}/`, "PATCH", body);
export const fetchPrices = (id: string) => billing<Price[]>(`services/${id}/prices/`);
export const addPrice = (id: string, body: { amount: string | null; payer_id: string | null; effective_from?: string }) =>
  billing<Price[]>(`services/${id}/prices/`, "POST", body);
export const savePackage = (id: string, items: { service_id: string; quantity: string }[]) => billing<Service>(`services/${id}/package/`, "PUT", { items });
export const fetchUnpriced = () => billing<Unpriced[]>("unpriced/");

export const fetchAccounts = (q: string) => billing<AccountRow[]>(`accounts/${find({ q })}`);
export const fetchAccount = (id: string) => billing<Account>(`accounts/${id}/`);
export const addDeskCharge = (id: string, body: { service_id: string; quantity: string }, key: string) =>
  billing<void>(`accounts/${id}/charges/`, "POST", body, key);
export const waiveCharge = (id: string, reason: string) => billing<void>(`charges/${id}/waive/`, "POST", { reason });
export const createDraft = (id: string, body: { admission_id: string | null; charge_ids?: string[]; payer_id: string | null }) =>
  billing<Invoice>(`accounts/${id}/drafts/`, "POST", body);
export const fetchFolios = () => billing<Folio[]>("folios/");
export const fetchInvoices = (query: Record<string, string>) => billing<InvoiceRow[]>(`invoices/${find(query)}`);
export const fetchApprovals = () => billing<{ discounts: InvoiceRow[]; refunds: Refund[] }>("approvals/");
export const decideRefund = (id: string, approve: boolean, note: string) => billing<unknown>(`refunds/${id}/decision/`, "POST", { approve, note });

const one = (id: string, path = "") => `invoices/${id}/${path}`;
export const fetchInvoice = (id: string) => billing<Invoice>(one(id));
export const changeDraft = (id: string, body: Record<string, unknown> & { version: number }) => billing<Invoice>(one(id), "PATCH", body);
export const discardDraft = (id: string) => billing<void>(one(id), "DELETE");
export const setDiscount = (id: string, body: { version: number; kind: string; value: string; reason: string }) =>
  billing<Invoice>(one(id, "discount/"), "POST", body);
export const decideDiscount = (id: string, version: number, approve: boolean) =>
  billing<Invoice>(one(id, "discount/decision/"), "POST", { version, approve });
export const finaliseInvoice = (id: string, version: number) => billing<Invoice>(one(id, "finalise/"), "POST", { version });
export const addCreditNote = (id: string, body: { reason: string; credited: string; bill_again: boolean; lines?: { line_id: string; quantity: string }[] }) =>
  billing<Invoice>(one(id, "credit-notes/"), "POST", body);
export const approveCredit = (id: string, body: { amount: string; reason: string; payer_id: string | null; due_date: string | null }) =>
  billing<Invoice>(one(id, "credit/"), "POST", body);
