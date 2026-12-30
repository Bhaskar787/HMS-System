import "./pharmacy.css";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Badge, Button, Card, DataTable, EmptyState, LoadingState, PageHeader } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { fetchExpiryAlerts, fetchPrescriptions, type ExpiryAlert, type PrescriptionSummary } from "./api";
import AllergiesTab from "./AllergiesTab";
import { amount, errorText } from "./helpers";
import PrescriptionPanel from "./PrescriptionPanel";
import SafetyRulesTab from "./SafetyRulesTab";
import { Messages, PatientLine } from "./shared";
import { STATE_LABELS, STATE_TONES } from "./states";

type Tab = "dispense" | "expiry" | "allergies" | "rules";

export default function PharmacyWorkspacePage() {
  const { user } = useAuth();
  const tabs = ([
    ["dispense", "Prescriptions", "pharmacy.write"], ["allergies", "Patient allergies", "pharmacy.record_allergy"],
    ["expiry", "Expiry alerts", "pharmacy.read"], ["rules", "Safety rules", "pharmacy.read"],
  ] as const).filter(([, , permission]) => hasPermission(user, permission));
  const [tab, setTab] = useState<Tab>(tabs[0]?.[0] ?? "expiry");
  return <div className="page-stack pharmacy-page">
    <PageHeader eyebrow="PHARMACY & SUPPLY" title="Pharmacy" description="Dispense prescriptions, take returns and watch expiry dates." />
    <div className="tabs" role="tablist" aria-label="Pharmacy sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>{label}</button>)}
    </div>
    {tab === "dispense" && <DispenseTab />}
    {tab === "allergies" && <AllergiesTab />}
    {tab === "expiry" && <ExpiryTab />}
    {tab === "rules" && <SafetyRulesTab />}
  </div>;
}

function DispenseTab() {
  const [filters, setFilters] = useState({ uhid: "", state: "outstanding", days: "7" });
  const [scan, setScan] = useState("");
  const [rows, setRows] = useState<PrescriptionSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<number | null>(null);

  const load = useCallback(() => {
    let active = true;
    fetchPrescriptions(filters).then((next) => { if (active) { setRows(next); setError(null); } })
      .catch((reason) => { if (active) { setError(errorText(reason)); setRows([]); } });
    return () => { active = false; };
  }, [filters]);
  useEffect(load, [load]);

  if (selected !== null) return <PrescriptionPanel id={selected} onBack={() => { setSelected(null); load(); }} />;
  return <>
    <Card>
      <form className="form-grid" onSubmit={(event: FormEvent) => { event.preventDefault(); setRows(null); setFilters({ ...filters, uhid: scan.trim() }); }}>
        <label>Scan the patient's QR code or type the UHID<input autoFocus value={scan} placeholder="A01-0000012-3" onChange={(event) => setScan(event.target.value)} /></label>
        <label>Show<select value={filters.state} onChange={(event) => { setRows(null); setFilters({ ...filters, state: event.target.value }); }}><option value="outstanding">Still to dispense</option><option value="all">All, including finished and cancelled</option></select></label>
        <label>Without a UHID, go back<select value={filters.days} onChange={(event) => { setRows(null); setFilters({ ...filters, days: event.target.value }); }}><option value="1">1 day</option><option value="7">7 days</option><option value="30">30 days</option></select></label>
        <div className="rx-actions"><Button type="submit">Find</Button>{filters.uhid && <Button type="button" variant="secondary" onClick={() => { setScan(""); setRows(null); setFilters({ ...filters, uhid: "" }); }}>Show everyone</Button>}</div>
      </form>
    </Card>
    <Messages error={error} />
    <Card>
      <h2>{filters.uhid ? `Prescriptions for ${filters.uhid.toUpperCase()}` : "Prescriptions"}</h2>
      {rows === null ? <LoadingState label="Loading prescriptions…" /> : !rows.length ? !error && <EmptyState title="No prescriptions" description="Nothing matches. Check the UHID, or show finished prescriptions too." /> :
        <DataTable className="rx-cards">
          <thead><tr><th>Patient</th><th>Medicines</th><th>Prescribed</th><th>Status</th><th><span className="sr-only">Open</span></th></tr></thead>
          <tbody>{rows.map((row) => <tr key={row.id}>
            <td data-label="Patient"><PatientLine patient={row.patient} /></td>
            <td data-label="Medicines">{row.medicines.join(", ")}{row.has_controlled && <small>Includes a controlled drug</small>}</td>
            <td data-label="Prescribed">{formatHospitalDateTime(row.issued_at)}<small>{row.prescriber}</small></td>
            <td data-label="Status"><Badge tone={STATE_TONES[row.state]}>{STATE_LABELS[row.state]}</Badge></td>
            <td><Button type="button" variant="secondary" aria-label={`Open prescription of ${row.patient.name}`} onClick={() => setSelected(row.id)}>Open</Button></td>
          </tr>)}</tbody>
        </DataTable>}
      {rows?.length === 100 && <p className="hint" role="status">Only the newest 100 are shown. Scan the UHID to find an older one.</p>}
    </Card>
  </>;
}

const BUCKETS = [["expired", "Expired: remove from the shelf"], ["30", "Within 30 days"], ["60", "31 to 60 days"], ["90", "61 to 90 days"]] as const;

function ExpiryTab() {
  const [rows, setRows] = useState<ExpiryAlert[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    fetchExpiryAlerts().then((next) => { if (active) setRows(next); }).catch((reason) => { if (active) setError(errorText(reason)); });
    return () => { active = false; };
  }, []);
  if (error) return <Messages error={error} />;
  if (!rows) return <Card><LoadingState label="Loading expiry dates…" /></Card>;
  if (!rows.length) return <Card><EmptyState title="Nothing expires in the next 90 days" description="This covers batches in your pharmacy stores that have an expiry date." /></Card>;
  return <>{BUCKETS.map(([bucket, title]) => {
    const group = rows.filter((row) => row.bucket === bucket);
    return group.length > 0 && <Card key={bucket}>
      <h2>{title} ({group.length})</h2>
      <DataTable className="rx-cards">
        <thead><tr><th>Medicine</th><th>Batch</th><th>Store</th><th>Expiry</th><th>Quantity</th></tr></thead>
        <tbody>{group.map((row) => <tr key={`${row.store_code}-${row.batch_id}`}>
          <td data-label="Medicine"><strong>{row.item_name}</strong><small>{row.sku}</small></td><td data-label="Batch">{row.batch_no}</td><td data-label="Store">{row.store_code}</td>
          <td data-label="Expiry">{row.expiry_date}<small>{row.days_left < 0 ? `${-row.days_left} days ago` : `${row.days_left} days left`}</small></td><td data-label="Quantity">{amount(row.qty_on_hand)} {row.issue_unit}</td>
        </tr>)}</tbody>
      </DataTable>
    </Card>;
  })}</>;
}
