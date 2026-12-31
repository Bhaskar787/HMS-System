import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Badge, Button, EmptyState, PageHeader } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import "../emergency/emergency.css";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import "../ipd/ipd.css";
import { placeText } from "../ipd/presentation";
import { AddForm, Row, Section } from "../ipd/SetupPanel";
import { addUnit, changeUnit, endUnit, fetchPatients, fetchSetup, type IcuPatient, type UnitKind } from "./api";
import "./icu.css";
import { gcsText, hoursText, sofaText, UNIT_KINDS, ventilatorText } from "./presentation";

type Tab = "patients" | "setup";

export default function IcuPage() {
  const { user } = useAuth();
  const tabs = ([["patients", "Patients", "read"], ["setup", "Setup", "configure"]] as [Tab, string, string][]).filter(([, , action]) => hasPermission(user, `icu.${action}`));
  const [tab, setTab] = useState<Tab>(tabs[0]?.[0] ?? "patients");
  return <div className="page-stack">
    <PageHeader eyebrow="Patient care" title="Intensive care" description="Hourly charts for patients in ICU and HDU beds." />
    {tabs.length > 1 && <div className="tabs er-tabs" role="tablist" aria-label="Intensive care sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>{label}</button>)}</div>}
    {tab === "patients" ? <Patients /> : <Setup />}
  </div>;
}

function Patients() {
  const { data, problem, reload } = useLoad(fetchPatients, "Could not load the patients.", true);
  return <div className="er-stack">
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading patients…" />
    {data?.length === 0 && <EmptyState title="No patients in intensive care" description="Patients appear here when they are admitted or moved to a bed in an ICU or HDU ward." />}
    {data && data.length > 0 && <ul className="ipd-rows">{data.map((row) => <Patient key={row.id} row={row} />)}</ul>}
  </div>;
}

function Patient({ row }: { row: IcuPatient }) {
  return <li className="ipd-row">
    <div className="er-who"><strong><Link to={`/icu/${row.id}`}>{row.patient.name}</Link></strong><span>{row.patient.uhid} · {row.number}</span><span>{placeText(row.bed)}</span></div>
    <div className="er-who"><span>{row.last_vitals_at ? `Last vitals ${formatHospitalDateTime(row.last_vitals_at)}` : "No vitals yet"}</span>
      {row.missing_hours > 0 && <span className="er-over">{hoursText(row.missing_hours)} in the last 24</span>}</div>
    <div className="er-who"><span>{row.ventilation ? `${ventilatorText(row.ventilation)} (${formatHospitalDateTime(row.ventilation.at)})` : "No ventilator settings charted"}</span>
      {row.gcs && <span>GCS {gcsText(row.gcs)}</span>}{row.sofa && <span>{sofaText(row.sofa)}</span>}</div>
    <Badge tone="info">{UNIT_KINDS[row.unit_kind]}</Badge>
  </li>;
}

function Setup() {
  const { data, problem, reload } = useLoad(fetchSetup, "Could not load the setup.");
  const { busy, save, error } = useSave();
  const run = async (task: () => Promise<unknown>) => { const done = await save(task); if (done) reload(); return done; };
  if (!data) return <LoadStatus data={data} problem={problem} reload={reload} label="Loading setup…" />;
  const free = data.wards.filter((ward) => !data.units.some((unit) => unit.ward_id === ward.id));
  return <div className="er-stack">{error}<LoadStatus data={data} problem={problem} reload={reload} label="" />
    <Section title="Which wards are intensive care" empty="No ward is marked yet. Hourly charts are kept only for patients in marked wards."
      form={free.length > 0 ? <AddForm action="Mark ward" fields={[]} busy={busy} onAdd={(body) => run(() => addUnit(body.ward_id as string, body.kind as UnitKind))}
        choices={[{ name: "ward_id", label: "Ward", options: free.map((row) => [row.id, row.name]) }, { name: "kind", label: "As", options: [["icu", "Intensive care (ICU)"], ["hdu", "High dependency (HDU)"]] }]} />
        : <p className="field-help">{data.wards.length ? "Every ward is marked." : "Add wards under Inpatients first."}</p>}
      rows={data.units.map((unit) => <Row key={unit.id} name={unit.ward_name} detail={`${UNIT_KINDS[unit.kind]} since ${formatHospitalDateTime(unit.started_at)}`} active>
        <Button type="button" variant="quiet" className="button-sm" disabled={busy} onClick={() => void run(() => changeUnit(unit.id, unit.kind === "icu" ? "hdu" : "icu"))}>Change to {unit.kind === "icu" ? "HDU" : "ICU"}</Button>
        <Button type="button" variant="quiet" className="button-sm" disabled={busy} onClick={() => void run(() => endUnit(unit.id))}>No longer intensive care</Button></Row>)} />
  </div>;
}
