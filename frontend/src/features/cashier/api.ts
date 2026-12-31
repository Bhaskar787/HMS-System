import { send, type Invoice, type Method, type Receipt, type Refund, type Tender } from "../billing/api";

export type Person = { id: number; name: string };
export type Shift = {
  id: string; number: string; cashier_name: string; counter: string; status: "open" | "closed"; opened_at: string; opening_cash: string;
  closed_at: string | null; closed_by_name: string; expected_cash: string | null; counted_cash: string | null; variance: string | null;
  variance_reason: string; handed_to_name: string; is_mine: boolean; handed_to_me: boolean;
  acceptance: { counted_cash: string; note: string; created_at: string; recorded_by_name: string } | null;
};
export type ShiftDetail = Shift & {
  cash_in: string; cash_out: string; drawer_cash: string; methods: { method: Method; received: string; returned: string; net: string }[];
  receipts: Receipt[];
};
export type MyShift = { shift: ShiftDetail | null; people: Person[] };

const cashier = <T>(path: string, method?: string, body?: unknown, key?: string) => send<T>(`cashier/${path}`, method, body, key);

export const fetchMyShift = () => cashier<MyShift>("my-shift/");
export const openShift = (counter: string, opening_cash: string) => cashier<MyShift>("my-shift/", "POST", { counter, opening_cash });
export const fetchShifts = () => cashier<Shift[]>("shifts/");
export const fetchShift = (id: string) => cashier<ShiftDetail>(`shifts/${id}/`);
export const closeShift = (id: string, body: { counted_cash: string; variance_reason: string; handed_to_id: number | null }) =>
  cashier<ShiftDetail>(`shifts/${id}/close/`, "POST", body);
export const acceptHandover = (id: string, body: { counted_cash: string; note: string }) => cashier<ShiftDetail>(`shifts/${id}/accept/`, "POST", body);

export type PaymentBody = { tenders: Tender[]; keep_excess: boolean; payer_id: string | null; note: string };
export const takePayment = (invoice: string, body: PaymentBody, key: string) => cashier<Receipt>(`invoices/${invoice}/payments/`, "POST", body, key);
export const requestRefund = (invoice: string, amount: string, reason: string) =>
  cashier<Invoice>(`invoices/${invoice}/refunds/`, "POST", { amount, reason });
export const fetchRefunds = () => cashier<Refund[]>("refunds/");
export const payRefund = (id: string, tenders: Tender[], key: string) => cashier<Receipt>(`refunds/${id}/pay/`, "POST", { tenders }, key);
export const withdrawRefund = (id: string) => cashier<Refund>(`refunds/${id}/withdraw/`, "POST");
export const fetchReceipt = (id: string) => cashier<Receipt>(`receipts/${id}/`);
