import { useCallback, useState } from "react";
import { Badge, Button, Card, EmptyState, SelectInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { LoadStatus } from "../ipd/common";
import { useLoad } from "../ipd/hooks";
import { words } from "../laboratory/components";
import { fetchWork } from "./api";
import { SPECIALTIES } from "./presentation";

export default function WorkPanel({ open }: { open: (id: string) => void }) {
  const [filters, setFilters] = useState({ specialty: "", show: "open", page: 1 });
  const { data, problem, reload } = useLoad(useCallback(() => fetchWork(filters), [filters]), "Could not load the worklist.");
  return <Card className="er-stack">
    <h2>Cultures and tissue</h2>
    <div className="er-inline-form">
      <label>Kind<SelectInput value={filters.specialty} onChange={(event) => setFilters({ ...filters, specialty: event.target.value, page: 1 })}>
        <option value="">Both</option>{Object.entries(SPECIALTIES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
      <label>Show<SelectInput value={filters.show} onChange={(event) => setFilters({ ...filters, show: event.target.value, page: 1 })}>
        <option value="open">Waiting for a final result</option><option value="all">All</option></SelectInput></label>
    </div>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading the worklist…" />
    {data && (data.results.length === 0
      ? <EmptyState title="Nothing waiting" description="Culture and histopathology orders appear here once a doctor orders them. The tests are set up in the laboratory catalogue." />
      : <ul className="ipd-rows">{data.results.map((row) => <li key={row.id} className="ipd-row">
        <div className="er-who"><strong>{row.test_name}</strong><span>{row.accession} · {SPECIALTIES[row.specialty]}</span></div>
        <div className="er-who"><span>Ordered {formatHospitalDateTime(row.requested_at)}</span>{row.priority === "urgent" && <strong>Urgent</strong>}</div>
        <div className="er-who"><span>{words(row.workflow_status)}</span>{row.stage === "preliminary" && <Badge tone="warning">Preliminary</Badge>}</div>
        <Button type="button" variant="secondary" onClick={() => open(row.id)}>Open</Button>
      </li>)}</ul>)}
    {data && (data.next || data.previous) && <div className="ipd-actions">
      <Button type="button" variant="secondary" disabled={!data.previous} onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>Previous</Button>
      <span>Page {filters.page}</span>
      <Button type="button" variant="secondary" disabled={!data.next} onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>Next</Button>
    </div>}
  </Card>;
}
