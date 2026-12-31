import { useCallback, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Badge, PageHeader } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { ageText } from "../emergency/presentation";
import "../emergency/emergency.css";
import { LoadStatus } from "../ipd/common";
import { useLoad } from "../ipd/hooks";
import "../ipd/ipd.css";
import { placeText } from "../ipd/presentation";
import { patientSexLabel } from "../patients/patientFormatting";
import { fetchOperation, type OperationDetail } from "./api";
import ChecklistPanel from "./ChecklistPanel";
import ImplantsPanel from "./ImplantsPanel";
import NotePanel from "./NotePanel";
import OverviewPanel from "./OverviewPanel";
import { isWaiting, SIDES, STATUS, statusTone } from "./presentation";
import RecordPanel from "./RecordPanel";
import ReturnPanel from "./ReturnPanel";
import "./theatre.css";

type Tab = "overview" | "checklist" | "anaesthesia" | "note" | "implants" | "recovery";
export type PanelProps = { data: OperationDetail; onChange: (data: OperationDetail) => void };

/** One operation. Tabs stay loaded once opened, so nothing typed is lost by looking at another. */
export default function OperationPage() {
  const { operationId = "" } = useParams();
  return <OperationView key={operationId} id={operationId} />;
}

function OperationView({ id }: { id: string }) {
  const { user } = useAuth();
  const fetcher = useCallback(() => fetchOperation(id), [id]);
  const { data, setData, problem, reload } = useLoad(fetcher, "Could not open this operation.", true);
  const [tab, setTab] = useState<Tab>("overview");
  const [opened, setOpened] = useState<Tab[]>(["overview"]);
  const [now] = useState(() => Date.now());
  const back = <Link className="button button-secondary" to="/theatre">Back to the operation list</Link>;
  if (!data) return <div className="page-stack"><LoadStatus data={data} problem={problem} reload={reload} label="Opening the operation…" />{problem && <div>{back}</div>}</div>;

  const isDoctor = Boolean(user?.roles.some((role) => role.role === "Doctor" && role.facility === user.facility));
  const canRecord = hasPermission(user, "ot.record");
  const waiting = isWaiting(data.status);
  const reached = data.entered_at !== null && data.status !== "cancelled";
  const tabs: [Tab, string][] = [
    ["overview", "Overview"], ["checklist", "Safety checklists"], ["anaesthesia", "Anaesthesia"],
    ...(reached ? [["note", "Operation note"], ["implants", "Implants"], ["recovery", "Recovery and return"]] as [Tab, string][] : []),
  ];
  const show = (next: Tab) => { setTab(next); if (!opened.includes(next)) setOpened([...opened, next]); };
  const panel = { data, onChange: setData };
  const { patient } = data;
  return <div className="page-stack">
    <PageHeader eyebrow="Patient care · Operation" title={patient.name}
      description={`${patient.uhid} · ${data.number} · ${patientSexLabel(patient.sex)}, ${ageText(patient.dob, patient.dob_is_estimated, now)}`} actions={back} />
    <LoadStatus data={data} problem={problem} reload={reload} label="" />
    <div className="er-summary">
      <Badge tone={statusTone(data.status)}>{STATUS[data.status]}</Badge>{data.urgency === "emergency" && <Badge tone="warning">Emergency</Badge>}
      <strong>{data.procedure}{data.side !== "none" && `, ${SIDES[data.side].toLowerCase()}`}</strong><span>{data.theatre}</span>
      {data.starts_at && data.ends_at && <span>{formatHospitalDateTime(data.starts_at)} to {formatHospitalTime(data.ends_at)}</span>}
      <span>{data.bed ? placeText(data.bed) : "Not admitted"}</span>
      {data.cancel_reason && <span>Cancelled: {data.cancel_reason}</span>}
    </div>
    <div className="tabs er-tabs" role="tablist" aria-label="Operation sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => show(key)}>{label}</button>)}
    </div>
    <div hidden={tab !== "overview"}><OverviewPanel {...panel} canBook={hasPermission(user, "ot.book")} canRecord={canRecord} isDoctor={isDoctor} canWrite={isDoctor && hasPermission(user, "ot.write")} /></div>
    {opened.includes("checklist") && <div hidden={tab !== "checklist"}><ChecklistPanel {...panel} canRecord={canRecord} isDoctor={isDoctor} /></div>}
    {opened.includes("anaesthesia") && <div hidden={tab !== "anaesthesia"}><RecordPanel {...panel} record="anaesthesia" title="Anaesthesia record"
      kinds={waiting ? ["assessment"] : ["readings", "drug", "fluid", "event"]} canAdd={isDoctor && hasPermission(user, "ot.write") && data.status !== "cancelled"}
      isOpen={data.status !== "completed"} /></div>}
    {opened.includes("note") && <div hidden={tab !== "note"}><NotePanel id={id} status={data.status} isSurgeon={data.is_surgeon} surgeon={data.surgeon_name} onSigned={reload} /></div>}
    {opened.includes("implants") && <div hidden={tab !== "implants"}><ImplantsPanel {...panel} canRecord={canRecord && data.status !== "signed_in"} /></div>}
    {opened.includes("recovery") && <div hidden={tab !== "recovery"} className="er-stack"><ReturnPanel {...panel} canRecord={canRecord} />
      {data.left_at && <RecordPanel {...panel} record="recovery" title="Recovery record" kinds={["readings", "drug", "fluid", "event"]} canAdd={canRecord} isOpen={data.status === "recovery"} />}</div>}
  </div>;
}
