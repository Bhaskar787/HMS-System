import { useCallback, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { useAuth } from "../auth/AuthProvider";
import { canOpenNursing, hasPermission, isModuleEnabled } from "../auth/access";
import { Badge, Button, Card, PageHeader, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import VitalsPanel from "../emr/VitalsPanel";
import { ageText } from "../emergency/presentation";
import "../emergency/emergency.css";
import "../emr/emr.css";
import { addNursingNote, fetchNursingNotes, vitalsPath } from "../nursing/api";
import FluidsPanel from "../nursing/FluidsPanel";
import MedicinesPanel from "../nursing/MedicinesPanel";
import { patientSexLabel } from "../patients/patientFormatting";
import { CancelAdmission } from "./AdmittedPanel";
import { addRound, fetchAdmission, fetchBoard, fetchRounds, takeOver, transferPatient, type AdmissionDetail } from "./api";
import { BedSelect, LoadStatus, ReasonForm } from "./common";
import { useLoad, useSave } from "./hooks";
import DischargePanel from "./DischargePanel";
import "./ipd.css";
import NotesPanel from "./NotesPanel";
import ParticularsCard from "./ParticularsCard";
import { ADMISSION_STATUS, bedTimeText, OUTCOMES, placeText, SOURCES } from "./presentation";

type Tab = "overview" | "rounds" | "nursing" | "medicines" | "discharge";

/** One admission. Tabs stay loaded once opened, so nothing typed is lost by looking at another. */
export default function AdmissionPage() {
  const { admissionId = "" } = useParams();
  return <Admission key={admissionId} id={admissionId} />;
}

function Admission({ id }: { id: string }) {
  const { user } = useAuth();
  const fetcher = useCallback(() => fetchAdmission(id), [id]);
  const { data, setData, problem, reload } = useLoad(fetcher, "Could not open this admission.");
  const [tab, setTab] = useState<Tab>("overview");
  const [opened, setOpened] = useState<Tab[]>(["overview"]);
  const [now] = useState(() => Date.now());
  const rounds = useCallback(() => fetchRounds(id), [id]);
  const nursingNotes = useCallback(() => fetchNursingNotes(id), [id]);
  const back = <Link className="button button-secondary" to="/inpatients">Back to inpatients</Link>;
  if (!data) return <div className="page-stack"><LoadStatus data={data} problem={problem} reload={reload} label="Opening the admission…" />{problem && <div>{back}</div>}</div>;

  const admitted = data.status === "admitted";
  const canWrite = hasPermission(user, "ipd.write");
  const isDoctor = Boolean(user?.roles.some((role) => role.role === "Doctor" && role.facility === user.facility));
  const nursing = canOpenNursing(user);
  const canNurse = nursing && hasPermission(user, "nursing.write") && data.status !== "cancelled";
  const tabs: [Tab, string][] = [
    ["overview", "Overview"], ["rounds", "Doctor's rounds"],
    ...(nursing ? [["nursing", "Nursing"], ["medicines", "Medicines"]] as [Tab, string][] : []),
    ...(data.status !== "cancelled" ? [["discharge", "Discharge"] as [Tab, string]] : []),
  ];
  const show = (next: Tab) => { setTab(next); if (!opened.includes(next)) setOpened([...opened, next]); };
  const { patient } = data;
  return <div className="page-stack">
    <PageHeader eyebrow="Patient care · Admission" title={patient.name}
      description={`${patient.uhid} · ${data.number} · ${patientSexLabel(patient.sex)}, ${ageText(patient.dob, patient.dob_is_estimated, now)}`}
      actions={<>{back}{data.is_my_patient && data.status !== "cancelled" && isModuleEnabled(user, "emr") && hasPermission(user, "emr.read")
        && <Link className="button button-primary" to={`/visits/${data.encounter_id}`}>Notes, tests and prescriptions</Link>}</>} />
    <div className="er-summary">
      <Badge tone={admitted ? "info" : "neutral"}>{data.discharge ? OUTCOMES[data.discharge.kind] : ADMISSION_STATUS[data.status]}</Badge>
      <span>{placeText(data.bed)}</span><span>{data.doctor_name}{data.is_my_patient && " (you)"}</span><span>Admitted {formatHospitalDateTime(data.admitted_at)}</span>
      {data.cancel_reason && <span>Reason: {data.cancel_reason}</span>}
    </div>
    <div className="tabs er-tabs" role="tablist" aria-label="Admission sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => show(key)}>{label}</button>)}
    </div>
    <div hidden={tab !== "overview"}><Overview data={data} canWrite={canWrite && admitted} isDoctor={isDoctor} onChange={setData} onReload={reload} /></div>
    {opened.includes("rounds") && <div hidden={tab !== "rounds"}><NotesPanel title="Doctor's rounds" withPlan canAdd={canWrite && isDoctor && data.status !== "cancelled"}
      isOpen={admitted} fetcher={rounds} onAdd={(body) => addRound(id, body)} /></div>}
    {opened.includes("nursing") && <div hidden={tab !== "nursing"} className="er-stack">
      <VitalsPanel encounterId={data.encounter_id} canRecord={canNurse && admitted} path={vitalsPath(id)} />
      <FluidsPanel admissionId={id} canRecord={canNurse} isOpen={admitted} />
      <NotesPanel title="Nursing notes" canAdd={canNurse} isOpen={admitted} fetcher={nursingNotes} onAdd={(body) => addNursingNote(id, body)} />
    </div>}
    {opened.includes("medicines") && <div hidden={tab !== "medicines"}><MedicinesPanel admissionId={id} isOpen={admitted} canRecord={canNurse}
      canOrder={canWrite && admitted && data.is_my_patient} canStop={canWrite && admitted && isDoctor} /></div>}
    {opened.includes("discharge") && <div hidden={tab !== "discharge"}><DischargePanel data={data} canWrite={canWrite} onChange={setData} onReload={reload} /></div>}
  </div>;
}

function Overview({ data, canWrite, isDoctor, onChange, onReload }: {
  data: AdmissionDetail; canWrite: boolean; isDoctor: boolean; onChange: (data: AdmissionDetail) => void; onReload: () => void;
}) {
  const { user } = useAuth();
  const canAdmit = hasPermission(user, "ipd.admit");
  return <div className="er-layout">
    <div className="er-stack">
      <Card className="er-stack"><h2>Admission</h2><dl className="er-facts er-facts-row">
        <div><dt>Reason for admission</dt><dd>{data.diagnosis}</dd></div>
        <div><dt>Department</dt><dd>{data.department_name}</dd></div>
        <div><dt>Came</dt><dd>{SOURCES[data.source]}</dd></div>
        {data.bed_time.length > 0 && <div><dt>Bed time {data.status === "admitted" ? "so far" : "charged"}</dt><dd>{bedTimeText(data.bed_time, data.bed_time_unit)}</dd></div>}
      </dl></Card>
      <ParticularsCard admissionId={data.id} canEdit={canAdmit && data.status !== "cancelled"} />
      {canAdmit && data.status === "admitted" && <CancelAdmission admission={data} onDone={onReload} />}
    </div>
    <div className="er-stack">
      <BedCard key={data.bed.id} data={data} canWrite={canWrite} onChange={onChange} />
      <DoctorCard key={data.doctor_id} data={data} canTake={canWrite && isDoctor && !data.is_my_patient} onChange={onChange} />
    </div>
  </div>;
}

type CardProps = { data: AdmissionDetail; onChange: (data: AdmissionDetail) => void };

function BedCard({ data, canWrite, onChange }: CardProps & { canWrite: boolean }) {
  const [moving, setMoving] = useState(false);
  return <Card className="er-stack"><h2>Bed</h2>
    <p>{placeText(data.bed)} ({data.bed_class})</p>
    {canWrite && !moving && <div><Button type="button" variant="secondary" onClick={() => setMoving(true)}>Transfer to another bed</Button></div>}
    {moving && <TransferForm data={data} onChange={onChange} onClose={() => setMoving(false)} />}
    <ul className="er-history">{[...data.bed_history].reverse().map((row) => <li key={row.id}>{row.ward}, room {row.room}, bed {row.bed} ({row.bed_class})
      {row.reason && <span>{row.reason}</span>}<span className="field-help">{formatHospitalDateTime(row.started_at)}{row.ended_at ? ` to ${formatHospitalDateTime(row.ended_at)}` : ", now"}</span></li>)}</ul>
  </Card>;
}

function TransferForm({ data, onChange, onClose }: CardProps & { onClose: () => void }) {
  const { data: beds, problem, reload } = useLoad(fetchBoard, "Could not load the beds.");
  const [bed, setBed] = useState("");
  const [reason, setReason] = useState("");
  const { busy, save, error } = useSave();
  if (!beds) return <LoadStatus data={beds} problem={problem} reload={reload} label="Loading beds…" />;
  return <form className="er-stack" onSubmit={(event) => {
    event.preventDefault();
    void save(async () => onChange(await transferPatient(data.id, bed, reason))).then((done) => { if (done) toast.success("Patient moved. The old bed needs cleaning."); else reload(); });
  }}>
    <div className="er-inline-form"><BedSelect label="Move to" beds={beds} patientId={data.patient.id} value={bed} onChange={setBed} />
      <label>Reason<TextInput required maxLength={300} value={reason} onChange={(event) => setReason(event.target.value)} /></label></div>
    {error}
    <div className="ipd-actions"><Button type="submit" disabled={busy}>Move patient</Button><Button type="button" variant="quiet" onClick={onClose}>Close</Button></div>
  </form>;
}

function DoctorCard({ data, canTake, onChange }: CardProps & { canTake: boolean }) {
  const { busy, save, error } = useSave();
  return <Card className="er-stack"><h2>Treating doctor</h2>
    <p>{data.doctor_name}{data.is_my_patient && " (you)"}</p>
    {canTake && <ReasonForm label="Reason for taking over" action="Take over this patient" busy={busy} onSubmit={(reason) => void save(async () => onChange(await takeOver(data.id, reason)))} />}
    {error}
    <ul className="er-history">{data.doctor_history.map((row) => <li key={row.id}>{row.doctor_name}{row.reason && <span>{row.reason}</span>}<span className="field-help">{formatHospitalDateTime(row.at)}</span></li>)}</ul>
  </Card>;
}
