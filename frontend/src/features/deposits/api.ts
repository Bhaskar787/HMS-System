import { send, type AccountPatient, type DepositEntry, type Invoice, type Receipt, type Refund, type Tender } from "../billing/api";

export type DepositAccount = { patient: AccountPatient; balance: string; available: string; entries: DepositEntry[]; refunds: Refund[] };
const deposits = <T>(path: string, method?: string, body?: unknown, key?: string) => send<T>(`deposits/${path}`, method, body, key);

export const fetchDeposits = (patient: string) => deposits<DepositAccount>(`patients/${patient}/`);
export const receiveDeposit = (patient: string, tenders: Tender[], note: string, key: string) =>
  deposits<Receipt>(`patients/${patient}/`, "POST", { tenders, note }, key);
export const requestDepositRefund = (patient: string, amount: string, reason: string) =>
  deposits<Refund>(`patients/${patient}/refunds/`, "POST", { amount, reason });
export const applyDeposit = (invoice: string, amount: string, key: string) => deposits<Invoice>(`invoices/${invoice}/apply/`, "POST", { amount }, key);
export const keepAsDeposit = (invoice: string, amount: string, key: string) => deposits<Invoice>(`invoices/${invoice}/keep/`, "POST", { amount }, key);
