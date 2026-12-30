import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { RefreshCw } from "lucide-react";
import { useAuth } from "../auth/AuthProvider";
import { authorizationScope, canUseQueue } from "../auth/access";
import { api } from "../../shared/api/client";
import { routes } from "../../app/routePaths";
import type { TicketStatus } from "./api";

type Counts = Record<TicketStatus | "total", number>;
type SummaryRow = { id: number; name: string; counts: Counts };
type Summary = { date: string; counts: Counts; departments: SummaryRow[]; practitioners: SummaryRow[] };
const metrics: { key: keyof Counts; label: string }[] = [
  { key: "total", label: "Total tokens" }, { key: "issued", label: "Issued" },
  { key: "waiting", label: "Waiting" }, { key: "called", label: "Called" },
  { key: "in_consultation", label: "With doctor" }, { key: "completed", label: "Completed" },
  { key: "cancelled", label: "Cancelled" }, { key: "no_show", label: "No-show" },
];

export default function QueueDashboardPanel({ date }: { date: string }) {
  const { user, department, switchDepartment } = useAuth();
  const allowed = canUseQueue(user, "queue.read");
  const [revision, setRevision] = useState(0);
  const key = JSON.stringify([authorizationScope(user), department, date, revision]);
  const [result, setResult] = useState<{ key: string; data?: Summary; error?: boolean } | null>(null);
  const [contextError, setContextError] = useState("");
  useEffect(() => {
    if (!allowed || !date) return;
    let active = true;
    void api<Summary>(`/api/v1/queue/dashboard-summary/?${new URLSearchParams({ date })}`)
      .then(data => { if (active) setResult({ key, data }); })
      .catch(() => { if (active) setResult({ key, error: true }); });
    return () => { active = false; };
  }, [allowed, date, key]);

  if (!allowed) return null;
  const data = result?.key === key ? result.data : undefined;
  const failed = result?.key === key && result.error;
  return <section className="hms-panel queue-dashboard-panel">
    <div className="hms-panel-heading"><div><span className="hms-panel-kicker">WALK-IN QUEUE</span>
      <h2>Walk-in activity</h2><p>Selected date · Nepal time</p></div>
      <button type="button" className="hms-panel-link" onClick={() => setRevision(n => n + 1)}><RefreshCw size={15}/> Refresh</button>
    </div>
    <div className="queue-dashboard-content">
      {!!user?.operational_departments?.length && <label className="queue-dashboard-filter">Operational department
        <select value={department ?? ""} onChange={event => {
          setContextError("");
          void switchDepartment(event.target.value || null).catch(() => setContextError("Could not change department."));
        }}>
          {user.facility_wide_scope && <option value="">Facility-wide</option>}
          {user.operational_departments.map(item => <option key={item.code} value={item.code}>{item.name}</option>)}
        </select>
      </label>}
      {contextError && <p role="alert">{contextError}</p>}
      {failed ? <p role="alert">Walk-in statistics could not be loaded. Try Refresh.</p>
        : !data ? <p role="status">Loading walk-in statistics…</p>
        : <>
          <div className="queue-dashboard-metrics">{metrics.map(metric => <div key={metric.key}>
            <span>{metric.label}</span><strong>{data.counts[metric.key].toLocaleString()}</strong>
          </div>)}</div>
          {data.counts.total === 0 && <p>No walk-in tickets for this date and scope.</p>}
          {([["Departments", data.departments], ["Practitioners", data.practitioners]] as const).map(([title, rows]) =>
            rows.length > 0 && <details className="queue-dashboard-breakdown" key={title}><summary>{title}</summary>
              <ul>{rows.map(row => <li key={row.id}><span>{row.name}</span><strong>{row.counts.total} tokens</strong>
                <small>{row.counts.waiting} waiting · {row.counts.in_consultation} with doctor · {row.counts.completed} completed</small>
              </li>)}</ul>
            </details>)}
        </>}
      <div className="queue-dashboard-links">
        <Link to={routes.walkIn}>Walk-in tickets</Link>
        {user?.roles.some(role => role.role === "Doctor" && role.facility === user.facility) &&
          canUseQueue(user, "emr.write") && <Link to={routes.myQueue}>My queue</Link>}
        {canUseQueue(user, "admin.write") && <Link to={routes.boards}>Waiting-hall boards</Link>}
      </div>
    </div>
  </section>;
}
