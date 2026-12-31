import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { authorizationScope, canUseQueue } from "../auth/access";
import { LoadingState } from "../../shared/components/ui";
import { api } from "../../shared/api/client";
import { routes } from "../../app/routePaths";
import type { TicketStatus } from "./api";

type Counts = Record<TicketStatus | "total", number>;
type SummaryRow = { id: number; name: string; counts: Counts };
type Summary = { date: string; counts: Counts; departments: SummaryRow[]; practitioners: SummaryRow[] };
const main: { key: keyof Counts; label: string }[] = [
  { key: "waiting", label: "Waiting" }, { key: "in_consultation", label: "With doctor" }, { key: "completed", label: "Done" },
];
const rest: { key: keyof Counts; label: string }[] = [
  { key: "issued", label: "not checked in" }, { key: "called", label: "called" },
  { key: "cancelled", label: "cancelled" }, { key: "no_show", label: "did not come" },
];

export default function QueueDashboardPanel({ date }: { date: string }) {
  const { user, department } = useAuth();
  const allowed = canUseQueue(user, "queue.read");
  const [revision, setRevision] = useState(0);
  const key = JSON.stringify([authorizationScope(user), department, date, revision]);
  const [result, setResult] = useState<{ key: string; data?: Summary; error?: boolean } | null>(null);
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
  const others = data ? rest.filter(item => data.counts[item.key] > 0).map(item => `${data.counts[item.key]} ${item.label}`) : [];
  const ownQueue = user?.roles.some(role => role.role === "Doctor" && role.facility === user.facility) && canUseQueue(user, "emr.write");
  return <section className="home-panel" aria-labelledby="home-walk-ins">
    <header><h2 id="home-walk-ins">Walk-ins</h2>
      <Link to={ownQueue ? routes.myQueue : routes.walkIn}>{ownQueue ? "Open my queue" : "Open tickets"}</Link></header>
    {failed ? <p className="home-note" role="alert">Walk-in numbers could not be loaded.{" "}
        <button type="button" className="home-link" onClick={() => setRevision(n => n + 1)}>Try again</button></p>
      : !data ? <LoadingState label="Loading walk-ins…" />
      : data.counts.total === 0 ? <p className="home-note">No walk-in patients yet.</p>
      : <>
        <dl className="home-counts">{main.map(item => <div key={item.key}><dt>{item.label}</dt><dd>{data.counts[item.key].toLocaleString()}</dd></div>)}</dl>
        {others.length > 0 && <p className="home-note">Also {others.join(", ")}.</p>}
        {([["By department", data.departments], ["By doctor", data.practitioners]] as const).map(([title, rows]) =>
          rows.length > 1 && <details className="home-breakdown" key={title}><summary>{title}</summary>
            <ul>{rows.map(row => <li key={row.id}><span>{row.name}</span>
              <small>{row.counts.waiting} waiting, {row.counts.in_consultation} with doctor, {row.counts.completed} done</small></li>)}</ul>
          </details>)}
      </>}
  </section>;
}
