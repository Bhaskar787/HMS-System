import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, Card, ConfirmDialog, DataTable, LoadingState, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { errorText } from "../emr/api";
import { cancelAdmissionRequest, fetchAdmissionRequests, fetchClosedVisits, type AdmissionRequest, type VisitRow } from "./api";
import { levelLabel } from "./presentation";

/** Patients who have left the ER: admission requests still waiting, and past visits. */
export default function ClosedPanel({ canCancel }: { canCancel: boolean }) {
  const [visits, setVisits] = useState<VisitRow[] | null>(null);
  const [requests, setRequests] = useState<AdmissionRequest[] | null>(null);
  const [search, setSearch] = useState("");
  const [applied, setApplied] = useState("");
  const [cancelling, setCancelling] = useState<AdmissionRequest | null>(null);
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([fetchClosedVisits(applied), fetchAdmissionRequests()])
      .then(([rows, waiting]) => { if (active) { setVisits(rows); setRequests(waiting); setProblem(""); } })
      .catch((failure) => { if (active) setProblem(errorText(failure, "Could not load past visits.")); });
    return () => { active = false; };
  }, [applied]);

  async function cancel() {
    if (!cancelling) return;
    try {
      await cancelAdmissionRequest(cancelling.id, reason);
      setRequests(await fetchAdmissionRequests());
      toast.success("Admission request cancelled.");
    } catch (failure) { toast.error(errorText(failure, "Could not cancel the request.")); }
    setCancelling(null); setReason("");
  }

  if (!visits || !requests) return problem ? <FeedbackMessage kind="error">{problem}</FeedbackMessage> : <LoadingState label="Loading past visits…" />;
  return <div className="er-stack">
    {problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage>}
    <Card className="er-stack">
      <h2>Waiting for admission</h2>
      {requests.length === 0 ? <p className="field-help">No admission requests are waiting.</p> : <ul className="er-results">{requests.map((row) => <li key={row.id}>
        <span><Link to={`/emergency/visits/${row.visit_id}`}><strong>{row.patient_name}</strong></Link> {row.visit_number} · to {row.department_name} · {row.requested_by_name}, {formatHospitalDateTime(row.requested_at)}</span>
        {canCancel && <Button type="button" variant="quiet" className="button-sm" onClick={() => setCancelling(row)}>Cancel request</Button>}
      </li>)}</ul>}
    </Card>
    <Card className="er-stack">
      <h2>Past visits</h2>
      <form className="er-search" onSubmit={(event) => { event.preventDefault(); setApplied(search.trim()); }}>
        <label>Find by visit number, UHID or name<TextInput maxLength={40} value={search} onChange={(event) => setSearch(event.target.value)} /></label>
        <Button type="submit" variant="secondary">Search</Button>
      </form>
      <DataTable><thead><tr><th>Visit</th><th>Patient</th><th>Triage</th><th>Arrived</th><th>Closed</th></tr></thead>
        <tbody>{visits.length === 0 ? <tr><td colSpan={5} className="empty">{applied ? "No past visit matches." : "No visits have been closed yet."}</td></tr>
          : visits.map((visit) => <tr key={visit.id}><td><Link to={`/emergency/visits/${visit.id}`}>{visit.number}</Link></td>
            <td>{visit.patient.name}</td><td>{levelLabel(visit.level)}</td><td>{formatHospitalDateTime(visit.arrived_at)}</td>
            <td>{visit.closed_at && formatHospitalDateTime(visit.closed_at)}</td></tr>)}</tbody></DataTable>
      {visits.length === 100 && <p className="field-help">Showing the newest 100. Search to find older visits.</p>}
    </Card>
    <ConfirmDialog open={Boolean(cancelling)} title="Cancel this admission request?" description="The reason is kept with the request."
      confirmLabel="Cancel request" confirmDisabled={!reason.trim()} onConfirm={() => void cancel()} onCancel={() => { setCancelling(null); setReason(""); }}>
      <label className="er-field">Reason<TextInput maxLength={300} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
    </ConfirmDialog>
  </div>;
}
