import { useCallback, useEffect, useState, type FormEvent } from "react";
import { hasPermission } from "../auth/access";
import { useAuth } from "../auth/AuthProvider";
import { rupees } from "../billing/presentation";
import { triggerDownload } from "../reports/presentation";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, BikramSambatDatePicker, Button, Card, DataTable, EmptyState, LoadingState, PageHeader, SelectInput, TextInput } from "../../shared/components/ui";
import {
  approveDoctorPayout, closePeriod, createAccount, createBankStatement, createJournal, createPeriod,
  createShareRule, fetchAccounts, fetchBalanceSheet, fetchBankStatements, fetchDoctorPayouts,
  fetchFinanceOptions, fetchGlExport, fetchJournals, fetchPeriods, fetchPostingRules,
  fetchProfitAndLoss, fetchShareRules, fetchTrialBalance, generateDoctorPayout, matchBankStatement,
  postJournal, reverseJournal, savePostingRule, syncLedger,
  type BalanceSheet, type BankStatementLine, type DoctorPayoutStatement, type DoctorShareRule,
  type FinanceOptions, type FiscalPeriod, type JournalEntry, type LedgerAccount, type PostingRule,
  type ProfitAndLoss, type TrialBalance,
} from "./api";
import { glRowsToCsv, journalBalanced } from "./presentation";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import "../billing/billing.css";

type Tab = "journals" | "statements" | "bank" | "doctors" | "setup";

function todayIso() {
  return new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kathmandu" });
}

