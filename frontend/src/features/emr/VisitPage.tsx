import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { canOpenEmergency, canOpenInpatients, hasPermission, isModuleEnabled } from "../auth/access";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, LoadingState, PageHeader } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { routes } from "../../app/routePaths";
import { ENCOUNTER_STATUS_LABELS, encounterTone, errorText, fetchEncounter, isActive, type Encounter } from "./api";
import DiagnosisPanel from "./DiagnosisPanel";
import HistoryPanel from "./HistoryPanel";
import NotePanel from "./NotePanel";
import PrescriptionPanel from "./PrescriptionPanel";
import VitalsPanel from "./VitalsPanel";
import LaboratoryPanel from "./LaboratoryPanel";
import { getStaffDepartment } from "../../shared/api/client";
import "./emr.css";

/**
 * One visit's record (OPD/EMR): patient banner, then vitals, note, diagnoses and
 * prescription on the left and past visits on the right. Writing tools show only for the
 * visit's own doctor (vitals also for nurses with Nursing switched on); the backend checks
 * every save again.
 */
export default function VisitPage() {
  const { encounterId = "" } = useParams();
  const { user } = useAuth();
  const [encounter, setEncounter] = useState<Encounter | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchEncounter(encounterId)
      .then((data) => { if (!cancelled) { setEncounter(data); setProblem(""); } })
      .catch((error) => { if (!cancelled) setProblem(errorText(error, "Could not open this visit")); });
    return () => { cancelled = true; };
  }, [encounterId]);

  if (problem) return <div className="page-stack"><FeedbackMessage kind="error">{problem}</FeedbackMessage></div>;
  if (!encounter) return <LoadingState label="Opening the visit…" />;

  const doctor = encounter.is_my_visit && hasPermission(user, "emr.write");
  const cancelled = encounter.status === "cancelled";
  const canRecordVitals = isActive(encounter)
    && (hasPermission(user, "emr.write") || (isModuleEnabled(user, "nursing") && hasPermission(user, "nursing.write")));

  return <div className="page-stack emr-page">
    <PageHeader eyebrow="Patient care · Visit record" title={encounter.patient_name}
      description={`${encounter.patient_uhid} · ${encounter.number} · ${encounter.doctor_name} · ${encounter.department_name}`}
      actions={encounter.walk_in_ticket_id && doctor ? <Link className="button button-secondary" to={routes.myQueue}>Back to my queue</Link>
        : encounter.source === "emergency" && canOpenEmergency(user) ? <Link className="button button-secondary" to={routes.emergency}>Back to emergency</Link>
          : encounter.source === "inpatient" && canOpenInpatients(user) ? <Link className="button button-secondary" to={routes.inpatients}>Back to inpatients</Link> : undefined} />

    <div className="emr-banner">
      <Badge tone={encounterTone(encounter.status)}>{ENCOUNTER_STATUS_LABELS[encounter.status]}</Badge>
      <span>Arrived {formatHospitalDateTime(encounter.opened_at)}</span>
      {encounter.closed_at && <span>Completed {formatHospitalDateTime(encounter.closed_at)}</span>}
      <span>{encounter.source === "walk_in" ? "Walk-in" : encounter.source === "appointment" ? "Appointment" : encounter.source === "emergency" ? "Emergency" : encounter.source === "inpatient" ? "Inpatient" : ""}</span>
      {!encounter.is_my_visit && <span className="field-help">You are viewing another doctor's visit (read only).</span>}
    </div>

    {cancelled ? <FeedbackMessage kind="notice">This visit was cancelled; the patient was not seen.</FeedbackMessage>
      : <div className="emr-layout">
        <div className="emr-main">
          <VitalsPanel encounterId={encounter.id} canRecord={canRecordVitals} />
          <NotePanel encounterId={encounter.id} canWrite={doctor} canAddendum={hasPermission(user, "emr.write")} />
          <DiagnosisPanel encounterId={encounter.id} canWrite={doctor} />
          <PrescriptionPanel encounterId={encounter.id} canWrite={doctor && isActive(encounter)} />
          {encounter.is_my_visit && isModuleEnabled(user, "laboratory") && hasPermission(user, "laboratory.clinical_read")
            && isActive(encounter) && (getStaffDepartment() === encounter.department_code
              ? <LaboratoryPanel encounter={encounter} />
              : <FeedbackMessage kind="notice">Select {encounter.department_name} as the operational department to open the laboratory workspace.</FeedbackMessage>)}
        </div>
        <aside className="emr-side">
          <HistoryPanel patientId={encounter.patient_id} currentId={encounter.id} />
        </aside>
      </div>}
  </div>;
}