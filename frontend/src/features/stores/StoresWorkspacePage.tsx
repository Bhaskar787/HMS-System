import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { BikramSambatDatePicker, Button, Card, PageHeader } from "../../shared/components/ui";
import {
  approvePurchaseOrder, createGrn, createIndent, createItem, createPurchaseOrder,
  createStore, createVendor, decideBatchCorrection, fetchBatchCorrections, fetchBatches,
  fetchGrns, fetchIndents, fetchItems, fetchLedger,
  fetchPurchaseOrders, fetchStockSummary, fetchStores, fetchVendors, issueIndent,
  requestBatchCorrection,
  type BatchCorrectionRecord, type BatchRecord,
  type GrnRecord, type IndentRecord, type InventoryItemRecord, type PurchaseOrderRecord,
  type StockLedgerRow, type StockSummary, type StoreLocation, type VendorRecord,
} from "./api";

type Tab = "stock" | "procurement" | "indents" | "corrections" | "ledger" | "setup";

export default function StoresWorkspacePage() {
  const { user, facility } = useAuth();
  const canWrite = hasPermission(user, "stores.write");
  const canApprove = hasPermission(user, "stores.approve");
  const [tab, setTab] = useState<Tab>("stock");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [stores, setStores] = useState<StoreLocation[]>([]);
  const [vendors, setVendors] = useState<VendorRecord[]>([]);
  const [items, setItems] = useState<InventoryItemRecord[]>([]);
  const [stock, setStock] = useState<StockSummary>({ balances: [], reorder_alerts: [], near_expiry: [] });
  const [pos, setPos] = useState<PurchaseOrderRecord[]>([]);
  const [grns, setGrns] = useState<GrnRecord[]>([]);
  const [indents, setIndents] = useState<IndentRecord[]>([]);
  const [ledger, setLedger] = useState<StockLedgerRow[]>([]);
  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [corrections, setCorrections] = useState<BatchCorrectionRecord[]>([]);
  const [recallBatch, setRecallBatch] = useState("");
  const [corrForm, setCorrForm] = useState({ batch_id: "", expiry_date: "", unit_cost: "", mrp: "", reason: "" });
  const [decisionNotes, setDecisionNotes] = useState<Record<string, string>>({});

  // Compact forms state
  const [storeForm, setStoreForm] = useState({ code: "", name: "", kind: "central" });
  const [vendorForm, setVendorForm] = useState({ code: "", name: "", tax_number: "", contact_phone: "" });
  const [itemForm, setItemForm] = useState({ sku: "", name: "", generic_name: "", is_narcotic: false, category: "drug", purchase_unit: "Box", issue_unit: "Tab", conversion_factor: "10", reorder_level: "20" });
  const [poForm, setPoForm] = useState({ store_id: "", vendor_id: "", item_id: "", qty_ordered: "5", unit_cost: "100" });
  const [grnForm, setGrnForm] = useState({ store_id: "", vendor_id: "", purchase_order_id: "", invoice_no: "", item_id: "", batch_no: "", qty_received: "5", unit_cost: "100", mrp: "120", expiry_date: "" });
  const [indentForm, setIndentForm] = useState({ from_store_id: "", to_store_id: "", item_id: "", qty_requested: "5" });

  const loadAll = useCallback(async (batchQuery = "") => {
    try {
      const [s, v, i, st, po, g, ind, led, bt, corr] = await Promise.all([
        fetchStores(), fetchVendors(), fetchItems(), fetchStockSummary(),
        fetchPurchaseOrders(), fetchGrns(), fetchIndents(), fetchLedger(batchQuery),
        fetchBatches(), fetchBatchCorrections(),
      ]);
      setError(null);
      setStores(s); setVendors(v); setItems(i); setStock(st); setPos(po); setGrns(g); setIndents(ind); setLedger(led);
      setBatches(bt); setCorrections(corr);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load store inventory data.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void Promise.all([
      fetchStores(), fetchVendors(), fetchItems(), fetchStockSummary(),
      fetchPurchaseOrders(), fetchGrns(), fetchIndents(), fetchLedger(""),
      fetchBatches(), fetchBatchCorrections(),
    ])
      .then(([s, v, i, st, po, g, ind, led, bt, corr]) => {
        if (!active) return;
        setError(null);
        setStores(s); setVendors(v); setItems(i); setStock(st); setPos(po); setGrns(g); setIndents(ind); setLedger(led);
        setBatches(bt); setCorrections(corr);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Could not load store inventory data.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [facility]);

  async function runAction(task: () => Promise<void>, okMsg: string) {
    setError(null); setNotice(null);
    try {
      await task();
      setNotice(okMsg);
      await loadAll(recallBatch);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Operation failed.");
    }
  }

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="PHARMACY & SUPPLY"
        title="Central store & procurement"
        description="Manage stores, vendors, purchase orders, batch GRNs, FEFO indents, and the immutable stock ledger."
      />
      <div className="rbac-tabs" role="tablist" aria-label="Stores sections">
        {([
          ["stock", "Stock & alerts"],
          ["procurement", "Purchase orders & GRN"],
          ["indents", "Indents & transfers"],
          ["corrections", "Batch corrections"],
          ["ledger", "Ledger & recall"],
          ["setup", "Stores, vendors & items"],
        ] as const).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key}
            className={`rbac-tab ${tab === key ? "active" : ""}`} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>

      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
      {loading && <Card><p className="loading-state" role="status">Loading inventory workspace…</p></Card>}

      {!loading && tab === "stock" && (
        <>
          <Card>
            <h2>Batch stock on hand</h2>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Store</th><th>SKU</th><th>Item</th><th>Batch</th><th>Expiry</th><th>MRP</th><th>Qty on hand</th></tr></thead>
                <tbody>
                  {stock.balances.length ? stock.balances.map((b) => (
                    <tr key={`${b.store_id}-${b.batch_id}`}>
                      <td>{b.store_code}</td><td>{b.sku}</td><td>{b.item_name}</td>
                      <td>{b.batch_no}</td><td>{b.expiry_date ?? "—"}</td><td>NPR {b.mrp}</td>
                      <td><strong>{b.qty_on_hand}</strong> {b.issue_unit}</td>
                    </tr>
                  )) : <tr><td colSpan={7} className="empty">No active stock batches recorded yet. Receive a GRN to populate stock.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>
          <div className="portal-form-grid">
            <Card>
              <h2>Reorder alerts</h2>
              {stock.reorder_alerts.length ? (
                <ul className="perms">
                  {stock.reorder_alerts.map((a) => (
                    <li key={a.item_id}><strong>{a.name}</strong> ({a.sku}) — {a.qty_on_hand} left (reorder ≤ {a.reorder_level})</li>
                  ))}
                </ul>
              ) : <p className="hint">No items at or below reorder threshold.</p>}
            </Card>
            <Card>
              <h2>Near-expiry watch (≤ 90 days)</h2>
              {stock.near_expiry.length ? (
                <ul className="perms">
                  {stock.near_expiry.map((b) => (
                    <li key={`${b.store_id}-${b.batch_id}`}><strong>{b.item_name}</strong> [{b.batch_no}] at {b.store_code} — exp {b.expiry_date} ({b.qty_on_hand} {b.issue_unit})</li>
                  ))}
                </ul>
              ) : <p className="hint">No batches expiring within 90 days.</p>}
            </Card>
          </div>
        </>
      )}

      {!loading && tab === "procurement" && (
        <>
          {canWrite && (
            <Card>
              <h2>Create purchase order</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => createPurchaseOrder({
                  store_id: poForm.store_id, vendor_id: poForm.vendor_id,
                  lines: [{ item_id: poForm.item_id, qty_ordered: poForm.qty_ordered, unit_cost: poForm.unit_cost }],
                }).then(() => undefined), "Purchase order created.");
              }}>
                <label>Store<select required value={poForm.store_id} onChange={(e) => setPoForm({ ...poForm, store_id: e.target.value })}><option value="">Select store</option>{stores.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</select></label>
                <label>Vendor<select required value={poForm.vendor_id} onChange={(e) => setPoForm({ ...poForm, vendor_id: e.target.value })}><option value="">Select vendor</option>{vendors.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></label>
                <label>Item<select required value={poForm.item_id} onChange={(e) => setPoForm({ ...poForm, item_id: e.target.value })}><option value="">Select item</option>{items.map((i) => <option key={i.id} value={i.id}>{i.sku} · {i.name}</option>)}</select></label>
                <label>Qty ordered<input type="number" min="1" step="0.01" required value={poForm.qty_ordered} onChange={(e) => setPoForm({ ...poForm, qty_ordered: e.target.value })} /></label>
                <label>Unit cost (NPR)<input type="number" min="0" step="0.01" required value={poForm.unit_cost} onChange={(e) => setPoForm({ ...poForm, unit_cost: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Create PO</Button></div>
              </form>
            </Card>
          )}
          <Card>
            <h2>Purchase orders</h2>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>PO number</th><th>Store</th><th>Vendor</th><th>Total</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {pos.length ? pos.map((po) => (
                    <tr key={po.id}>
                      <td><strong>{po.po_number}</strong></td><td>{po.store_code}</td><td>{po.vendor_name}</td>
                      <td>NPR {po.total_amount}</td><td><span className="badge">{po.status}</span></td>
                      <td>{po.status === "draft" && canApprove ? <Button type="button" variant="secondary" onClick={() => void runAction(() => approvePurchaseOrder(po.id).then(() => undefined), `Approved ${po.po_number}.`)}>Approve</Button> : "—"}</td>
                    </tr>
                  )) : <tr><td colSpan={6} className="empty">No purchase orders recorded.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>
          {canWrite && (
            <Card>
              <h2>Receive goods (GRN)</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => createGrn({
                  store_id: grnForm.store_id, vendor_id: grnForm.vendor_id,
                  purchase_order_id: grnForm.purchase_order_id || null, invoice_no: grnForm.invoice_no,
                  lines: [{ item_id: grnForm.item_id, batch_no: grnForm.batch_no, qty_received: grnForm.qty_received, unit_cost: grnForm.unit_cost, mrp: grnForm.mrp, expiry_date: grnForm.expiry_date || null }],
                }).then(() => undefined), "Goods receipt recorded into stock ledger.");
              }}>
                <label>Store<select required value={grnForm.store_id} onChange={(e) => setGrnForm({ ...grnForm, store_id: e.target.value })}><option value="">Select store</option>{stores.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</select></label>
                <label>Vendor<select required value={grnForm.vendor_id} onChange={(e) => setGrnForm({ ...grnForm, vendor_id: e.target.value })}><option value="">Select vendor</option>{vendors.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></label>
                <label>Approved PO (optional)<select value={grnForm.purchase_order_id} onChange={(e) => setGrnForm({ ...grnForm, purchase_order_id: e.target.value })}><option value="">Direct GRN</option>{pos.filter((p) => p.status === "approved").map((p) => <option key={p.id} value={p.id}>{p.po_number}</option>)}</select></label>
                <label>Vendor invoice #<input value={grnForm.invoice_no} onChange={(e) => setGrnForm({ ...grnForm, invoice_no: e.target.value })} /></label>
                <label>Item<select required value={grnForm.item_id} onChange={(e) => setGrnForm({ ...grnForm, item_id: e.target.value })}><option value="">Select item</option>{items.map((i) => <option key={i.id} value={i.id}>{i.sku} · {i.name}</option>)}</select></label>
                <label>Batch number<input required value={grnForm.batch_no} onChange={(e) => setGrnForm({ ...grnForm, batch_no: e.target.value })} /></label>
                <label>Qty received (purchase unit)<input type="number" min="0.01" step="0.01" required value={grnForm.qty_received} onChange={(e) => setGrnForm({ ...grnForm, qty_received: e.target.value })} /></label>
                <label>Cost per purchase unit<input type="number" min="0" step="0.01" required value={grnForm.unit_cost} onChange={(e) => setGrnForm({ ...grnForm, unit_cost: e.target.value })} /></label>
                <label>MRP per purchase unit<input type="number" min="0" step="0.01" required value={grnForm.mrp} onChange={(e) => setGrnForm({ ...grnForm, mrp: e.target.value })} /></label>
                <label>Expiry date<BikramSambatDatePicker value={grnForm.expiry_date} onChange={(v) => setGrnForm({ ...grnForm, expiry_date: v })} /></label>
                <div className="form-actions"><Button type="submit">Post GRN</Button></div>
              </form>
              {!!grns.length && <p className="hint" style={{ marginTop: 12 }}>Latest GRNs: {grns.slice(0, 5).map((g) => g.grn_number).join(", ")}</p>}
            </Card>
          )}
        </>
      )}

      {!loading && tab === "indents" && (
        <>
          {canWrite && (
            <Card>
              <h2>Request store indent transfer</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => createIndent({
                  from_store_id: indentForm.from_store_id, to_store_id: indentForm.to_store_id,
                  lines: [{ item_id: indentForm.item_id, qty_requested: indentForm.qty_requested }],
                }).then(() => undefined), "Store indent created.");
              }}>
                <label>From store<select required value={indentForm.from_store_id} onChange={(e) => setIndentForm({ ...indentForm, from_store_id: e.target.value })}><option value="">Select source</option>{stores.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</select></label>
                <label>To store<select required value={indentForm.to_store_id} onChange={(e) => setIndentForm({ ...indentForm, to_store_id: e.target.value })}><option value="">Select destination</option>{stores.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</select></label>
                <label>Item<select required value={indentForm.item_id} onChange={(e) => setIndentForm({ ...indentForm, item_id: e.target.value })}><option value="">Select item</option>{items.map((i) => <option key={i.id} value={i.id}>{i.sku} · {i.name}</option>)}</select></label>
                <label>Qty (issue units)<input type="number" min="0.01" step="0.01" required value={indentForm.qty_requested} onChange={(e) => setIndentForm({ ...indentForm, qty_requested: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Create indent</Button></div>
              </form>
            </Card>
          )}
          <Card>
            <h2>Store indents</h2>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Indent #</th><th>From</th><th>To</th><th>Items</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {indents.length ? indents.map((ind) => (
                    <tr key={ind.id}>
                      <td><strong>{ind.indent_number}</strong></td><td>{ind.from_store_code}</td><td>{ind.to_store_code}</td>
                      <td>{ind.lines.map((l) => `${l.sku} (${l.qty_requested})`).join(", ")}</td>
                      <td><span className="badge">{ind.status}</span></td>
                      <td>{ind.status === "requested" && canApprove ? <Button type="button" variant="secondary" onClick={() => void runAction(() => issueIndent(ind.id).then(() => undefined), `Issued ${ind.indent_number} (FEFO).`)}>Issue FEFO</Button> : "—"}</td>
                    </tr>
                  )) : <tr><td colSpan={6} className="empty">No indents recorded.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}

      {!loading && tab === "corrections" && (
        <>
          {canWrite && (
            <Card>
              <h2>Request received batch correction</h2>
              <p className="hint">Fix a mistyped expiry date or per-unit price after GRN receipt. A second supervisor must approve before changes take effect.</p>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => requestBatchCorrection({
                  batch_id: corrForm.batch_id,
                  expiry_date: corrForm.expiry_date || null,
                  ...(corrForm.unit_cost !== "" ? { unit_cost: corrForm.unit_cost } : {}),
                  ...(corrForm.mrp !== "" ? { mrp: corrForm.mrp } : {}),
                  reason: corrForm.reason,
                }).then(() => { setCorrForm({ batch_id: "", expiry_date: "", unit_cost: "", mrp: "", reason: "" }); }), "Batch correction submitted for supervisor approval.");
              }}>
                <label>Batch
                  <select required value={corrForm.batch_id} onChange={(e) => {
                    const selected = batches.find((b) => b.id === e.target.value);
                    setCorrForm({
                      batch_id: e.target.value,
                      expiry_date: selected?.expiry_date ?? "",
                      unit_cost: selected?.unit_cost ?? "",
                      mrp: selected?.mrp ?? "",
                      reason: corrForm.reason,
                    });
                  }}>
                    <option value="">Select batch</option>
                    {batches.map((b) => <option key={b.id} value={b.id}>{b.sku} · {b.item_name} [{b.batch_no}] (exp {b.expiry_date ?? "—"}, MRP {b.mrp})</option>)}
                  </select>
                </label>
                <label>Corrected expiry date<BikramSambatDatePicker value={corrForm.expiry_date} onChange={(v) => setCorrForm({ ...corrForm, expiry_date: v })} /></label>
                <label>Corrected unit cost (NPR / issue unit)<input type="number" min="0" step="0.01" value={corrForm.unit_cost} onChange={(e) => setCorrForm({ ...corrForm, unit_cost: e.target.value })} /></label>
                <label>Corrected MRP (NPR / issue unit)<input type="number" min="0" step="0.01" value={corrForm.mrp} onChange={(e) => setCorrForm({ ...corrForm, mrp: e.target.value })} /></label>
                <label>Reason<input required value={corrForm.reason} onChange={(e) => setCorrForm({ ...corrForm, reason: e.target.value })} placeholder="e.g. Box sticker misread during GRN" /></label>
                <div className="form-actions"><Button type="submit">Submit for approval</Button></div>
              </form>
            </Card>
          )}
          <Card>
            <h2>Batch correction requests & audit trail</h2>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Item / Batch</th><th>Previous</th><th>Proposed</th><th>Reason</th><th>Status</th><th>Decision</th></tr></thead>
                <tbody>
                  {corrections.length ? corrections.map((c) => {
                    const isSelf = c.requested_by === user?.username;
                    return (
                      <tr key={c.id}>
                        <td><strong>{c.sku}</strong> · {c.item_name}<br /><span className="hint">{c.batch_no} · by {c.requested_by ?? "—"}</span></td>
                        <td>Exp {c.old_expiry_date ?? "—"} · Cost {c.old_unit_cost} · MRP {c.old_mrp}</td>
                        <td>Exp {c.new_expiry_date ?? "—"} · Cost {c.new_unit_cost} · MRP {c.new_mrp}</td>
                        <td>{c.reason}</td>
                        <td><span className="badge">{c.status}</span>{c.decided_by_username ? <div className="hint">by {c.decided_by_username}</div> : null}</td>
                        <td>
                          {c.status === "pending" && canApprove ? (
                            isSelf ? <span className="hint">Awaiting second supervisor</span> : (
                              <div className="actions-row">
                                <input
                                  aria-label={`Decision note for ${c.batch_no}`}
                                  placeholder="Note (required to reject)"
                                  value={decisionNotes[c.id] ?? ""}
                                  onChange={(e) => setDecisionNotes({ ...decisionNotes, [c.id]: e.target.value })}
                                />
                                <Button type="button" variant="secondary" onClick={() => void runAction(() => decideBatchCorrection(c.id, { approve: true, decision_note: decisionNotes[c.id] ?? "" }).then(() => undefined), `Approved correction for ${c.batch_no}.`)}>Approve</Button>
                                <Button type="button" variant="secondary" onClick={() => void runAction(() => decideBatchCorrection(c.id, { approve: false, decision_note: decisionNotes[c.id] ?? "" }).then(() => undefined), `Rejected correction for ${c.batch_no}.`)}>Reject</Button>
                              </div>
                            )
                          ) : (c.decision_note || "—")}
                        </td>
                      </tr>
                    );
                  }) : <tr><td colSpan={6} className="empty">No batch corrections requested.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}

      {!loading && tab === "ledger" && (
        <Card>
          <h2>Immutable stock ledger & batch recall</h2>
          <form className="form-grid" onSubmit={(e: FormEvent) => { e.preventDefault(); void loadAll(recallBatch); }}>
            <label>Trace batch number<input placeholder="e.g. B-2026-01" value={recallBatch} onChange={(e) => setRecallBatch(e.target.value)} /></label>
            <div className="form-actions"><Button type="submit" variant="secondary">Trace batch</Button></div>
          </form>
          <div className="table-wrap" style={{ marginTop: 14 }}>
            <table className="data-table">
              <thead><tr><th>Store</th><th>Item</th><th>Batch</th><th>Movement</th><th>Delta</th><th>Reference</th><th>By</th></tr></thead>
              <tbody>
                {ledger.length ? ledger.map((r) => (
                  <tr key={r.id}>
                    <td>{r.store_code}</td><td>{r.sku} · {r.item_name}</td><td>{r.batch_no}</td>
                    <td>{r.movement_type.replaceAll("_", " ")}</td><td><strong>{r.qty_delta}</strong></td>
                    <td>{r.reference_type}: {r.reference_id}</td><td>{r.actor ?? "system"}</td>
                  </tr>
                )) : <tr><td colSpan={7} className="empty">No stock movements recorded yet.</td></tr>}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {!loading && tab === "setup" && (
        <div className="page-stack">
          {canWrite && (
            <>
              <Card>
                <h2>Add store location</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => createStore(storeForm).then(() => setStoreForm({ code: "", name: "", kind: "central" })), "Store created.");
                }}>
                  <label>Code<input required value={storeForm.code} onChange={(e) => setStoreForm({ ...storeForm, code: e.target.value.toUpperCase() })} placeholder="CEN" /></label>
                  <label>Name<input required value={storeForm.name} onChange={(e) => setStoreForm({ ...storeForm, name: e.target.value })} placeholder="Central Store" /></label>
                  <label>Type<select value={storeForm.kind} onChange={(e) => setStoreForm({ ...storeForm, kind: e.target.value })}><option value="central">Central store</option><option value="pharmacy">Pharmacy outlet</option><option value="lab">Lab sub-store</option><option value="ward">Ward sub-store</option><option value="ot">OT store</option></select></label>
                  <div className="form-actions"><Button type="submit">Save store</Button></div>
                </form>
              </Card>
              <Card>
                <h2>Add vendor</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => createVendor(vendorForm).then(() => setVendorForm({ code: "", name: "", tax_number: "", contact_phone: "" })), "Vendor created.");
                }}>
                  <label>Code<input required value={vendorForm.code} onChange={(e) => setVendorForm({ ...vendorForm, code: e.target.value.toUpperCase() })} placeholder="VND-01" /></label>
                  <label>Name<input required value={vendorForm.name} onChange={(e) => setVendorForm({ ...vendorForm, name: e.target.value })} /></label>
                  <label>PAN / VAT #<input value={vendorForm.tax_number} onChange={(e) => setVendorForm({ ...vendorForm, tax_number: e.target.value })} /></label>
                  <label>Phone<input value={vendorForm.contact_phone} onChange={(e) => setVendorForm({ ...vendorForm, contact_phone: e.target.value })} /></label>
                  <div className="form-actions"><Button type="submit">Save vendor</Button></div>
                </form>
              </Card>
              <Card>
                <h2>Add inventory item</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => createItem(itemForm).then(() => setItemForm({ sku: "", name: "", generic_name: "", is_narcotic: false, category: "drug", purchase_unit: "Box", issue_unit: "Tab", conversion_factor: "10", reorder_level: "20" })), "Inventory item created.");
                }}>
                  <label>SKU<input required value={itemForm.sku} onChange={(e) => setItemForm({ ...itemForm, sku: e.target.value.toUpperCase() })} placeholder="PCM-500" /></label>
                  <label>Name<input required value={itemForm.name} onChange={(e) => setItemForm({ ...itemForm, name: e.target.value })} /></label>
                  <label>Generic name<input value={itemForm.generic_name} onChange={(e) => setItemForm({ ...itemForm, generic_name: e.target.value })} /></label>
                  <label>Category<select value={itemForm.category} onChange={(e) => setItemForm({ ...itemForm, category: e.target.value })}><option value="drug">Medicine / Drug</option><option value="consumable">Medical consumable</option><option value="reagent">Lab reagent</option><option value="implant">Surgical implant</option><option value="general">General</option></select></label>
                  <label>Purchase unit<input required value={itemForm.purchase_unit} onChange={(e) => setItemForm({ ...itemForm, purchase_unit: e.target.value })} /></label>
                  <label>Issue unit<input required value={itemForm.issue_unit} onChange={(e) => setItemForm({ ...itemForm, issue_unit: e.target.value })} /></label>
                  <label>Units / purchase pack<input type="number" min="1" step="0.01" required value={itemForm.conversion_factor} onChange={(e) => setItemForm({ ...itemForm, conversion_factor: e.target.value })} /></label>
                  <label>Reorder level<input type="number" min="0" step="0.01" required value={itemForm.reorder_level} onChange={(e) => setItemForm({ ...itemForm, reorder_level: e.target.value })} /></label>
                  <label className="check-option"><input type="checkbox" checked={itemForm.is_narcotic} onChange={(e) => setItemForm({ ...itemForm, is_narcotic: e.target.checked })} />Controlled drug (narcotic or psychotropic)</label>
                  <div className="form-actions"><Button type="submit">Save item</Button></div>
                </form>
              </Card>
            </>
          )}
        </div>
      )}
    </div>
  );
}