export default function FinancePage() {
  const { user, facility } = useAuth();
  const canWrite = hasPermission(user, "finance.write");
  const canConfigure = hasPermission(user, "finance.configure") || canWrite;
  const canClosePeriod = hasPermission(user, "finance.close_period") || canWrite;
  const canApprovePayout = hasPermission(user, "finance.approve_payout") || hasPermission(user, "finance.approve");

  const [tab, setTab] = useState<Tab>("journals");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [options, setOptions] = useState<FinanceOptions>({ practitioners: [], departments: [], receipts: [], remittances: [] });
  const [accounts, setAccounts] = useState<LedgerAccount[]>([]);
  const [periods, setPeriods] = useState<FiscalPeriod[]>([]);
  const [rules, setRules] = useState<PostingRule[]>([]);
  const [journals, setJournals] = useState<JournalEntry[]>([]);
  const [bankLines, setBankLines] = useState<BankStatementLine[]>([]);
  const [trialBalance, setTrialBalance] = useState<TrialBalance | null>(null);
  const [pnl, setPnl] = useState<ProfitAndLoss | null>(null);
  const [balanceSheet, setBalanceSheet] = useState<BalanceSheet | null>(null);
  const [shareRules, setShareRules] = useState<DoctorShareRule[]>([]);
  const [payouts, setPayouts] = useState<DoctorPayoutStatement[]>([]);

  const today = todayIso();
  const [syncRange, setSyncRange] = useState({ date_from: today, date_to: today });
  const [jeForm, setJeForm] = useState({ entry_date: today, description: "", debit_account_id: "", credit_account_id: "", amount: "" });
  const [accForm, setAccForm] = useState({ code: "", name: "", account_type: "asset" });
  const [periodForm, setPeriodForm] = useState({ name: "", fiscal_year: "2083-84", start_date: today, end_date: today });
  const [ruleForm, setRuleForm] = useState({ source_type: "billing_invoice", match_key: "*", debit_account_id: "", credit_account_id: "" });
  const [bankForm, setBankForm] = useState({ account_id: "", statement_date: today, reference: "", description: "", amount: "" });
  const [shareForm, setShareForm] = useState({ practitioner_id: "", service_head: "", share_type: "percent", share_value: "30", tds_percent: "15", effective_from: today });
  const [payoutForm, setPayoutForm] = useState({ practitioner_id: "", period_start: today, period_end: today });

  const applyLoaded = useCallback(([opt, acc, per, pr, je, bl, tb, pl, bs, sr, pay]: [
    FinanceOptions, LedgerAccount[], FiscalPeriod[], PostingRule[], JournalEntry[],
    BankStatementLine[], TrialBalance, ProfitAndLoss, BalanceSheet, DoctorShareRule[], DoctorPayoutStatement[],
  ]) => {
    setError(null);
    setOptions(opt);
    setAccounts(acc);
    setPeriods(per);
    setRules(pr);
    setJournals(je);
    setBankLines(bl);
    setTrialBalance(tb);
    setPnl(pl);
    setBalanceSheet(bs);
    setShareRules(sr);
    setPayouts(pay);
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      applyLoaded(await Promise.all([
        fetchFinanceOptions(), fetchAccounts(), fetchPeriods(), fetchPostingRules(),
        fetchJournals(), fetchBankStatements(), fetchTrialBalance(),
        fetchProfitAndLoss(syncRange.date_from, syncRange.date_to),
        fetchBalanceSheet(syncRange.date_to), fetchShareRules(), fetchDoctorPayouts(),
      ]));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load finance workspace.");
    } finally {
      setLoading(false);
    }
  }, [applyLoaded, syncRange.date_from, syncRange.date_to]);

  useEffect(() => {
    let active = true;
    void Promise.all([
      fetchFinanceOptions(), fetchAccounts(), fetchPeriods(), fetchPostingRules(),
      fetchJournals(), fetchBankStatements(), fetchTrialBalance(),
      fetchProfitAndLoss(syncRange.date_from, syncRange.date_to),
      fetchBalanceSheet(syncRange.date_to), fetchShareRules(), fetchDoctorPayouts(),
    ])
      .then((res) => { if (active) applyLoaded(res); })
      .catch((err) => { if (active) setError(err instanceof Error ? err.message : "Could not load finance workspace."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [applyLoaded, facility, syncRange.date_from, syncRange.date_to]);

  async function runAction(fn: () => Promise<void>, ok: string) {
    setError(null);
    setNotice(null);
    try {
      await fn();
      setNotice(ok);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Operation failed.");
    }
  }

  function handlePostJournal(e: FormEvent) {
    e.preventDefault();
    const lines = [
      { account_id: jeForm.debit_account_id, debit: jeForm.amount, credit: "0.00" },
      { account_id: jeForm.credit_account_id, debit: "0.00", credit: jeForm.amount },
    ];
    const check = journalBalanced(lines);
    if (!check.ok) {
      setError(check.reason);
      return;
    }
    void runAction(async () => {
      await createJournal({ entry_date: jeForm.entry_date, description: jeForm.description, post_now: true, lines });
      setJeForm((prev) => ({ ...prev, description: "", amount: "" }));
    }, "Balanced journal entry posted.");
  }

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="FINANCE & GENERAL LEDGER"
        title="Accounts & General Ledger"
        description="Double-entry GL, fiscal period locks, billing/claims/stores sync, bank reconciliation, financial statements and doctor payouts."
      />

      <div className="tabs er-tabs" role="tablist" aria-label="Finance sections">
        {([
          ["journals", "Journals & sync"],
          ["statements", "Trial balance & statements"],
          ["bank", "Bank reconciliation"],
          ["doctors", "Doctor share & TDS"],
          ["setup", "Chart of accounts & periods"],
        ] as [Tab, string][]).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>

      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
      {loading && <Card><LoadingState label="Loading finance workspace…" /></Card>}

      {!loading && tab === "journals" && (
        <div className="page-stack">
          {canWrite && (
            <div className="portal-form-grid">
              <Card>
                <h2>Auto-post sync (billing · claims · stores)</h2>
                <div className="bill-form">
                  <label>From<TextInput type="date" value={syncRange.date_from} onChange={(e) => setSyncRange({ ...syncRange, date_from: e.target.value })} /></label>
                  <label>To<TextInput type="date" value={syncRange.date_to} onChange={(e) => setSyncRange({ ...syncRange, date_to: e.target.value })} /></label>
                  <Button type="button" onClick={() => void runAction(async () => {
                    const res = await syncLedger(syncRange.date_from, syncRange.date_to);
                    setNotice(`Posted ${res.posted_count} journal(s); skipped ${res.skipped_existing} existing; ${res.unmapped.length} unmapped.`);
                  }, "Ledger sync completed.")}>Run idempotent sync</Button>
                </div>
              </Card>
              <Card>
                <h2>Post balanced journal entry</h2>
                <form className="bill-form" onSubmit={handlePostJournal}>
                  <label>Date<TextInput type="date" required value={jeForm.entry_date} onChange={(e) => setJeForm({ ...jeForm, entry_date: e.target.value })} /></label>
                  <label>Description<TextInput required value={jeForm.description} onChange={(e) => setJeForm({ ...jeForm, description: e.target.value })} /></label>
                  <label>
                    Debit account
                    <SelectInput required value={jeForm.debit_account_id} onChange={(e) => setJeForm({ ...jeForm, debit_account_id: e.target.value })}>
                      <option value="">Select…</option>
                      {accounts.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                    </SelectInput>
                  </label>
                  <label>
                    Credit account
                    <SelectInput required value={jeForm.credit_account_id} onChange={(e) => setJeForm({ ...jeForm, credit_account_id: e.target.value })}>
                      <option value="">Select…</option>
                      {accounts.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                    </SelectInput>
                  </label>
                  <label>Amount<TextInput required value={jeForm.amount} onChange={(e) => setJeForm({ ...jeForm, amount: e.target.value })} /></label>
                  <Button type="submit">Post journal</Button>
                </form>
              </Card>
            </div>
          )}

          <Card>
            <h3>General Ledger journals</h3>
            {journals.length ? (
              <DataTable>
                <thead><tr><th>Number</th><th>Date</th><th>Period</th><th>Description</th><th>Source</th><th className="bill-num">Debit</th><th className="bill-num">Credit</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {journals.map((j) => (
                    <tr key={j.id}>
                      <td><strong>{j.number || "Draft"}</strong></td>
                      <td>{j.entry_date}</td>
                      <td>{j.period_name}</td>
                      <td>{j.description}</td>
                      <td>{j.source_module ? `${j.source_module}:${j.source_type}` : "Manual"}</td>
                      <td className="bill-num">{rupees(j.total_debit)}</td>
                      <td className="bill-num">{rupees(j.total_credit)}</td>
                      <td><Badge tone={j.status === "posted" ? "success" : j.status === "reversed" ? "warning" : "neutral"}>{j.status}</Badge></td>
                      <td>
                        {canWrite && j.status === "draft" && (
                          <Button type="button" variant="secondary" onClick={() => void runAction(() => postJournal(j.id).then(() => undefined), "Journal posted.")}>Post</Button>
                        )}
                        {canWrite && j.status === "posted" && (
                          <Button type="button" variant="danger" onClick={() => void runAction(() => reverseJournal(j.id, "Reversing entry").then(() => undefined), "Journal reversed.")}>Reverse</Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No journal entries" description="Post a manual journal or run auto-sync." />}
          </Card>
        </div>
      )}

      {!loading && tab === "statements" && (
        <div className="page-stack">
          <Card>
            <div className="page-heading">
              <div>
                <h2>Trial balance</h2>
                <p>Balanced: {trialBalance?.is_balanced ? "Yes" : "No"} · Total Debit {rupees(trialBalance?.total_debit ?? "0")} · Total Credit {rupees(trialBalance?.total_credit ?? "0")}</p>
              </div>
              <div className="page-actions">
                <Button type="button" variant="secondary" onClick={() => void fetchGlExport().then((rows) => triggerDownload("general-ledger.csv", glRowsToCsv(rows), "text/csv"))}>Export GL CSV</Button>
                <Button type="button" variant="secondary" onClick={() => void fetchGlExport().then((rows) => triggerDownload("general-ledger.json", JSON.stringify(rows, null, 2), "application/json"))}>Export GL JSON</Button>
              </div>
            </div>
            {trialBalance?.accounts.length ? (
              <DataTable>
                <thead><tr><th>Code</th><th>Account</th><th>Type</th><th className="bill-num">Debit</th><th className="bill-num">Credit</th><th className="bill-num">Net balance</th></tr></thead>
                <tbody>
                  {trialBalance.accounts.map((a) => (
                    <tr key={a.account_id}>
                      <td>{a.code}</td><td>{a.name}</td><td>{a.account_type}</td>
                      <td className="bill-num">{rupees(a.debit)}</td><td className="bill-num">{rupees(a.credit)}</td><td className="bill-num"><strong>{rupees(a.net_balance)}</strong></td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="Empty trial balance" description="No posted journal lines exist yet." />}
          </Card>

          <div className="portal-form-grid">
            <Card>
              <h3>Profit & Loss ({pnl?.date_from} → {pnl?.date_to})</h3>
              <dl className="er-facts bill-figures">
                <div><dt>Total revenue</dt><dd>{rupees(pnl?.total_revenue ?? "0")}</dd></div>
                <div><dt>Total expense</dt><dd>{rupees(pnl?.total_expense ?? "0")}</dd></div>
                <div><dt>Net surplus</dt><dd>{rupees(pnl?.net_surplus ?? "0")}</dd></div>
              </dl>
            </Card>
            <Card>
              <h3>Balance Sheet (as of {balanceSheet?.as_of_date})</h3>
              <dl className="er-facts bill-figures">
                <div><dt>Total assets</dt><dd>{rupees(balanceSheet?.total_assets ?? "0")}</dd></div>
                <div><dt>Total liabilities</dt><dd>{rupees(balanceSheet?.total_liabilities ?? "0")}</dd></div>
                <div><dt>Total equity + RE</dt><dd>{rupees(balanceSheet?.total_equity ?? "0")}</dd></div>
                <div><dt>Balanced</dt><dd>{balanceSheet?.is_balanced ? "Yes" : "No"}</dd></div>
              </dl>
            </Card>
          </div>
        </div>
      )}

      {!loading && tab === "bank" && (
        <div className="page-stack">
          {canWrite && (
            <Card>
              <h2>Add bank statement line</h2>
              <form className="bill-form" onSubmit={(e) => {
                e.preventDefault();
                void runAction(async () => {
                  await createBankStatement(bankForm);
                  setBankForm((prev) => ({ ...prev, reference: "", description: "", amount: "" }));
                }, "Bank statement line added.");
              }}>
                <label>
                  Bank GL account
                  <SelectInput required value={bankForm.account_id} onChange={(e) => setBankForm({ ...bankForm, account_id: e.target.value })}>
                    <option value="">Select asset account…</option>
                    {accounts.filter((a) => a.account_type === "asset" && a.is_active).map((a) => (
                      <option key={a.id} value={a.id}>{a.code} — {a.name}</option>
                    ))}
                  </SelectInput>
                </label>
                <label>Date<TextInput type="date" required value={bankForm.statement_date} onChange={(e) => setBankForm({ ...bankForm, statement_date: e.target.value })} /></label>
                <label>Reference<TextInput required value={bankForm.reference} onChange={(e) => setBankForm({ ...bankForm, reference: e.target.value })} /></label>
                <label>Description<TextInput value={bankForm.description} onChange={(e) => setBankForm({ ...bankForm, description: e.target.value })} /></label>
                <label>Amount<TextInput required value={bankForm.amount} onChange={(e) => setBankForm({ ...bankForm, amount: e.target.value })} /></label>
                <Button type="submit">Add line</Button>
              </form>
            </Card>
          )}
          <Card>
            <h3>Bank statement reconciliation</h3>
            {bankLines.length ? (
              <DataTable>
                <thead><tr><th>Date</th><th>Account</th><th>Reference</th><th className="bill-num">Amount</th><th>Status</th><th>Matched to</th><th>Action</th></tr></thead>
                <tbody>
                  {bankLines.map((line) => (
                    <tr key={line.id}>
                      <td>{line.statement_date}</td><td>{line.account_code}</td><td>{line.reference}</td>
                      <td className="bill-num">{rupees(line.amount)}</td>
                      <td><Badge tone={line.status === "matched" ? "success" : "warning"}>{line.status}</Badge></td>
                      <td>{line.matched_receipt_number || line.matched_remittance_number || line.matched_journal_number || "—"}</td>
                      <td>
                        {canWrite && line.status === "unmatched" && (
                          <div className="page-actions">
                            {options.receipts[0] && (
                              <Button type="button" variant="secondary" onClick={() => void runAction(() => matchBankStatement(line.id, { receipt_id: options.receipts[0].id }).then(() => undefined), "Matched to latest receipt.")}>Match latest receipt</Button>
                            )}
                            <Button type="button" variant="quiet" onClick={() => void runAction(() => matchBankStatement(line.id, { ignore: true }).then(() => undefined), "Line marked ignored.")}>Ignore</Button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No bank statement lines" description="Enter bank statement lines to reconcile against receipts and remittances." />}
          </Card>
        </div>
      )}

      {!loading && tab === "doctors" && (
        <div className="page-stack">
          <div className="portal-form-grid">
            {canConfigure && (
              <Card>
                <h2>Configure doctor share & TDS rule</h2>
                <form className="bill-form" onSubmit={(e) => {
                  e.preventDefault();
                  void runAction(async () => {
                    await createShareRule({ ...shareForm, practitioner_id: shareForm.practitioner_id ? Number(shareForm.practitioner_id) : null });
                  }, "Doctor share rule saved.");
                }}>
                  <label>
                    Practitioner (optional = all)
                    <SelectInput value={shareForm.practitioner_id} onChange={(e) => setShareForm({ ...shareForm, practitioner_id: e.target.value })}>
                      <option value="">All practitioners</option>
                      {options.practitioners.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                    </SelectInput>
                  </label>
                  <label>Service head (blank = all)<TextInput value={shareForm.service_head} onChange={(e) => setShareForm({ ...shareForm, service_head: e.target.value })} placeholder="e.g. consultation" /></label>
                  <label>
                    Share type
                    <SelectInput value={shareForm.share_type} onChange={(e) => setShareForm({ ...shareForm, share_type: e.target.value })}>
                      <option value="percent">Percent</option><option value="flat">Flat</option>
                    </SelectInput>
                  </label>
                  <label>Share value<TextInput required value={shareForm.share_value} onChange={(e) => setShareForm({ ...shareForm, share_value: e.target.value })} /></label>
                  <label>TDS %<TextInput required value={shareForm.tds_percent} onChange={(e) => setShareForm({ ...shareForm, tds_percent: e.target.value })} /></label>
                  <label>Effective from<TextInput type="date" required value={shareForm.effective_from} onChange={(e) => setShareForm({ ...shareForm, effective_from: e.target.value })} /></label>
                  <Button type="submit">Save share rule</Button>
                </form>
              </Card>
            )}
            {canWrite && (
              <Card>
                <h2>Generate doctor payout statement</h2>
                <form className="bill-form" onSubmit={(e) => {
                  e.preventDefault();
                  void runAction(async () => {
                    await generateDoctorPayout({ ...payoutForm, practitioner_id: Number(payoutForm.practitioner_id) });
                  }, "Doctor payout statement generated.");
                }}>
                  <label>
                    Practitioner
                    <SelectInput required value={payoutForm.practitioner_id} onChange={(e) => setPayoutForm({ ...payoutForm, practitioner_id: e.target.value })}>
                      <option value="">Select practitioner…</option>
                      {options.practitioners.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                    </SelectInput>
                  </label>
                  <label>Period start<TextInput type="date" required value={payoutForm.period_start} onChange={(e) => setPayoutForm({ ...payoutForm, period_start: e.target.value })} /></label>
                  <label>Period end<TextInput type="date" required value={payoutForm.period_end} onChange={(e) => setPayoutForm({ ...payoutForm, period_end: e.target.value })} /></label>
                  <Button type="submit">Generate payout</Button>
                </form>
              </Card>
            )}
          </div>

          <Card>
            <h3>Doctor share rules</h3>
            {shareRules.length ? (
              <DataTable>
                <thead><tr><th>Practitioner</th><th>Head</th><th>Share</th><th className="bill-num">TDS %</th><th>Effective from</th></tr></thead>
                <tbody>
                  {shareRules.map((r) => (
                    <tr key={r.id}>
                      <td>{r.practitioner_name || "Default"}</td><td>{r.service_head || "All"}</td>
                      <td>{r.share_type === "percent" ? `${r.share_value}%` : rupees(r.share_value)}</td>
                      <td className="bill-num">{r.tds_percent}%</td><td>{r.effective_from}</td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No doctor share rules" description="Configure share percentages and TDS rules." />}
          </Card>

          <Card>
            <h3>Doctor payout statements</h3>
            {payouts.length ? (
              <DataTable>
                <thead><tr><th>Number</th><th>Doctor</th><th>Period</th><th className="bill-num">Gross</th><th className="bill-num">Share</th><th className="bill-num">TDS</th><th className="bill-num">Net payable</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {payouts.map((p) => (
                    <tr key={p.id}>
                      <td><strong>{p.number}</strong></td><td>{p.practitioner_name}</td><td>{p.period_start} → {p.period_end}</td>
                      <td className="bill-num">{rupees(p.gross_billed)}</td><td className="bill-num">{rupees(p.doctor_share)}</td>
                      <td className="bill-num">{rupees(p.tds_amount)}</td><td className="bill-num"><strong>{rupees(p.net_payable)}</strong></td>
                      <td><Badge tone={p.status === "draft" ? "info" : "success"}>{p.status}</Badge></td>
                      <td>
                        {canApprovePayout && p.status === "draft" && !p.created_by_me && (
                          <Button type="button" variant="secondary" onClick={() => void runAction(() => approveDoctorPayout(p.id, { post_to_gl: false }).then(() => undefined), "Payout approved.")}>Approve</Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No payout statements" description="Generated statements appear here." />}
          </Card>
        </div>
      )}

      {!loading && tab === "setup" && (
        <div className="page-stack">
          {canConfigure && (
            <div className="portal-form-grid">
              <Card>
                <h2>Add GL account</h2>
                <form className="bill-form" onSubmit={(e) => {
                  e.preventDefault();
                  void runAction(async () => {
                    await createAccount(accForm);
                    setAccForm({ code: "", name: "", account_type: "asset" });
                  }, "Account saved.");
                }}>
                  <label>Code<TextInput required value={accForm.code} onChange={(e) => setAccForm({ ...accForm, code: e.target.value })} /></label>
                  <label>Name<TextInput required value={accForm.name} onChange={(e) => setAccForm({ ...accForm, name: e.target.value })} /></label>
                  <label>
                    Type
                    <SelectInput value={accForm.account_type} onChange={(e) => setAccForm({ ...accForm, account_type: e.target.value })}>
                      <option value="asset">Asset</option><option value="liability">Liability</option><option value="equity">Equity</option><option value="revenue">Revenue</option><option value="expense">Expense</option>
                    </SelectInput>
                  </label>
                  <Button type="submit">Save account</Button>
                </form>
              </Card>
              <Card>
                <h2>Open fiscal period</h2>
                <form className="bill-form" onSubmit={(e) => {
                  e.preventDefault();
                  void runAction(async () => {
                    await createPeriod(periodForm);
                    setPeriodForm((prev) => ({ ...prev, name: "" }));
                  }, "Fiscal period created.");
                }}>
                  <label>Name<TextInput required value={periodForm.name} onChange={(e) => setPeriodForm({ ...periodForm, name: e.target.value })} placeholder="e.g. Shrawan 2083" /></label>
                  <label>Fiscal year<TextInput required value={periodForm.fiscal_year} onChange={(e) => setPeriodForm({ ...periodForm, fiscal_year: e.target.value })} /></label>
                  <label>Start date<BikramSambatDatePicker required allowClear={false} value={periodForm.start_date} onChange={(v) => setPeriodForm({ ...periodForm, start_date: v })} /></label>
                  <label>End date<BikramSambatDatePicker required allowClear={false} value={periodForm.end_date} onChange={(v) => setPeriodForm({ ...periodForm, end_date: v })} /></label>
                  <Button type="submit">Create period</Button>
                </form>
              </Card>
            </div>
          )}

          {canConfigure && (
            <Card>
              <h2>Configure auto-posting rule</h2>
              <form className="bill-form" onSubmit={(e) => {
                e.preventDefault();
                void runAction(() => savePostingRule(ruleForm).then(() => undefined), "Posting rule saved.");
              }}>
                <label>
                  Source event
                  <SelectInput value={ruleForm.source_type} onChange={(e) => setRuleForm({ ...ruleForm, source_type: e.target.value })}>
                    <option value="billing_invoice">Billing invoice</option>
                    <option value="billing_credit_note">Billing credit note</option>
                    <option value="billing_receipt">Billing receipt</option>
                    <option value="billing_refund">Billing refund</option>
                    <option value="claims_remittance">Claims remittance</option>
                    <option value="stores_grn">Stores GRN</option>
                  </SelectInput>
                </label>
                <label>Match key (* = default)<TextInput required value={ruleForm.match_key} onChange={(e) => setRuleForm({ ...ruleForm, match_key: e.target.value })} /></label>
                <label>
                  Debit account
                  <SelectInput required value={ruleForm.debit_account_id} onChange={(e) => setRuleForm({ ...ruleForm, debit_account_id: e.target.value })}>
                    <option value="">Select…</option>
                    {accounts.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                  </SelectInput>
                </label>
                <label>
                  Credit account
                  <SelectInput required value={ruleForm.credit_account_id} onChange={(e) => setRuleForm({ ...ruleForm, credit_account_id: e.target.value })}>
                    <option value="">Select…</option>
                    {accounts.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                  </SelectInput>
                </label>
                <Button type="submit">Save posting rule</Button>
              </form>
            </Card>
          )}

          <div className="portal-form-grid">
            <Card>
              <h3>Chart of Accounts</h3>
              {accounts.length ? (
                <DataTable>
                  <thead><tr><th>Code</th><th>Name</th><th>Type</th></tr></thead>
                  <tbody>
                    {accounts.map((a) => <tr key={a.id}><td>{a.code}</td><td>{a.name}</td><td>{a.account_type}</td></tr>)}
                  </tbody>
                </DataTable>
              ) : <EmptyState title="No accounts" description="Create Chart of Accounts entries." />}
            </Card>
            <Card>
              <h3>Fiscal periods</h3>
              {periods.length ? (
                <DataTable>
                  <thead><tr><th>Name</th><th>Range</th><th>Status</th><th>Action</th></tr></thead>
                  <tbody>
                    {periods.map((p) => (
                      <tr key={p.id}>
                        <td>{p.name}</td><td>{p.start_date} → {p.end_date}</td>
                        <td><Badge tone={p.status === "open" ? "success" : "neutral"}>{p.status}</Badge></td>
                        <td>{canClosePeriod && p.status === "open" && <Button type="button" variant="danger" onClick={() => void runAction(() => closePeriod(p.id).then(() => undefined), "Period closed.")}>Close</Button>}</td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              ) : <EmptyState title="No fiscal periods" description="Open a fiscal period before posting journals." />}
            </Card>
          </div>

          <Card>
            <h3>Posting rules</h3>
            {rules.length ? (
              <DataTable>
                <thead><tr><th>Source type</th><th>Match key</th><th>Debit</th><th>Credit</th></tr></thead>
                <tbody>
                  {rules.map((r) => (
                    <tr key={r.id}><td>{r.source_type}</td><td>{r.match_key}</td><td>{r.debit_code} — {r.debit_name}</td><td>{r.credit_code} — {r.credit_name}</td></tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No posting rules" description="Map billing, claims, and stores events to GL accounts." />}
          </Card>
        </div>
      )}
    </div>
  );
}
