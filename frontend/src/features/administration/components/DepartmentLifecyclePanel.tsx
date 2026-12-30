import { matchesLifecycleFilter } from "../../../shared/components/lifecyclePresentation";
import { useCallback, useEffect, useState } from "react";
import { Button, Card } from "../../../shared/components/ui";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { fetchLifecycleDepartments, type LifecycleTarget } from "../api";
import { LifecycleActionDialog } from "./LifecycleActionDialog";

export function DepartmentLifecyclePanel() {
  const [rows, setRows] = useState<Awaited<ReturnType<typeof fetchLifecycleDepartments>>>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState("");
  const [target, setTarget] = useState<LifecycleTarget | null>(null);
  const load = useCallback(async () => {
    setLoading(true);
    try { setRows(await fetchLifecycleDepartments()); setError(""); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Could not load departments."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void Promise.resolve().then(load); }, [load]);
  const visible = rows.filter(row => matchesLifecycleFilter(row.is_active, filter));
  return <Card><h2>Department lifecycle</h2>
    <label>Show departments <select value={filter} onChange={event => setFilter(event.target.value)}>
      <option value="all">All</option><option value="active">Active</option><option value="inactive">Inactive</option>
    </select></label>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    {loading ? <p role="status">Loading departments…</p> : visible.length ? <div className="table-wrap"><table className="data-table"><thead><tr><th scope="col">Department</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead>
      <tbody>{visible.map(row =>
        <tr key={row.id}><td>{row.name} · {row.code}</td><td>{row.is_active ? "Active" : "Inactive"}</td>
          <td><Button type="button" variant="secondary" onClick={() => setTarget({kind: "department", id: row.id,
            action: row.is_active ? "deactivate" : "restore", label: row.name})}>{row.is_active ? "Deactivate…" : "Restore…"}</Button></td></tr>)}</tbody>
    </table></div> : <p className="hint">{rows.length ? "No departments match this filter." : "No departments are configured yet."}</p>}
    {target && <LifecycleActionDialog target={target} onClose={() => setTarget(null)} onComplete={load} />}
  </Card>;
}
