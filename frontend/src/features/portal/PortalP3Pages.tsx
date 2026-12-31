import LanguageSwitch from "../../shared/i18n/LanguageSwitch";
import { patientSexLabel } from "../patients/patientFormatting";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { CreditCard, Link2, RefreshCw, Share2, Ticket, Wallet } from "lucide-react";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { usePortalAuth } from "./PortalProvider";
import {
  portalBillingOverview,
  portalCreateShareLink,
  portalPayInvoice,
  portalQueueTokens,
  portalReadSharedRecord,
  portalRevokeShareLink,
  portalShareLinks,
  portalTopupDeposit,
  type PortalBillingOverview,
  type PortalQueueToken,
  type PortalShareLink,
  type PortalShareLinkCreated,
  type PortalSharedPayload,
} from "./api";
import { isInvoicePayable } from "./portalPresentation";

function newIdempotencyKey(prefix: string): string {
  const rand = typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  return `${prefix}-${rand}`.slice(0, 72);
}

export function PortalPaymentsPage() {
  const { capabilities } = usePortalAuth();
  const [data, setData] = useState<PortalBillingOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const [gateway, setGateway] = useState("esewa");
  const [depositAmount, setDepositAmount] = useState("1000.00");
  const [depositNote, setDepositNote] = useState("");
  const [payAmounts, setPayAmounts] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    setError("");
    try {
      const overview = await portalBillingOverview();
      setData(overview);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load billing details.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    portalBillingOverview()
      .then((overview) => { if (active) { setData(overview); setError(""); } })
      .catch((e) => { if (active) setError(e instanceof Error ? e.message : "Could not load billing details."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  async function handleTopup(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const receipt = await portalTopupDeposit(gateway, depositAmount, newIdempotencyKey("dep"), depositNote);
      setNotice(`Deposit receipt ${receipt.number} recorded for NPR ${receipt.amount}.`);
      setDepositNote("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not top up deposit.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePayInvoice(invoiceId: string, balance: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const amount = payAmounts[invoiceId] ?? balance;
      const receipt = await portalPayInvoice(invoiceId, gateway, amount, newIdempotencyKey("inv"));
      setNotice(`Payment receipt ${receipt.number} recorded for NPR ${receipt.amount}.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not pay invoice.");
    } finally {
      setBusy(false);
    }
  }

  if (!capabilities?.billing_available && !capabilities?.deposits_available) {
    return (
      <section className="portal-panel">
        <h1>Payments & deposits unavailable</h1>
        <p className="portal-muted">Online payments and deposit top-ups are currently disabled.</p>
      </section>
    );
  }

  return (
    <>
      <header className="portal-page-heading">
        <p className="portal-eyebrow">Billing & deposits</p>
        <h1>Payments & IP deposits</h1>
        <p>Pay outstanding hospital invoices or top up your inpatient deposit balance.</p>
      </header>

      {error && <p className="portal-error" role="alert">{error}</p>}
      {notice && <p className="portal-callout" role="status">{notice}</p>}

      {loading || !data ? (
        <section className="portal-panel"><p className="portal-muted" role="status">Loading billing overview…</p></section>
      ) : (
        <div className="portal-p3-stack">
          {!data.online_payments_enabled && (
            <p className="portal-callout" role="status">
              Online payment gateways are not connected in live mode. Pay at the hospital cashier counter.
            </p>
          )}

          <div className="portal-quick-grid">
            {data.deposits_enabled && (
              <section className="portal-panel">
                <div className="portal-panel-heading">
                  <div>
                    <h2>Inpatient deposit balance</h2>
                    <p>{data.active_admission ? `Active admission: ${data.active_admission.number}` : "Advance deposit at this facility"}</p>
                  </div>
                  <Wallet size={22} />
                </div>
                <p className="portal-fee">Available balance: <strong>NPR {data.deposit_available}</strong></p>

                <form className="portal-p3-form" onSubmit={handleTopup}>
                  <div className="portal-form-grid">
                    <label>Gateway
                      <select value={gateway} onChange={(e) => setGateway(e.target.value)} disabled={!data.online_payments_enabled}>
                        {data.gateways.map((gw) => <option key={gw.code} value={gw.code}>{gw.name}</option>)}
                      </select>
                    </label>
                    <label>Amount (NPR)
                      <input type="number" step="0.01" min="1" required value={depositAmount} onChange={(e) => setDepositAmount(e.target.value)} disabled={!data.online_payments_enabled} />
                    </label>
                  </div>
                  <label>Note
                    <input type="text" value={depositNote} onChange={(e) => setDepositNote(e.target.value)} placeholder="Optional reference note" disabled={!data.online_payments_enabled} />
                  </label>
                  <button type="submit" className="portal-primary portal-inline-button" disabled={busy || !data.online_payments_enabled}>
                    {busy ? "Processing…" : "Top up deposit"}
                  </button>
                </form>
              </section>
            )}

            {data.billing_enabled && (
              <section className="portal-panel">
                <div className="portal-panel-heading">
                  <div>
                    <h2>Finalised invoices</h2>
                    <p>{data.invoices.length} {data.invoices.length === 1 ? "invoice" : "invoices"}</p>
                  </div>
                  <CreditCard size={22} />
                </div>
                {data.invoices.length ? (
                  <div className="portal-appointment-list">
                    {data.invoices.map((inv) => (
                      <article className="portal-appointment-row" key={inv.id}>
                        <div className="portal-appointment-copy">
                          <strong>{inv.number}</strong>
                          <span>Total NPR {inv.total} · Paid NPR {inv.paid}</span>
                          <span>Balance due: <strong>NPR {inv.balance}</strong></span>
                        </div>
                        {isInvoicePayable(inv.balance, data.online_payments_enabled) ? (
                          <div className="portal-appointment-actions">
                            <input
                              type="number"
                              step="0.01"
                              min="1"
                              max={inv.balance}
                              aria-label={`Payment amount for ${inv.number}`}
                              value={payAmounts[inv.id] ?? inv.balance}
                              onChange={(e) => setPayAmounts({ ...payAmounts, [inv.id]: e.target.value })}
                              style={{ width: 110 }}
                            />
                            <button type="button" className="portal-primary" disabled={busy} onClick={() => void handlePayInvoice(inv.id, inv.balance)}>
                              Pay online
                            </button>
                          </div>
                        ) : (
                          <span className={`portal-status ${Number(inv.balance) <= 0 ? "portal-status-booked" : ""}`}>
                            {Number(inv.balance) <= 0 ? "Settled" : "Pay at counter"}
                          </span>
                        )}
                      </article>
                    ))}
                  </div>
                ) : (
                  <div className="portal-empty compact"><span>No finalised invoices found.</span></div>
                )}
              </section>
            )}
          </div>

          <section className="portal-panel">
            <div className="portal-panel-heading">
              <div><h2>Recent receipts</h2><p>Online and counter payments</p></div>
            </div>
            {data.receipts.length ? (
              <div className="portal-appointment-list">
                {data.receipts.map((r) => (
                  <article className="portal-appointment-row" key={r.id}>
                    <div className="portal-appointment-copy">
                      <strong>{r.number} · NPR {r.amount}</strong>
                      <span>{r.kind.replaceAll("_", " ")}{r.invoice_number ? ` · Invoice ${r.invoice_number}` : ""}</span>
                      <span>{formatHospitalDateTime(r.created_at)}{r.note ? ` · ${r.note}` : ""}</span>
                    </div>
                  </article>
                ))}
              </div>
            ) : (
              <div className="portal-empty compact"><span>No payment receipts recorded yet.</span></div>
            )}
          </section>
        </div>
      )}
    </>
  );
}

export function PortalQueuePage() {
  const { capabilities } = usePortalAuth();
  const [tokens, setTokens] = useState<PortalQueueToken[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setTokens(await portalQueueTokens());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load queue status.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    portalQueueTokens()
      .then((rows) => { if (active) { setTokens(rows); setError(""); } })
      .catch((e) => { if (active) setError(e instanceof Error ? e.message : "Could not load queue status."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  if (!capabilities?.queue_available) {
    return (
      <section className="portal-panel">
        <h1>Queue status unavailable</h1>
        <p className="portal-muted">Walk-in e-Token queue tracking is currently disabled.</p>
      </section>
    );
  }

  return (
    <>
      <header className="portal-page-heading">
        <p className="portal-eyebrow">Live e-token queue</p>
        <h1>My walk-in queue position</h1>
        <p>Check the token currently serving and how many patients are ahead of you.</p>
      </header>

      <section className="portal-panel">
        <div className="portal-panel-heading">
          <div><h2>Active tokens</h2><p>Updates from the OPD waiting queue</p></div>
          <button type="button" className="portal-secondary" onClick={() => void load()}>
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
        {error && <p className="portal-error" role="alert">{error}</p>}
        {loading ? (
          <p className="portal-muted" role="status">Checking queue position…</p>
        ) : tokens.length ? (
          <div className="portal-appointment-list">
            {tokens.map((t) => (
              <article className="portal-appointment-row" key={t.id}>
                <span className="portal-appointment-icon"><Ticket /></span>
                <div className="portal-appointment-copy">
                  <strong>Token {t.token} · {t.doctor}</strong>
                  <span>{t.department} · {t.room}</span>
                  <span>{t.status_text}</span>
                  <span>
                    Now serving: <strong>{t.now_serving ?? "—"}</strong>
                    {t.people_ahead !== null ? ` · People ahead: ${t.people_ahead}` : ""}
                    {t.estimated_wait_minutes !== null ? ` · Est. wait: ~${t.estimated_wait_minutes} min` : ""}
                  </span>
                </div>
                <span className={`portal-status portal-status-${t.status}`}>{t.status.replaceAll("_", " ")}</span>
              </article>
            ))}
          </div>
        ) : (
          <div className="portal-empty">
            <Ticket size={25} />
            <strong>No active walk-in tokens</strong>
            <span>When you check in for a walk-in clinic session, your live e-Token appears here.</span>
          </div>
        )}
      </section>
    </>
  );
}

export function PortalShareLinksPage() {
  const [links, setLinks] = useState<PortalShareLink[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [created, setCreated] = useState<PortalShareLinkCreated | null>(null);
  const [scope, setScope] = useState<"summary" | "reports">("summary");
  const [hours, setHours] = useState("24");
  const [recipient, setRecipient] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError("");
    try {
      setLinks(await portalShareLinks());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load share links.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    portalShareLinks()
      .then((rows) => { if (active) { setLinks(rows); setError(""); } })
      .catch((e) => { if (active) setError(e instanceof Error ? e.message : "Could not load share links."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const row = await portalCreateShareLink(scope, Number(hours), recipient);
      setCreated(row);
      setRecipient("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create share link.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRevoke(linkId: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await portalRevokeShareLink(linkId);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not revoke share link.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <header className="portal-page-heading">
        <p className="portal-eyebrow">Record sharing</p>
        <h1>Time-limited share links</h1>
        <p>Create read-only links for another clinician or caregiver, and revoke them anytime.</p>
      </header>

      {error && <p className="portal-error" role="alert">{error}</p>}

      {created && (
        <section className="portal-panel portal-callout" style={{ marginBottom: 18 }}>
          <strong>One-time share link created (copy now — the token is not shown again)</strong>
          <p style={{ wordBreak: "break-all" }}>
            <Link to={created.share_path}>{`${window.location.origin}${created.share_path}`}</Link>
          </p>
        </section>
      )}

      <div className="portal-quick-grid">
        <section className="portal-panel">
          <div className="portal-panel-heading">
            <div><h2>Create share link</h2><p>Scoped to visit summaries or released reports</p></div>
            <Share2 size={20} />
          </div>
          <form className="portal-p3-form" onSubmit={handleCreate}>
            <div className="portal-form-grid">
              <label>Scope
                <select value={scope} onChange={(e) => setScope(e.target.value as "summary" | "reports")}>
                  <option value="summary">Visit summary</option>
                  <option value="reports">Released lab reports</option>
                </select>
              </label>
              <label>Expires in (hours, 1–72)
                <input type="number" min={1} max={72} required value={hours} onChange={(e) => setHours(e.target.value)} />
              </label>
            </div>
            <label>Recipient label
              <input type="text" value={recipient} onChange={(e) => setRecipient(e.target.value)} placeholder="e.g. Consulting Physician" />
            </label>
            <button type="submit" className="portal-primary portal-inline-button" disabled={busy}>
              {busy ? "Creating…" : "Create share link"}
            </button>
          </form>
        </section>

        <section className="portal-panel">
          <div className="portal-panel-heading">
            <div><h2>Your share links</h2><p>{links.length} total</p></div>
            <Link2 size={20} />
          </div>
          {loading ? (
            <p className="portal-muted" role="status">Loading links…</p>
          ) : links.length ? (
            <div className="portal-appointment-list">
              {links.map((link) => (
                <article className="portal-appointment-row" key={link.id}>
                  <div className="portal-appointment-copy">
                    <strong>{link.scope === "summary" ? "Visit summary" : "Released lab reports"} · {link.token_prefix}…</strong>
                    <span>{link.recipient_label || "Unlabelled recipient"} · Views: {link.access_count}</span>
                    <span>Expires {formatHospitalDateTime(link.expires_at)}</span>
                  </div>
                  <span className={`portal-status ${link.is_active ? "portal-status-booked" : "portal-status-cancelled"}`}>
                    {link.revoked_at ? "Revoked" : link.is_active ? "Active" : "Expired"}
                  </span>
                  {link.is_active && (
                    <button type="button" className="portal-text-danger" disabled={busy} onClick={() => void handleRevoke(link.id)}>
                      Revoke
                    </button>
                  )}
                </article>
              ))}
            </div>
          ) : (
            <div className="portal-empty compact"><span>No share links created yet.</span></div>
          )}
        </section>
      </div>
    </>
  );
}

export function PortalSharedRecordPage() {
  const { token = "" } = useParams();
  const [payload, setPayload] = useState<PortalSharedPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    portalReadSharedRecord(token)
      .then((res) => { if (active) setPayload(res); })
      .catch((e) => { if (active) setError(e instanceof Error ? e.message : "This share link is invalid, expired, or has been revoked."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [token]);

  return (
    <div className="portal-app">
      <header className="portal-topbar">
        <span className="portal-brand"><span className="portal-brand-mark">+</span><span>Carepoint<small>Shared patient record</small></span></span>
        <LanguageSwitch />
      </header>
      <main className="portal-main">
        {loading && <section className="portal-panel"><p className="portal-muted" role="status">Loading shared record…</p></section>}
        {!loading && error && (
          <section className="portal-panel">
            <h1>Record link unavailable</h1>
            <p className="portal-error" role="alert">{error}</p>
          </section>
        )}
        {!loading && payload && (
          <div className="portal-p3-stack">
            <section className="portal-panel">
              <p className="portal-eyebrow">Read-only shared record ({payload.scope})</p>
              <h1>{payload.patient.name}</h1>
              <p className="portal-muted">
                UHID: {payload.patient.uhid} · Sex: {patientSexLabel(payload.patient.sex)} · DOB: {payload.patient.dob} · Expires: {formatHospitalDateTime(payload.expires_at)}
              </p>
            </section>

            {payload.scope === "summary" && (
              <section className="portal-panel">
                <h2>Recent visits & diagnoses</h2>
                {payload.encounters.length ? (
                  <div className="portal-appointment-list">
                    {payload.encounters.map((enc) => (
                      <article className="portal-appointment-row" key={enc.number}>
                        <div className="portal-appointment-copy">
                          <strong>{enc.number} · {enc.department}</strong>
                          <span>{enc.practitioner || "Clinician"} · {formatHospitalDateTime(enc.opened_at)} ({formatHospitalTime(enc.opened_at)})</span>
                          <span>Diagnoses: {enc.diagnoses.map((d) => `${d.icd10_code} ${d.description}`).join("; ") || "None recorded"}</span>
                        </div>
                      </article>
                    ))}
                  </div>
                ) : <p className="portal-muted">No clinical encounters on record.</p>}
              </section>
            )}

            {payload.scope === "reports" && (
              <section className="portal-panel">
                <h2>Released laboratory reports</h2>
                {payload.reports.length ? (
                  <div className="portal-appointment-list">
                    {payload.reports.map((rep) => (
                      <article className="portal-appointment-row" key={rep.report_number}>
                        <div className="portal-appointment-copy">
                          <strong>{rep.report_number} · {rep.accession}</strong>
                          <span>{rep.facility} · {rep.department} · Issued {formatHospitalDateTime(rep.issued_at)}</span>
                          <span>Tests: {rep.tests.map((t) => t.name).join(", ")}</span>
                        </div>
                      </article>
                    ))}
                  </div>
                ) : <p className="portal-muted">No released laboratory reports available.</p>}
              </section>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
