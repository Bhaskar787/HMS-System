import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Badge, Button, EmptyState, PageHeader, SelectInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import "../emergency/emergency.css";
import { LoadStatus } from "../ipd/common";
import { useLoad } from "../ipd/hooks";
import "../ipd/ipd.css";
import { fetchWorklist } from "./api";
import HandoversPanel from "./HandoversPanel";
import MedicinesPanel from "./MedicinesPanel";
import { sumOfDoses } from "./presentation";

/** The ward at a glance: who is in which bed, which doses wait, and the shift handovers. */
export default function NursingPage() {
  const { user } = useAuth();
  const [tab, setTab] = useState<"patients" | "handovers">("patients");
  const [ward, setWard] = useState("");
  const [open, setOpen] = useState("");
  const fetcher = useCallback(() => fetchWorklist(ward), [ward]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load the ward.", true);
  const reads = hasPermission(user, "ipd.read");
  return <div className="page-stack">
    <PageHeader eyebrow="Patient care" title="Nursing" description="Admitted patients by bed, doses waiting and shift handover." />
    <div className="tabs er-tabs" role="tablist" aria-label="Nursing sections">
      {([["patients", "Patients"], ["handovers", "Shift handover"]] as const).map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key}
        className={tab === key ? "on" : ""} onClick={() => setTab(key)}>{label}</button>)}
    </div>
    {data && <div className="ipd-bar">
      <dl className="er-counts"><div><dt>Patients</dt><dd>{data.patients.length}</dd></div><div><dt>Doses waiting</dt><dd>{sumOfDoses(data.patients)}</dd></div></dl>
      <label>Ward<SelectInput value={ward} onChange={(event) => setWard(event.target.value)}><option value="">All wards</option>
        {data.wards.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label></div>}
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading the ward…" />
    {tab === "handovers" && data && <HandoversPanel ward={ward} wards={data.wards} patients={data.patients} />}
    {tab === "patients" && data && (data.patients.length === 0 ? <EmptyState title="No admitted patients" description="Patients appear here as soon as they are admitted to a bed." />
      : <ul className="ipd-rows">{data.patients.map((row) => <li key={row.id} className="ipd-row">
        <div className="er-who"><strong>{reads ? <Link to={`/inpatients/${row.id}`}>{row.patient.name}</Link> : row.patient.name}</strong><span>{row.number} · {row.patient.uhid}</span></div>
        <div className="er-who"><span>{row.bed.ward}, room {row.bed.room}, bed {row.bed.code}</span><span>{row.doctor_name}</span></div>
        <div className="er-who"><span>{row.last_vitals_at ? `Vitals ${formatHospitalDateTime(row.last_vitals_at)}` : "No vitals yet"}</span></div>
        <span className="ipd-actions">{row.doses_due > 0 ? <Badge tone="warning">{row.doses_due} dose{row.doses_due === 1 ? "" : "s"} waiting</Badge> : <Badge tone="success">No doses waiting</Badge>}
          <Button type="button" variant="secondary" className="button-sm" aria-expanded={open === row.id} onClick={() => setOpen(open === row.id ? "" : row.id)}>{open === row.id ? "Close" : "Medicines"}</Button></span>
        {open === row.id && <div className="er-stack"><MedicinesPanel admissionId={row.id} isOpen canRecord={hasPermission(user, "nursing.write")} canOrder={false} canStop={false} /></div>}
      </li>)}</ul>)}
  </div>;
}
