import { api } from "../../shared/api/client";

const finance = <T>(path: string, method = "GET", body?: unknown) =>
  api<T>(`/api/v1/finance/${path}`, {
    method,
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });

export type LedgerAccount = {
  id: string;
  code: string;
  name: string;
  account_type: "asset" | "liability" | "equity" | "revenue" | "expense";
  parent: string | null;
  parent_code: string;
  is_active: boolean;
};

export type FiscalPeriod = {
  id: string;
  name: string;
  fiscal_year: string;
  start_date: string;
  end_date: string;
  status: "open" | "closed";
  closed_at: string | null;
};

export type PostingRule = {
  id: string;
  source_type: string;
  match_key: string;
  debit_account_id: string;
  debit_code: string;
  debit_name: string;
  credit_account_id: string;
  credit_code: string;
  credit_name: string;
  description_template: string;
  is_active: boolean;
};

export type JournalEntry = {
  id: string;
  number: string;
  fiscal_year: string;
  period_name: string;
  entry_date: string;
  description: string;
  status: "draft" | "posted" | "reversed";
  source_module: string;
  source_type: string;
  source_id: string;
  reversal_of_id: string | null;
  total_debit: string;
  total_credit: string;
  posted_at: string | null;
  lines: { id: string; position: number; account_id: string; account_code: string; account_name: string; description: string; debit: string; credit: string }[];
};

export type BankStatementLine = {
  id: string;
  account_id: string;
  account_code: string;
  account_name: string;
  statement_date: string;
  reference: string;
  description: string;
  amount: string;
  status: "unmatched" | "matched" | "ignored";
  matched_receipt_number: string;
  matched_remittance_number: string;
  matched_journal_number: string;
};

export type DoctorShareRule = {
  id: string;
  practitioner_id: number | null;
  practitioner_name: string;
  department_id: number | null;
  department_name: string;
  service_head: string;
  share_type: "percent" | "flat";
  share_value: string;
  tds_percent: string;
  effective_from: string;
  is_active: boolean;
};

export type DoctorPayoutStatement = {
  id: string;
  number: string;
  practitioner_id: number;
  practitioner_name: string;
  period_start: string;
  period_end: string;
  status: "draft" | "approved" | "posted";
  gross_billed: string;
  doctor_share: string;
  tds_amount: string;
  net_payable: string;
  journal_number: string;
  created_by_me: boolean;
  lines: { id: string; invoice_number: string; description: string; service_head: string; base_amount: string; share_amount: string; tds_amount: string; net_payable: string }[];
};

export type FinanceOptions = {
  practitioners: { id: number; name: string; department_id: number | null }[];
  departments: { id: number; code: string; name: string }[];
  receipts: { id: string; number: string; amount: string; date: string }[];
  remittances: { id: string; number: string; amount: string; date: string }[];
};

export type TrialBalance = {
  as_of_date: string | null;
  total_debit: string;
  total_credit: string;
  is_balanced: boolean;
  accounts: { account_id: string; code: string; name: string; account_type: string; debit: string; credit: string; net_balance: string }[];
};

export type ProfitAndLoss = {
  date_from: string;
  date_to: string;
  revenues: { code: string; name: string; amount: string }[];
  expenses: { code: string; name: string; amount: string }[];
  total_revenue: string;
  total_expense: string;
  net_surplus: string;
};

export type BalanceSheet = {
  as_of_date: string;
  assets: { code: string; name: string; amount: string }[];
  liabilities: { code: string; name: string; amount: string }[];
  equity: { code: string; name: string; amount: string }[];
  retained_earnings: string;
  total_assets: string;
  total_liabilities: string;
  total_equity: string;
  total_liabilities_and_equity: string;
  is_balanced: boolean;
};

export const fetchFinanceOptions = () => finance<FinanceOptions>("options/");
export const fetchAccounts = () => finance<LedgerAccount[]>("accounts/");
export const createAccount = (body: Record<string, unknown>) => finance<LedgerAccount>("accounts/", "POST", body);

export const fetchPeriods = () => finance<FiscalPeriod[]>("periods/");
export const createPeriod = (body: Record<string, unknown>) => finance<FiscalPeriod>("periods/", "POST", body);
export const closePeriod = (id: string) => finance<FiscalPeriod>(`periods/${id}/close/`, "POST");

export const fetchPostingRules = () => finance<PostingRule[]>("posting-rules/");
export const savePostingRule = (body: Record<string, unknown>) => finance<PostingRule>("posting-rules/", "POST", body);

export const fetchJournals = () => finance<JournalEntry[]>("journals/");
export const createJournal = (body: Record<string, unknown>) => finance<JournalEntry>("journals/", "POST", body);
export const postJournal = (id: string) => finance<JournalEntry>(`journals/${id}/post/`, "POST");
export const reverseJournal = (id: string, reason: string) =>
  finance<JournalEntry>(`journals/${id}/reverse/`, "POST", { reason });

export const syncLedger = (date_from: string, date_to: string) =>
  finance<{ posted_count: number; posted_numbers: string[]; skipped_existing: number; unmapped: unknown[]; skipped_periods: unknown[] }>(
    "sync/",
    "POST",
    { date_from, date_to },
  );

export const fetchBankStatements = () => finance<BankStatementLine[]>("bank-statements/");
export const createBankStatement = (body: Record<string, unknown>) =>
  finance<BankStatementLine>("bank-statements/", "POST", body);
export const matchBankStatement = (id: string, body: Record<string, unknown>) =>
  finance<BankStatementLine>(`bank-statements/${id}/match/`, "POST", body);

export const fetchTrialBalance = () => finance<TrialBalance>("statements/trial-balance/");
export const fetchProfitAndLoss = (date_from: string, date_to: string) =>
  finance<ProfitAndLoss>(`statements/pnl/?date_from=${date_from}&date_to=${date_to}`);
export const fetchBalanceSheet = (as_of_date: string) =>
  finance<BalanceSheet>(`statements/balance-sheet/?as_of_date=${as_of_date}`);
export const fetchGlExport = (date_from = "", date_to = "") => {
  const qs = new URLSearchParams({ ...(date_from ? { date_from } : {}), ...(date_to ? { date_to } : {}) }).toString();
  return finance<Record<string, string>[]>(qs ? `gl-export/?${qs}` : "gl-export/");
};

export const fetchShareRules = () => finance<DoctorShareRule[]>("doctor-share-rules/");
export const createShareRule = (body: Record<string, unknown>) => finance<DoctorShareRule>("doctor-share-rules/", "POST", body);

export const fetchDoctorPayouts = () => finance<DoctorPayoutStatement[]>("doctor-payouts/");
export const generateDoctorPayout = (body: Record<string, unknown>) =>
  finance<DoctorPayoutStatement>("doctor-payouts/", "POST", body);
export const approveDoctorPayout = (id: string, body: Record<string, unknown>) =>
  finance<DoctorPayoutStatement>(`doctor-payouts/${id}/approve/`, "POST", body);
