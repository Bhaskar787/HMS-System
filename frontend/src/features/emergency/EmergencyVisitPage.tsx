import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../auth/access";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, LoadingState, PageHeader, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { errorText } from "../emr/api";
import VitalsPanel from "../emr/VitalsPanel";
import "../emr/emr.css";
import { patientSexLabel } from "../patients/patientFormatting";
import { assignBed, fetchBeds, fetchVisit, releaseBed, takePatient, triageVisit, vitalsPath, type Bed, type VisitDetail } from "./api";
import CancelVisit from "./CancelVisit";
import MedicoLegalPanel from "./MedicoLegalPanel";
import OutcomePanel from "./OutcomePanel";
import { ageText, ARRIVAL_MODES, levelLabel, LEVELS, waitState } from "./presentation";
import "./emergency.css";

/** One emergency visit: triage, doctor, bed, vitals, outcome and (if permitted) the medico-legal record. */
export default function EmergencyVisitPage() {
  const { visitId = "" } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [visit, setVisit] = useState<VisitDetail | null>(null);
  const [now, setNow] = useState(0);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let active = true;
    fetchVisit(visitId).then((data) => { if (active) { setVisit(data); setNow(Date.now()); setProblem(""); } })
      .catch((reason) => { if (active) setProblem(errorText(reason, "Could not open this visit.")); });
    const tick = window.setInterval(() => setNow(Date.now()), 10_000);
    return () => { active = false; window.clearInterval(tick); };
  }, [visitId]);

  const back = <Link className="button button-secondary" to="/emergency">Back to the board</Link>;
  if (problem) return <div className="page-stack"><FeedbackMessage kind="error">{problem}</FeedbackMessage><div>{back}</div></div>;
  if (!visit) return <LoadingState label="Opening the visit…" />;

  const open = visit.status === "open";
  const canWrite = open && hasPermission(user, "emergency.write");
  const isDoctor = Boolean(user?.roles.some((role) => role.role === "Doctor" && role.facility === user.facility));
  const wait = waitState(visit, now);
  const { patient } = visit;
  return <div className="page-stack">
    <PageHeader eyebrow="Patient care · Emergency visit" title={patient.name}
      description={`${patient.uhid} · ${visit.number} · ${patientSexLabel(patient.sex)}, ${ageText(patient.dob, patient.dob_is_estimated, now)}`}
      actions={<>{back}{visit.is_my_patient && isModuleEnabled(user, "emr") && hasPermission(user, "emr.read")
        && <Link className="button button-primary" to={`/visits/${visit.encounter_id}`}>Notes and prescriptions</Link>}</>} />

    <div className="er-summary">
      <span className={`er-level er-level-${visit.level ?? 0}`}>{levelLabel(visit.level)}</span>
      <span>{open ? wait.seen ? `Seen after ${wait.waiting}` : `Waiting ${wait.waiting}` : visit.status === "cancelled" ? `Registered by mistake: ${visit.cancel_reason}` : "Visit closed"}</span>
      {wait.target && <span className={wait.breached ? "er-over" : ""}>{wait.target}</span>}
      {visit.is_unknown && <Badge tone="warning">Unidentified</Badge>}
    </div>
    {visit.is_unknown && <FeedbackMessage kind="notice">This patient is not identified yet. When they are, an authorized registrar corrects the name and
      date of birth on the <Link to={`/patients/${patient.id}`}>patient record</Link>; if the person was already registered, the two records are then merged.</FeedbackMessage>}

    <Card className="er-stack"><h2>Arrival</h2><dl className="er-facts er-facts-row">
      <div><dt>Why they came</dt><dd>{visit.complaint}</dd></div>
      <div><dt>Arrived</dt><dd>{formatHospitalDateTime(visit.arrived_at)}, {ARRIVAL_MODES[visit.arrival_mode].toLowerCase()}</dd></div>
      {visit.brought_by && <div><dt>Brought by</dt><dd>{visit.brought_by}</dd></div>}
      {visit.identifying_marks && <div><dt>Clothing, marks, belongings</dt><dd>{visit.identifying_marks}</dd></div>}
    </dl></Card>

    <div className="er-layout">
      <div className="er-stack">
        <VitalsPanel encounterId={visit.encounter_id} canRecord={canWrite} path={vitalsPath(visit.id)} />
        <OutcomePanel visit={visit} canWrite={canWrite} onClosed={(data) => { setVisit(data); toast.success("Visit closed."); }} />
        {hasPermission(user, "emergency.mlc_read") && <MedicoLegalPanel key={visit.id} visitId={visit.id} canWrite={hasPermission(user, "emergency.mlc_write")} />}
      </div>
      <div className="er-stack">
        <TriageCard key={`triage-${visit.triage_history.length}`} visit={visit} canWrite={canWrite} onChange={setVisit} />
        <DoctorCard key={`doctor-${visit.doctor_id}`} visit={visit} canTake={canWrite && isDoctor} onChange={setVisit} />
        <BedCard visit={visit} canWrite={canWrite} onChange={setVisit} />
        {open && visit.level === null && !visit.doctor_id && !visit.bed && hasPermission(user, "emergency.register")
          && <CancelVisit visitId={visit.id} onCancelled={() => { toast.success("Visit cancelled."); void navigate("/emergency"); }} />}
      </div>
    </div>
  </div>;
}

