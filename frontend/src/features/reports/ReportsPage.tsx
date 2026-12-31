import { useCallback, useEffect, useState, type FormEvent } from "react";
import { hasPermission } from "../auth/access";
import { useAuth } from "../auth/AuthProvider";
import { rupees } from "../billing/presentation";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, DataTable, EmptyState, LoadingState, PageHeader, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import {
  fetchCensus, fetchCollections, fetchDiagnostics, fetchHmisConfig, fetchHmisExports,
  fetchHmisMappings, fetchStockAlerts, fetchUnbilled, generateHmisExport, saveHmisConfig, saveHmisMapping,
  type CensusReport, type CollectionsReport, type DiagnosticsReport, type HmisConfigEnvelope,
  type HmisExport, type HmisMapping, type StockAlertsReport, type UnbilledReport,
} from "./api";
import { hmisExportToCsv, occupancyPercent, triggerDownload } from "./presentation";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import "../billing/billing.css";

type Tab = "census" | "collections" | "unbilled" | "diagnostics" | "stock" | "hmis";

function todayIso() {
  return new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kathmandu" });
}

export default function ReportsPage() {
  const { user, facility } = useAuth();
  const canConfigure = hasPermission(user, "reports.configure");
  const canExport = hasPermission(user, "reports.export");

  const [tab, setTab] = useState<Tab>("census");
  const [dateFrom, setDateFrom] = useState(todayIso);
  const [dateTo, setDateTo] = useState(todayIso);
  const [olderThanHours, setOlderThanHours] = useState("0");

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [census, setCensus] = useState<CensusReport | null>(null);
  const [collections, setCollections] = useState<CollectionsReport | null>(null);
  const [unbilled, setUnbilled] = useState<UnbilledReport | null>(null);
  const [diagnostics, setDiagnostics] = useState<DiagnosticsReport | null>(null);
  const [stock, setStock] = useState<StockAlertsReport | null>(null);
  const [hmisConfig, setHmisConfig] = useState<HmisConfigEnvelope | null>(null);
  const [mappings, setMappings] = useState<HmisMapping[]>([]);
  const [exportsList, setExportsList] = useState<HmisExport[]>([]);

  const [cfgForm, setCfgForm] = useState({ org_unit_code: "", org_unit_name: "", data_set_code: "" });
  const [mapForm, setMapForm] = useState({ indicator_key: "opd_visits", data_element_code: "", category_option_combo: "", display_name: "" });
  const [exportForm, setExportForm] = useState({ period: todayIso().slice(0, 7).replace("-", ""), period_start: todayIso(), period_end: todayIso() });

  const applyLoaded = useCallback(([c, col, u, d, s, cfg, maps, exps]: [
    CensusReport, CollectionsReport, UnbilledReport, DiagnosticsReport, StockAlertsReport,
    HmisConfigEnvelope, HmisMapping[], HmisExport[],
  ]) => {
    setError(null);
    setCensus(c);
    setCollections(col);
    setUnbilled(u);
    setDiagnostics(d);
    setStock(s);
    setHmisConfig(cfg);
    if (cfg.config) {
      setCfgForm({
        org_unit_code: cfg.config.org_unit_code,
        org_unit_name: cfg.config.org_unit_name,
        data_set_code: cfg.config.data_set_code,
      });
    }
    setMappings(maps);
    setExportsList(exps);
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      applyLoaded(await Promise.all([
        fetchCensus(dateFrom, dateTo),
        fetchCollections(dateFrom, dateTo),
        fetchUnbilled(olderThanHours || "0"),
        fetchDiagnostics(dateFrom, dateTo),
        fetchStockAlerts(),
        fetchHmisConfig(),
        fetchHmisMappings(),
        fetchHmisExports(),
      ]));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load reports.");
    } finally {
      setLoading(false);
    }
  }, [applyLoaded, dateFrom, dateTo, olderThanHours]);

  useEffect(() => {
    let active = true;
    void Promise.all([
      fetchCensus(dateFrom, dateTo),
      fetchCollections(dateFrom, dateTo),
      fetchUnbilled(olderThanHours || "0"),
      fetchDiagnostics(dateFrom, dateTo),
      fetchStockAlerts(),
      fetchHmisConfig(),
      fetchHmisMappings(),
      fetchHmisExports(),
    ])
      .then((res) => { if (active) applyLoaded(res); })
      .catch((err) => { if (active) setError(err instanceof Error ? err.message : "Could not load reports."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [applyLoaded, dateFrom, dateTo, olderThanHours, facility]);

  async function runAction(fn: () => Promise<void>, ok: string) {
    setError(null);
    setNotice(null);
    try {
      await fn();
      setNotice(ok);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
    }
  }

  function handleSaveConfig(e: FormEvent) {
    e.preventDefault();
    void runAction(async () => {
      await saveHmisConfig({ ...cfgForm, is_active: true });
    }, "DHIS2 facility configuration saved.");
  }

  function handleSaveMapping(e: FormEvent) {
    e.preventDefault();
    void runAction(async () => {
      await saveHmisMapping(mapForm);
      setMapForm((prev) => ({ ...prev, data_element_code: "", category_option_combo: "", display_name: "" }));
    }, "HMIS indicator mapping saved.");
  }

  function handleGenerateExport(e: FormEvent) {
    e.preventDefault();
    void runAction(async () => {
      await generateHmisExport(exportForm);
    }, "Immutable HMIS export generated.");
  }

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="GOVERNANCE & MIS"
        title="Operational reports & HMIS"
        description="Facility-scoped census, collections, unbilled audit, diagnostics backlog, stock alerts, and DHIS2/HMIS exports."
      />

      <Card>
        <div className="bill-form">
          <label>
            From date
            <TextInput type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
          </label>
          <label>
            To date
            <TextInput type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
          </label>
          <label>
            Unbilled age ≥ (hours)
            <TextInput type="number" min={0} value={olderThanHours} onChange={(e) => setOlderThanHours(e.target.value)} />
          </label>
          <Button type="button" variant="secondary" onClick={() => void load()}>Refresh reports</Button>
        </div>
      </Card>

      <div className="tabs er-tabs" role="tablist" aria-label="Report sections">
        {([
          ["census", "Daily census"],
          ["collections", "Collections & shifts"],
          ["unbilled", "Unbilled audit"],
          ["diagnostics", "Diagnostics backlog"],
          ["stock", "Stock & expiry"],
          ["hmis", "MoHP HMIS / DHIS2"],
        ] as [Tab, string][]).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>

      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
      {loading && <Card><LoadingState label="Loading facility reports…" /></Card>}

      {!loading && tab === "census" && census && (
        <div className="page-stack">
          <Card>
            <h2>Hospital census ({census.date_from} to {census.date_to})</h2>
            <dl className="er-facts bill-figures">
              <div><dt>OPD visits</dt><dd>{census.opd_visits}</dd></div>
              <div><dt>ER visits</dt><dd>{census.er_visits} ({census.er_currently_open} open)</dd></div>
              <div><dt>IPD admissions</dt><dd>{census.ipd_admissions}</dd></div>
              <div><dt>IPD discharges</dt><dd>{census.ipd_discharges} ({census.ipd_deaths} deaths)</dd></div>
              <div><dt>Occupied beds</dt><dd>{census.beds_occupied} / {census.beds_total_active} ({occupancyPercent(census.beds_occupied, census.beds_total_active)})</dd></div>
              <div><dt>OT operations</dt><dd>{census.ot_operations} ({census.ot_completed} completed)</dd></div>
              <div><dt>ICU / HDU patients</dt><dd>{census.icu_current_patients} across {census.icu_units_active} units</dd></div>
            </dl>
          </Card>
        </div>
      )}

      {!loading && tab === "collections" && collections && (
        <div className="page-stack">
          <Card>
            <h2>Collections & cashier summary</h2>
            <dl className="er-facts bill-figures">
              <div><dt>Payments</dt><dd>{rupees(collections.totals.payments)}</dd></div>
              <div><dt>Deposits received</dt><dd>{rupees(collections.totals.deposits)}</dd></div>
              <div><dt>Refunds paid</dt><dd>{rupees(collections.totals.refunds)}</dd></div>
              <div><dt>Deposit balance held</dt><dd>{rupees(collections.totals.deposit_balance_held)}</dd></div>
              <div><dt>Open / Closed shifts</dt><dd>{collections.shift_summary.open_count} / {collections.shift_summary.closed_count}</dd></div>
              <div><dt>Shift variance total</dt><dd>{rupees(collections.shift_summary.total_variance)}</dd></div>
            </dl>
          </Card>
          <Card>
            <h3>By payment method</h3>
            {collections.by_method.length ? (
              <DataTable>
                <thead><tr><th>Method</th><th className="bill-num">Received</th><th className="bill-num">Returned</th><th className="bill-num">Net</th></tr></thead>
                <tbody>
                  {collections.by_method.map((m) => (
                    <tr key={m.method}><td>{m.method.toUpperCase()}</td><td className="bill-num">{rupees(m.received)}</td><td className="bill-num">{rupees(m.returned)}</td><td className="bill-num"><strong>{rupees(m.net)}</strong></td></tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No collections" description="No receipts were recorded in the selected date range." />}
          </Card>
          <Card>
            <h3>Cashier shifts & handovers</h3>
            {collections.shifts.length ? (
              <DataTable>
                <thead><tr><th>Shift</th><th>Counter</th><th>Cashier</th><th>Status</th><th className="bill-num">Expected</th><th className="bill-num">Counted</th><th className="bill-num">Variance</th><th>Handover</th></tr></thead>
                <tbody>
                  {collections.shifts.map((s) => (
                    <tr key={s.id}>
                      <td>{s.number}</td><td>{s.counter}</td><td>{s.cashier_name}</td>
                      <td><Badge tone={s.status === "open" ? "info" : "neutral"}>{s.status}</Badge></td>
                      <td className="bill-num">{s.expected_cash ? rupees(s.expected_cash) : "—"}</td>
                      <td className="bill-num">{s.counted_cash ? rupees(s.counted_cash) : "—"}</td>
                      <td className="bill-num">{s.variance ? rupees(s.variance) : "—"}</td>
                      <td>{s.handed_to_name ? `${s.handed_to_name} (${s.handover_accepted ? "accepted" : "pending"})` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No shifts" description="No cashier shifts opened in this period." />}
          </Card>
        </div>
      )}

      {!loading && tab === "unbilled" && unbilled && (
        <div className="page-stack">
          <Card>
            <h2>Unbilled services audit</h2>
            <dl className="er-facts bill-figures">
              <div><dt>Pending charges</dt><dd>{unbilled.summary.total_pending}</dd></div>
              <div><dt>Unpriced items</dt><dd>{unbilled.summary.unpriced_count}</dd></div>
              <div><dt>After discharge / closure</dt><dd>{unbilled.summary.after_discharge_or_closure_count}</dd></div>
            </dl>
          </Card>
          <Card>
            {unbilled.items.length ? (
              <DataTable>
                <thead><tr><th>Patient</th><th>Service</th><th>Source</th><th className="bill-num">Qty</th><th className="bill-num">Est. Total</th><th>Age (h)</th><th>Flags</th></tr></thead>
                <tbody>
                  {unbilled.items.map((item) => (
                    <tr key={item.id}>
                      <td><strong>{item.patient_name}</strong><br /><small>{item.patient_uhid}</small></td>
                      <td>{item.description}<br /><small>{item.service_code}</small></td>
                      <td>{item.source_module}</td>
                      <td className="bill-num">{item.quantity}</td>
                      <td className="bill-num">{item.is_unpriced ? "Unpriced" : rupees(item.estimated_total)}</td>
                      <td>{item.age_hours}h</td>
                      <td>
                        {item.is_unpriced && <Badge tone="warning">Unpriced</Badge>}{" "}
                        {item.after_discharge_or_closure && <Badge tone="info">Post-closure</Badge>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No unbilled charges" description="All visible pending charges are within the selected filter." />}
          </Card>
        </div>
      )}

      {!loading && tab === "diagnostics" && diagnostics && (
        <div className="page-stack">
          <Card>
            <h2>Pending diagnostic results & critical alerts</h2>
            <dl className="er-facts bill-figures">
              <div><dt>Pending lab tests</dt><dd>{diagnostics.summary.pending_lab_count}</dd></div>
              <div><dt>Unacknowledged criticals</dt><dd>{diagnostics.summary.pending_critical_count}</dd></div>
              <div><dt>Microbiology backlog</dt><dd>{diagnostics.summary.pending_microbiology_count}</dd></div>
            </dl>
          </Card>
          <Card>
            <h3>Pending laboratory tests</h3>
            {diagnostics.pending_lab.length ? (
              <DataTable>
                <thead><tr><th>Accession</th><th>Patient</th><th>Test</th><th>Priority</th><th>Status</th><th>Requested</th></tr></thead>
                <tbody>
                  {diagnostics.pending_lab.map((row) => (
                    <tr key={row.ordered_test_id}>
                      <td>{row.accession}</td><td>{row.patient_name} ({row.patient_uhid})</td><td>{row.test_name}</td>
                      <td><Badge tone={row.priority === "urgent" ? "warning" : "neutral"}>{row.priority}</Badge></td>
                      <td>{row.order_status}</td><td>{formatHospitalDateTime(row.requested_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No pending lab tests" description="All ordered lab tests have authorized results." />}
          </Card>
          <Card>
            <h3>Critical notification backlog</h3>
            {diagnostics.critical_notifications.length ? (
              <DataTable>
                <thead><tr><th>Accession</th><th>Patient</th><th>Alert status</th><th>Created</th></tr></thead>
                <tbody>
                  {diagnostics.critical_notifications.map((row) => (
                    <tr key={row.id}>
                      <td>{row.accession}</td><td>{row.patient_name} ({row.patient_uhid})</td>
                      <td><Badge tone="warning">{row.status}</Badge></td><td>{formatHospitalDateTime(row.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No open critical alerts" description="All critical notifications have been acknowledged." />}
          </Card>
        </div>
      )}

      {!loading && tab === "stock" && stock && (
        <div className="page-stack">
          <Card>
            <h2>Store & pharmacy stock alerts</h2>
            <dl className="er-facts bill-figures">
              <div><dt>Expired</dt><dd>{stock.summary.expired_count}</dd></div>
              <div><dt>Expiring 0–30d</dt><dd>{stock.summary.expiring_30_count}</dd></div>
              <div><dt>Expiring 31–60d</dt><dd>{stock.summary.expiring_60_count}</dd></div>
              <div><dt>Expiring 61–90d</dt><dd>{stock.summary.expiring_90_count}</dd></div>
              <div><dt>Below reorder min</dt><dd>{stock.summary.below_reorder_count}</dd></div>
            </dl>
          </Card>
          <Card>
            <h3>Below reorder threshold</h3>
            {stock.reorder_alerts.length ? (
              <DataTable>
                <thead><tr><th>SKU</th><th>Item</th><th className="bill-num">On hand</th><th className="bill-num">Reorder level</th><th className="bill-num">Min level</th></tr></thead>
                <tbody>
                  {stock.reorder_alerts.map((r) => (
                    <tr key={r.item_id}><td>{r.sku}</td><td>{r.name}</td><td className="bill-num">{r.qty_on_hand}</td><td className="bill-num">{r.reorder_level}</td><td className="bill-num">{r.min_level}</td></tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="Stock levels healthy" description="No active items are below their reorder threshold." />}
          </Card>
          <Card>
            <h3>Near-expiry & expired batches</h3>
            {(["expired", "days_0_30", "days_31_60", "days_61_90"] as const).map((bucket) => {
              const rows = stock.expiry_buckets[bucket];
              if (!rows.length) return null;
              return (
                <div key={bucket} className="page-stack">
                  <h4>{bucket.replaceAll("_", " ").toUpperCase()}</h4>
                  <DataTable>
                    <thead><tr><th>Store</th><th>SKU</th><th>Item</th><th>Batch</th><th>Expiry</th><th className="bill-num">Qty</th></tr></thead>
                    <tbody>
                      {rows.map((b) => (
                        <tr key={`${b.store_code}-${b.batch_no}-${b.sku}`}>
                          <td>{b.store_code}</td><td>{b.sku}</td><td>{b.item_name}</td><td>{b.batch_no}</td><td>{b.expiry_date ?? "—"}</td><td className="bill-num">{b.qty_on_hand} {b.issue_unit}</td>
                        </tr>
                      ))}
                    </tbody>
                  </DataTable>
                </div>
              );
            })}
          </Card>
        </div>
      )}

      {!loading && tab === "hmis" && (
        <div className="page-stack">
          {canConfigure && (
            <div className="portal-form-grid">
              <Card>
                <h2>DHIS2 facility configuration</h2>
                <form className="bill-form" onSubmit={handleSaveConfig}>
                  <label>OrgUnit code<TextInput required value={cfgForm.org_unit_code} onChange={(e) => setCfgForm({ ...cfgForm, org_unit_code: e.target.value })} /></label>
                  <label>OrgUnit name<TextInput value={cfgForm.org_unit_name} onChange={(e) => setCfgForm({ ...cfgForm, org_unit_name: e.target.value })} /></label>
                  <label>DataSet code<TextInput value={cfgForm.data_set_code} onChange={(e) => setCfgForm({ ...cfgForm, data_set_code: e.target.value })} /></label>
                  <Button type="submit">Save DHIS2 config</Button>
                </form>
              </Card>
              <Card>
                <h2>Add indicator mapping</h2>
                <form className="bill-form" onSubmit={handleSaveMapping}>
                  <label>
                    Hospital metric
                    <SelectInput value={mapForm.indicator_key} onChange={(e) => setMapForm({ ...mapForm, indicator_key: e.target.value })}>
                      {(hmisConfig?.available_metrics ?? []).map((m) => (
                        <option key={m.key} value={m.key}>{m.label}</option>
                      ))}
                    </SelectInput>
                  </label>
                  <label>DHIS2 dataElement<TextInput required value={mapForm.data_element_code} onChange={(e) => setMapForm({ ...mapForm, data_element_code: e.target.value })} /></label>
                  <label>CategoryOptionCombo<TextInput value={mapForm.category_option_combo} onChange={(e) => setMapForm({ ...mapForm, category_option_combo: e.target.value })} /></label>
                  <label>Display name<TextInput value={mapForm.display_name} onChange={(e) => setMapForm({ ...mapForm, display_name: e.target.value })} /></label>
                  <Button type="submit">Save mapping</Button>
                </form>
              </Card>
            </div>
          )}

          <Card>
            <h3>Configured HMIS indicator mappings</h3>
            {mappings.length ? (
              <DataTable>
                <thead><tr><th>Metric</th><th>Display name</th><th>dataElement</th><th>categoryOptionCombo</th><th>Active</th></tr></thead>
                <tbody>
                  {mappings.map((m) => (
                    <tr key={m.id}><td>{m.indicator_key}</td><td>{m.display_name}</td><td>{m.data_element_code}</td><td>{m.category_option_combo || "—"}</td><td>{m.is_active ? "Yes" : "No"}</td></tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No indicator mappings" description="Configure DHIS2 dataElement mappings before generating exports." />}
          </Card>

          {canExport && (
            <Card>
              <h2>Generate HMIS / DHIS2 export</h2>
              <form className="bill-form" onSubmit={handleGenerateExport}>
                <label>Period (e.g. 208304)<TextInput required value={exportForm.period} onChange={(e) => setExportForm({ ...exportForm, period: e.target.value })} /></label>
                <label>Period start<TextInput type="date" required value={exportForm.period_start} onChange={(e) => setExportForm({ ...exportForm, period_start: e.target.value })} /></label>
                <label>Period end<TextInput type="date" required value={exportForm.period_end} onChange={(e) => setExportForm({ ...exportForm, period_end: e.target.value })} /></label>
                <Button type="submit">Generate immutable snapshot</Button>
              </form>
            </Card>
          )}

          <Card>
            <h3>Export history</h3>
            {exportsList.length ? (
              <DataTable>
                <thead><tr><th>Export #</th><th>Period</th><th>Range</th><th>OrgUnit</th><th>Generated</th><th>Actions</th></tr></thead>
                <tbody>
                  {exportsList.map((exp) => (
                    <tr key={exp.id}>
                      <td><strong>{exp.export_number}</strong></td>
                      <td>{exp.period}</td>
                      <td>{exp.period_start} → {exp.period_end}</td>
                      <td>{exp.org_unit_code}</td>
                      <td>{formatHospitalDateTime(exp.created_at)}</td>
                      <td>
                        {canExport && (
                          <div className="page-actions">
                            <Button type="button" variant="secondary" onClick={() => triggerDownload(`${exp.export_number.replaceAll("/", "-")}.json`, JSON.stringify(exp.payload_json, null, 2), "application/json")}>JSON</Button>
                            <Button type="button" variant="secondary" onClick={() => triggerDownload(`${exp.export_number.replaceAll("/", "-")}.csv`, hmisExportToCsv(exp), "text/csv")}>CSV</Button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No exports yet" description="Generated DHIS2 dataValueSet snapshots appear here." />}
          </Card>
        </div>
      )}
    </div>
  );
}
