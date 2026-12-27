import { matchesLifecycleFilter } from "../../../shared/components/lifecyclePresentation";
import { useCallback, useEffect, useState } from "react";
import { Card } from "../../../shared/components/ui";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { fetchLifecycleDepartments, type LifecycleTarget } from "../api";
import { LifecycleActionDialog } from "./LifecycleActionDialog";

export function DepartmentLifecyclePanel() {
  const [rows, setRows] = useState<Awaited<ReturnType<typeof fetchLifecycleDepartments>>>([]);
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState("");
  const [target, setTarget] = useState<LifecycleTarget | null>(null);
  const load = useCallback(async () => {
    try { setRows(await fetchLifecycleDepartments()); setError(""); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Could not load departments."); }
  }, []);
  useEffect(() => { void Promise.resolve().then(load); }, [load]);
  return <Card><h2>Department lifecycle</h2>
    <label>Show departments <select value={filter} onChange={event => setFilter(event.target.value)}>
      <option value="all">All</option><option value="active">Active</option><option value="inactive">Inactive</option>
    </select></label>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    <div className="table-wrap"><table className="data-table"><thead><tr><th>Department</th><th>Status</th><th>Action</th></tr></thead>
      <tbody>{rows.filter(row => matchesLifecycleFilter(row.is_active, filter)).map(row =>
        <tr key={row.id}><td>{row.name} · {row.code}</td><td>{row.is_active ? "Active" : "Inactive"}</td>
          <td><button type="button" onClick={() => setTarget({kind: "department", id: row.id,
            action: row.is_active ? "deactivate" : "restore", label: row.name})}>{row.is_active ? "Deactivate…" : "Restore…"}</button></td></tr>)}</tbody>
    </table></div>
    {target && <LifecycleActionDialog target={target} onClose={() => setTarget(null)} onComplete={load} />}
  </Card>;
}