type CardProps = { visit: VisitDetail; onChange: (visit: VisitDetail) => void };

/** Run one save, keeping its error next to the form that caused it. */
function useSave(onChange: (visit: VisitDetail) => void) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  async function save(task: () => Promise<VisitDetail>) {
    setBusy(true); setProblem("");
    try { onChange(await task()); } catch (reason) { setProblem(errorText(reason, "Could not save.")); }
    finally { setBusy(false); }
  }
  return { busy, save, error: problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage> };
}

function TriageCard({ visit, canWrite, onChange }: CardProps & { canWrite: boolean }) {
  const [level, setLevel] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const { busy, save, error } = useSave(onChange);
  const again = visit.level !== null;
  return <Card className="er-stack">
    <h2>Triage</h2>
    {canWrite && <form className="er-stack" onSubmit={(event: FormEvent) => { event.preventDefault(); if (level) void save(() => triageVisit(visit.id, { level, note })); }}>
      <fieldset className="er-levels"><legend>{again ? "Triage again" : "Choose the ESI level"}</legend>
        {LEVELS.map((item) => <label key={item.level} className={`er-level-${item.level}`}>
          <input type="radio" name="er-level" required checked={level === item.level} onChange={() => setLevel(item.level)} />
          <span>{item.level}</span>{item.name}</label>)}
      </fieldset>
      <label className="er-field">{again ? "Reason for the change" : "Note (optional)"}<TextInput required={again} maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} /></label>
      {error}
      <div><Button type="submit" disabled={busy || !level}>{busy ? "Saving…" : "Save triage"}</Button></div>
    </form>}
    {visit.triage_history.length === 0 ? <p className="field-help">Not triaged yet.</p> : <ul className="er-history">{visit.triage_history.map((row) => <li key={row.id}>
      <strong>{levelLabel(row.level)}</strong>{row.note && <span>{row.note}</span>}
      <span className="field-help">{row.recorded_by_name}, {formatHospitalDateTime(row.assessed_at)}</span></li>)}</ul>}
  </Card>;
}

function DoctorCard({ visit, canTake, onChange }: CardProps & { canTake: boolean }) {
  const [reason, setReason] = useState("");
  const { busy, save, error } = useSave(onChange);
  const takeover = visit.doctor_id !== null;
  return <Card className="er-stack">
    <h2>Treating doctor</h2>
    <p>{visit.doctor_name || "No doctor yet"}{visit.is_my_patient && " (you)"}</p>
    {canTake && !visit.is_my_patient && <form className="er-stack" onSubmit={(event) => { event.preventDefault(); void save(() => takePatient(visit.id, reason)); }}>
      {takeover && <label className="er-field">Reason for taking over<TextInput required maxLength={300} value={reason} onChange={(event) => setReason(event.target.value)} /></label>}
      {error}
      <div><Button type="submit" disabled={busy} variant={takeover ? "secondary" : "primary"}>{takeover ? "Take over this patient" : "Take this patient"}</Button></div>
    </form>}
    {visit.doctor_history.length > 1 && <ul className="er-history">{visit.doctor_history.map((row) => <li key={row.id}>{row.doctor_name}
      {row.reason && <span>{row.reason}</span>}<span className="field-help">{formatHospitalDateTime(row.assigned_at)}</span></li>)}</ul>}
  </Card>;
}

function BedCard({ visit, canWrite, onChange }: CardProps & { canWrite: boolean }) {
  const [beds, setBeds] = useState<Bed[] | null>(null);
  const [chosen, setChosen] = useState("");
  const { busy, save, error } = useSave(onChange);
  const bedId = visit.bed?.id;
  useEffect(() => {
    if (!canWrite) return;
    let active = true;
    fetchBeds().then((rows) => { if (active) setBeds(rows); }).catch(() => { if (active) setBeds([]); });
    return () => { active = false; };
  }, [canWrite, bedId, busy]);
  const free = beds?.filter((bed) => bed.is_active && !bed.occupied) ?? [];
  return <Card className="er-stack">
    <h2>Observation bed</h2>
    <p>{visit.bed ? `Bed ${visit.bed.code}, since ${formatHospitalDateTime(visit.bed.since)}` : "Not on a bed"}</p>
    {error}
    {canWrite && beds && <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); void save(() => assignBed(visit.id, chosen)).then(() => setChosen("")); }}>
      <label>{visit.bed ? "Move to" : "Free beds"}<SelectInput required value={chosen} disabled={free.length === 0} onChange={(event) => setChosen(event.target.value)}>
        <option value="">{free.length ? "Choose a bed" : "No free bed"}</option>
        {free.map((bed) => <option key={bed.id} value={bed.id}>{bed.code}{bed.name && ` · ${bed.name}`}</option>)}</SelectInput></label>
      <Button type="submit" variant="secondary" disabled={busy || !chosen}>{visit.bed ? "Move" : "Assign"}</Button>
      {visit.bed && <Button type="button" variant="quiet" disabled={busy} onClick={() => void save(() => releaseBed(visit.id))}>Free this bed</Button>}
    </form>}
  </Card>;
}
