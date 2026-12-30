import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, DataTable, EmptyState, PageHeader } from "../../shared/components/ui";
import { formatHospitalTime } from "../../shared/formatting";
import { routes } from "../../app/routePaths";
import { findEncounter } from "../emr/api";
import { callNext, doctorTicketAction, fetchDoctorQueue, STATUS_LABELS, type DoctorQueue } from "./api";
import "./queue.css";

const REFRESH_MS = 15000;   // new arrivals and desk check-ins show up without pressing anything

/**
 * The signed-in doctor's own walk-in queue for today: who is with
 * the doctor now, the waiting line in calling order, and Call next / Start /
 * Complete / Send back. The backend takes the doctor from the login.
 */
export default function DoctorQueuePage() {
  const [queue, setQueue] = useState<DoctorQueue | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  async function reload() {
    try { setQueue(await fetchDoctorQueue()); setProblem(""); }
    catch (reason) { setProblem(reason instanceof Error ? reason.message : "Could not load your queue"); }
  }

  useEffect(() => {
    let cancelled = false;
    const load = () => fetchDoctorQueue()
      .then((data) => { if (!cancelled) { setQueue(data); setProblem(""); } })
      .catch((reason: Error) => { if (!cancelled) setProblem(reason.message || "Could not load your queue"); });
    void load();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void load(); }, REFRESH_MS);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, []);

  async function run(action: () => Promise<{ token: string }>, success: (token: string) => string) {
    setBusy(true);
    try { const ticket = await action(); toast.success(success(ticket.token)); }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not update the queue"); }
    finally { await reload(); setBusy(false); }
  }


    /** Open the visit record (EMR) of the ticket: the encounter opened when the patient arrived. */
  async function openVisit(ticketId: number) {
    try {
      const encounter = await findEncounter({ walkInTicket: ticketId });
      if (encounter) navigate(routes.visit.replace(":encounterId", String(encounter.id)));
      else toast.error("No visit record yet. Ask the admin to switch on the OPD & EMR module.");
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : "Could not open the visit record");
    }
  }

  const serving = queue?.now_serving ?? null;
  const next = queue?.waiting[0];

  return <div className="page-stack">
    <PageHeader eyebrow="Patient care · Queue" title="My walk-in queue"
      description={queue ? `${queue.doctor_name} · ${queue.date}. Patients appear here once they have arrived; priority patients come first.` : "Your walk-in patients for today."}
      actions={<Button variant="secondary" type="button" disabled={busy} onClick={() => void reload()}>Refresh</Button>} />

    {problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage>}

    {queue && <>
      <div className="queue-counts" aria-label="Today's numbers">
        <div><span>Waiting</span><strong>{queue.waiting.length}</strong></div>
        <div><span>Not arrived</span><strong>{queue.not_arrived}</strong></div>
        <div><span>Completed</span><strong>{queue.completed}</strong></div>
        <div><span>No-show</span><strong>{queue.no_show}</strong></div>
        <div><span>Cancelled</span><strong>{queue.cancelled}</strong></div>
      </div>

      <section className="card queue-now" aria-live="polite">
        <p className="page-eyebrow">With you now</p>
        {serving ? <div className="queue-now-body">
          <div className="queue-now-token">{serving.token}</div>
          <div className="queue-now-patient">
            <h2>{serving.patient_name}</h2>
            <p>{serving.uhid}{serving.room ? ` · ${serving.room}` : ""}</p>
            <p>
              <Badge tone="info">{STATUS_LABELS[serving.status]}</Badge>{" "}
              {serving.priority_reason && <Badge tone="warning">{serving.priority}</Badge>}
              {serving.called_at && <span className="field-help"> Called at {formatHospitalTime(serving.called_at)}</span>}
            </p>
          </div>
          <div className="queue-now-actions">
            {serving.status === "called" && <>
              <Button type="button" disabled={busy} onClick={() => void run(() => doctorTicketAction(serving.id, "start"), (t) => `${t} is with you now.`)}>Patient came in</Button>
              <Button type="button" variant="secondary" disabled={busy} onClick={() => void run(() => doctorTicketAction(serving.id, "send-back"), (t) => `${t} sent back to the waiting line.`)}>Not here, send back</Button>
            </>}
            {serving.status === "in_consultation" && <>
              <Button type="button" variant="secondary" disabled={busy} onClick={() => void openVisit(serving.id)}>Open visit record</Button>
              <Button type="button" disabled={busy} onClick={() => void run(() => doctorTicketAction(serving.id, "complete"), (t) => `${t} completed.`)}>Complete visit</Button>
            </>}
          </div>
        </div> : <div className="queue-now-empty">
          <p>{next ? `Next: ${next.token} · ${next.patient_name}` : "No one is waiting right now."}</p>
          <Button type="button" disabled={busy || !next} onClick={() => void run(callNext, (t) => `${t} called. Please wait for the patient.`)}>
            {busy ? "Calling…" : next ? `Call next (${next.token})` : "Call next"}
          </Button>
        </div>}
      </section>

      <section className="card appointment-list">
        <div className="list-heading"><div><p className="page-eyebrow">Calling order</p><h2>Waiting</h2></div></div>
        {queue.waiting.length === 0
          ? <EmptyState title="No one waiting" description="Patients show here after the desk checks them in. The list refreshes every 15 seconds." />
          : <DataTable><thead><tr><th>#</th><th>Token</th><th>Patient</th><th>Priority</th><th>Arrived</th><th>Note</th></tr></thead>
            <tbody>{queue.waiting.map((ticket, index) => <tr key={ticket.id}>
              <td>{index + 1}</td>
              <td><strong>{ticket.token}</strong></td>
              <td><strong>{ticket.patient_name}</strong><span className="table-subtitle">{ticket.uhid}</span></td>
              <td>{ticket.priority_reason ? <Badge tone="warning">{ticket.priority}</Badge> : "-"}</td>
              <td>{ticket.arrived_at ? formatHospitalTime(ticket.arrived_at) : "-"}</td>
              <td>{ticket.recall_count > 0 ? `Sent back ${ticket.recall_count}×` : ""}</td>
            </tr>)}</tbody></DataTable>}
      </section>
    </>}
  </div>;
}