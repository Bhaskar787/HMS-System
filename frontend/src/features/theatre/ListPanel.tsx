import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, EmptyState, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { LoadStatus } from "../ipd/common";
import { useLoad } from "../ipd/hooks";
import { placeText } from "../ipd/presentation";
import { fetchOperations, type OperationRow } from "./api";
import { groupOperations, shiftDay, SIDES, STATUS, statusTone, today } from "./presentation";

/** One day's list. Everyone still inside, overdue or postponed stays in sight on every day. */
export default function ListPanel() {
  const [date, setDate] = useState(() => today(Date.now()));
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const fetcher = useCallback(() => fetchOperations(date, search), [date, search]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load the operation list.", true);
  const groups = data && (search ? [{ title: `Results for "${search}"`, rows: data }] : groupOperations(data, date));
  return <div className="er-stack">
    <div className="ipd-bar">
      <div className="er-inline-form"><Button type="button" variant="secondary" onClick={() => setDate(shiftDay(date, -1))} disabled={Boolean(search)}>Day before</Button>
        <label>Day<TextInput type="date" value={date} disabled={Boolean(search)} onChange={(event) => { if (event.target.value) setDate(event.target.value); }} /></label>
        <Button type="button" variant="secondary" onClick={() => setDate(shiftDay(date, 1))} disabled={Boolean(search)}>Day after</Button></div>
      <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); setSearch(query.trim()); }}>
        <label>Operation number, UHID or name<TextInput maxLength={40} value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        <Button type="submit" variant="secondary">Search</Button>
        {search && <Button type="button" variant="quiet" onClick={() => { setSearch(""); setQuery(""); }}>Back to the day</Button>}
      </form>
    </div>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading the list…" />
    {data?.length === 0 && <EmptyState title={search ? "Nothing matches this search" : "No operations on this day"} description={search ? "Check the number or name." : "Booked operations appear here."} />}
    {groups?.map((group) => group.rows.length > 0 && <section key={group.title} className="er-stack"><h2>{group.title}</h2>
      <ul className="ipd-rows">{group.rows.map((row) => <Row key={row.id} row={row} />)}</ul></section>)}
  </div>;
}

function Row({ row }: { row: OperationRow }) {
  return <li className="ipd-row">
    <div className="er-who"><strong><Link to={`/theatre/${row.id}`}>{row.patient.name}</Link></strong><span>{row.number} · {row.patient.uhid}</span>
      <span>{row.procedure}{row.side !== "none" && `, ${SIDES[row.side].toLowerCase()}`}</span></div>
    <div className="er-who"><span>{row.starts_at && row.ends_at ? `${formatHospitalDateTime(row.starts_at)} to ${formatHospitalTime(row.ends_at)}` : "No time yet"}</span><span>{row.theatre}</span></div>
    <div className="er-who"><span>{row.surgeon_name}{row.anaesthetist_name && `, ${row.anaesthetist_name}`}</span><span>{row.bed ? placeText(row.bed) : "Not admitted"}</span></div>
    <span className="ipd-actions">{row.urgency === "emergency" && <Badge tone="warning">Emergency</Badge>}<Badge tone={statusTone(row.status)}>{STATUS[row.status]}</Badge></span>
  </li>;
}
