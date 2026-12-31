import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import LanguageSwitch from "../../shared/i18n/LanguageSwitch";
import { fetchTicketStatus, kathmanduToday, PublicQueueError, type TicketStatusData } from "./api";
import "./queue.css";

const labels: Record<TicketStatusData["status"], string> = {
  issued: "Issued", waiting: "Waiting", called: "Called", in_consultation: "In consultation",
  completed: "Completed", cancelled: "Cancelled", no_show: "No-show",
};

function TicketStatus({ code }: { code: string }) {
  const [ticket, setTicket] = useState<TicketStatusData | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "missing" | "offline" | "limited">("loading");

  useEffect(() => {
    let stopped = false;
    let timer = 0;
    let controller: AbortController | undefined;
    let running = false;
    let retryAt = 0;
    const schedule = (delay: number) => {
      window.clearTimeout(timer);
      if (!stopped && !document.hidden) timer = window.setTimeout(() => void load(), delay);
    };
    async function load() {
      if (stopped || running || document.hidden) return;
      if (Date.now() < retryAt) { schedule(retryAt - Date.now()); return; }
      if (!navigator.onLine) { setState("offline"); schedule(30000); return; }
      running = true;
      controller = new AbortController();
      const timeout = window.setTimeout(() => controller?.abort(), 12000);
      try {
        const data = await fetchTicketStatus(code, controller.signal);
        if (stopped) return;
        setTicket(data);
        setState("ready");
        if (!["completed", "cancelled", "no_show"].includes(data.status)) {
          schedule(data.session_date === kathmanduToday() ? 15000 : 60000);
        }
      } catch (error) {
        if (stopped) return;
        if (error instanceof PublicQueueError && error.status === 404) {
          setTicket(null); setState("missing");
        } else if (error instanceof PublicQueueError && error.status === 429) {
          setState("limited");
          retryAt = Date.now() + Math.max(30000, error.retryAfter * 1000);
          schedule(retryAt - Date.now());
        } else {
          setState("offline"); schedule(30000);
        }
      } finally {
        window.clearTimeout(timeout);
        running = false;
      }
    }
    const resume = () => {
      window.clearTimeout(timer);
      if (!document.hidden) void load();
    };
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("online", resume);
    void load();
    return () => {
      stopped = true; window.clearTimeout(timer); controller?.abort();
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("online", resume);
    };
  }, [code]);

  if (state === "missing") return <main className="ticket-page"><section className="ticket-card">
    <h1>Ticket link unavailable</h1><p>Check the link on your slip or contact the hospital desk.</p>
  </section></main>;

  const today = ticket?.session_date === kathmanduToday();
  const waiting = today && ticket?.status === "waiting";
  return <main className="ticket-page"><section className="ticket-card" aria-live="polite">
    {!ticket && state === "loading" && <p role="status">Loading ticket status…</p>}
    {(state === "offline" || state === "limited") && <p role="alert">
      {state === "limited" ? "Too many requests. Updating again shortly." : "Connection unavailable. Retrying shortly."}
      {ticket && " The information below may be out of date."}
    </p>}
    {ticket && <>
      <p className="ticket-eyebrow">Walk-in ticket</p>
      <h1 className="ticket-token">{ticket.token}</h1>
      <span className={`ticket-badge ticket-badge-${ticket.status}`}>{labels[ticket.status]}</span>
      <p className="ticket-text">{ticket.status_text}</p>
      {!today && <p className="ticket-text">{ticket.session_date > kathmanduToday() ? "Your session is on a future date." : "This session date has passed."}</p>}
      <dl>
        <div><dt>Doctor</dt><dd>{ticket.doctor_name}</dd></div>
        <div><dt>Department</dt><dd>{ticket.department_name}</dd></div>
        <div><dt>Room</dt><dd>{ticket.room || "Ask at the desk"}</dd></div>
        <div><dt>Session date</dt><dd>{ticket.session_date}</dd></div>
        <div><dt>Session time</dt><dd>{ticket.session_time} · Nepal time</dd></div>
      </dl>
      {waiting && <div className="ticket-stats">
        {ticket.now_serving !== null && <div><span>Now serving</span><strong>{ticket.now_serving}</strong></div>}
        {ticket.people_ahead !== null && <div><span>People ahead</span><strong>{ticket.people_ahead}</strong></div>}
        {ticket.estimated_wait_minutes !== null && <div><span>Estimated wait</span><strong>~{ticket.estimated_wait_minutes} min</strong></div>}
      </div>}
      <p className="ticket-footnote">Last updated {new Intl.DateTimeFormat("en-GB", {
        timeZone: "Asia/Kathmandu", hour: "2-digit", minute: "2-digit", second: "2-digit",
      }).format(new Date(ticket.checked_at))} · Nepal time</p>
      <LanguageSwitch />
    </>}
  </section></main>;
}

export default function PublicTicketPage() {
  const { code = "" } = useParams();
  return <TicketStatus key={code} code={code}/>;
}
