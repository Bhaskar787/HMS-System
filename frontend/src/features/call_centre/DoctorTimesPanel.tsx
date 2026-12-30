import { useCallback, useState } from "react";
import { Badge, Card, EmptyState, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalTime } from "../../shared/formatting";
import { LoadStatus } from "../ipd/common";
import { useLoad } from "../ipd/hooks";
import { fetchDoctorDay } from "./api";
import { hospitalDay, sessionText } from "./presentation";

export default function DoctorTimesPanel() {
  const [date, setDate] = useState(hospitalDay());
  const [department, setDepartment] = useState("");
  const { data, problem, reload } = useLoad(useCallback(() => date ? fetchDoctorDay(date) : Promise.resolve([]), [date]), "Could not load the doctors.");
  const departments = [...new Set(data?.map((row) => row.department))];
  const rows = data?.filter((row) => !departments.includes(department) || row.department === department);
  return <Card className="er-stack">
    <h2>Which doctor sits when</h2>
    <div className="er-inline-form"><label>Day<TextInput type="date" value={date} onChange={(event) => setDate(event.target.value)} /></label>
      <label>Department<SelectInput value={departments.includes(department) ? department : ""} onChange={(event) => setDepartment(event.target.value)}>
        <option value="">All departments</option>{departments.map((name) => <option key={name}>{name}</option>)}</SelectInput></label></div>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading doctor times…" />
    {rows && (rows.length === 0 ? <EmptyState title="No clinics this day" description="Doctors appear here once their clinic hours are set up." />
      : <ul className="ipd-rows">{rows.map((row) => <li key={`${row.practitioner_id}:${row.department_id}`} className="ipd-row">
        <div className="er-who"><strong>{row.doctor}</strong><span>{row.department}{row.specialty && ` · ${row.specialty}`}</span></div>
        <div className="er-who">{row.sessions.map((session, index) => <span key={index}>{sessionText(session)}</span>)}</div>
        <div className="er-who">{row.is_away ? <Badge tone="warning">Away this day</Badge>
          : row.free_slots > 0 ? <><Badge tone="success">{row.free_slots} free</Badge>{row.next_free_at && <span>Next at {formatHospitalTime(row.next_free_at)}</span>}</>
            : row.sessions.every((session) => session.walk_in) ? <span>Walk-in only</span> : <span>No free time</span>}</div>
      </li>)}</ul>)}
  </Card>;
}
