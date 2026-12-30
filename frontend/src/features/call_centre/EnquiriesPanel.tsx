import { useCallback, useState } from "react";
import { Badge, Button, Card, EmptyState, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { LoadStatus } from "../ipd/common";
import { useLoad } from "../ipd/hooks";
import { fetchEnquiries } from "./api";
import { dueState, hospitalDay, OUTCOMES, PURPOSES } from "./presentation";

export default function EnquiriesPanel({ openOnly, open }: { openOnly: boolean; open: (id: string) => void }) {
  const [filters, setFilters] = useState({ status: openOnly ? "open" : "", due: "", mine: false, search: "", page: 1 });
  const [search, setSearch] = useState("");
  const { data, problem, reload } = useLoad(useCallback(() => fetchEnquiries(filters), [filters]), "Could not load the calls.", openOnly);
  const set = (change: Partial<typeof filters>) => setFilters({ ...filters, page: 1, ...change });
  const today = hospitalDay();
  return <Card className="er-stack">
    <h2>{openOnly ? "People waiting for a call back" : "All calls"}</h2>
    <form className="er-inline-form call-form" onSubmit={(event) => { event.preventDefault(); set({ search: search.trim() }); }}>
      {openOnly && <label>Show<SelectInput value={filters.due} onChange={(event) => set({ due: event.target.value })}>
        <option value="">Everyone waiting</option><option value="today">Due today or earlier</option><option value="overdue">Overdue only</option></SelectInput></label>}
      <label>Name, phone or call number<TextInput type="search" maxLength={60} value={search} onChange={(event) => setSearch(event.target.value)} /></label>
      <Button type="submit" variant="secondary">Search</Button>
      <label className="call-check"><input type="checkbox" checked={filters.mine} onChange={(event) => set({ mine: event.target.checked })} />Assigned to me</label>
    </form>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading calls…" />
    {data && data.hidden_count > 0 && <p className="field-help">{data.hidden_count} more about patient records you cannot open.</p>}
    {data && (data.results.length === 0
      ? <EmptyState title={openOnly ? "Nobody is waiting" : "No calls found"} description={openOnly ? "Calls that need a call back appear here on their day." : "Calls appear here once they are logged."} />
      : <ul className="ipd-rows">{data.results.map((row) => {
        const due = dueState(row.follow_up_on, today);
        return <li key={row.id} className="ipd-row">
          <div className="er-who"><strong>{row.caller_name}</strong><span>{row.caller_phone || "No phone given"} · {row.number}</span></div>
          <div className="er-who"><span>{PURPOSES[row.purpose]}</span>{row.patient && <span>{row.patient.name} · {row.patient.uhid}</span>}</div>
          <div className="er-who">{row.status === "open"
            ? <><span className={due.late ? "er-over" : ""}>{due.text}</span><span>{row.assigned_to?.name ?? "Anyone at the desk"}</span></>
            : <><Badge tone={row.outcome === "booked" ? "success" : "neutral"}>{row.outcome && OUTCOMES[row.outcome]}</Badge><span>{row.closed_at && formatHospitalDateTime(row.closed_at)}</span></>}</div>
          <Button type="button" variant="secondary" onClick={() => open(row.id)}>Open</Button>
        </li>;
      })}</ul>)}
    {data && (data.next || data.previous) && <div className="ipd-actions">
      <Button type="button" variant="secondary" disabled={!data.previous} onClick={() => set({ page: filters.page - 1 })}>Previous</Button>
      <span>Page {filters.page}</span>
      <Button type="button" variant="secondary" disabled={!data.next} onClick={() => set({ page: filters.page + 1 })}>Next</Button>
    </div>}
  </Card>;
}
