import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { routes } from "../../app/routePaths";
import { ENCOUNTER_STATUS_LABELS, encounterTone, errorText, fetchHistory, type HistoryVisit } from "./api";

/**
 * The patient's past visits, newest first: complaint, diagnoses, last vitals
 * and medicines at a glance. The visit open on screen is marked "This visit".
 */
export default function HistoryPanel({ patientId, currentId }: { patientId: string; currentId: number }) {
  const [visits, setVisits] = useState<HistoryVisit[]>([]);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchHistory(patientId)
      .then((rows) => { if (!cancelled) { setVisits(rows); setMore(rows.length === 10); } })
      .catch((error) => { if (!cancelled) setProblem(errorText(error, "Could not load past visits")); });
    return () => { cancelled = true; };
  }, [patientId]);

  async function loadMore() {
    const last = visits[visits.length - 1];
    if (!last) return;
    setBusy(true);
    try {
      const rows = await fetchHistory(patientId, last.id);
      setVisits([...visits, ...rows]);
      setMore(rows.length === 10);
    } catch (error) {
      setProblem(errorText(error, "Could not load older visits"));
    } finally {
      setBusy(false);
    }
  }

  return <section className="card emr-panel emr-history" aria-labelledby="history-heading">
    <div className="emr-panel-heading"><h2 id="history-heading">Past visits</h2></div>
    {problem && <p className="error" role="alert">{problem}</p>}
    {!problem && visits.length === 0 && <p className="field-help">No earlier visits at this hospital.</p>}
    <ol className="emr-history-list">{visits.map((visit) => {
      const vitals = visit.latest_vitals;
      return <li key={visit.id} className={visit.id === currentId ? "emr-current" : ""}>
        <div className="emr-history-head">
          {visit.id === currentId ? <strong>{visit.number}</strong>
            : <Link to={routes.visit.replace(":encounterId", String(visit.id))}><strong>{visit.number}</strong></Link>}
          <Badge tone={encounterTone(visit.status)}>{visit.id === currentId ? "This visit" : ENCOUNTER_STATUS_LABELS[visit.status]}</Badge>
        </div>
        <p className="field-help">{formatHospitalDateTime(visit.opened_at)} · {visit.doctor_name} · {visit.department_name}</p>
        {visit.chief_complaint && <p><span className="emr-label">Complaint</span> {visit.chief_complaint}</p>}
        {visit.diagnoses.length > 0 && <p><span className="emr-label">Diagnosis</span> {visit.diagnoses.map((d) =>
          `${d.code ? `${d.code} ${d.title}` : ""}${d.code && d.text ? " · " : ""}${d.text}${d.is_primary ? " (primary)" : ""}`).join("; ")}</p>}
        {vitals && <p><span className="emr-label">Vitals</span> {[
          vitals.bp_systolic !== null ? `BP ${vitals.bp_systolic}/${vitals.bp_diastolic}` : "",
          vitals.pulse !== null ? `Pulse ${vitals.pulse}` : "",
          vitals.temperature_c !== null ? `Temp ${vitals.temperature_c} °C` : "",
          vitals.spo2 !== null ? `SpO2 ${vitals.spo2}%` : "",
          vitals.weight_kg !== null ? `Wt ${vitals.weight_kg} kg` : "",
        ].filter(Boolean).join(" · ")}</p>}
        {visit.medicines.length > 0 && <p><span className="emr-label">Medicines</span> {visit.medicines.map((m) =>
          `${m.drug_name} ${m.strength} ${m.frequency} × ${m.duration_days}d`.replace(/\s+/g, " ")).join("; ")}</p>}
        {visit.note_status === "draft" && visit.id !== currentId && <p className="field-help">Note not signed yet.</p>}
      </li>;
    })}</ol>
    {more && <Button type="button" variant="secondary" disabled={busy} onClick={() => void loadMore()}>{busy ? "Loading…" : "Older visits"}</Button>}
  </section>;
}