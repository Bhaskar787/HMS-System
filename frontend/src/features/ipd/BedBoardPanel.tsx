import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Button, Card, EmptyState, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import type { PatientSearchResult } from "../patients/api";
import { changeBed, fetchBedHistory, fetchBoard, releaseBed, reserveBed, type BedEvent, type BedStatus, type BoardBed } from "./api";
import { LoadStatus, PatientPicker, ReasonForm } from "./common";
import { useLoad, useSave } from "./hooks";
import { BED_STATUS, byRoom } from "./presentation";

/** Every bed by ward and room. It reloads every 15 seconds. */
export default function BedBoardPanel() {
  const { data, problem, reload } = useLoad(fetchBoard, "Could not load the bed board.", true);
  const [ward, setWard] = useState("");
  const [open, setOpen] = useState("");
  if (!data) return <LoadStatus data={data} problem={problem} reload={reload} label="Loading beds…" />;

  const beds = data.filter((bed) => bed.is_active);
  if (beds.length === 0) return <EmptyState title="No beds yet" description="An administrator adds wards, rooms and beds under Setup." />;
  const wards = byRoom(beds);
  const shown = ward ? beds.filter((bed) => bed.ward_id === ward) : beds;
  return <div className="er-stack">
    <LoadStatus data={data} problem={problem} reload={reload} label="" />
    <div className="ipd-bar">
      <dl className="er-counts">{(Object.keys(BED_STATUS) as BedStatus[]).map((status) => <div key={status}>
        <dt>{BED_STATUS[status]}</dt><dd>{shown.filter((bed) => bed.status === status).length}</dd></div>)}</dl>
      {wards.length > 1 && <label>Ward<SelectInput value={ward} onChange={(event) => setWard(event.target.value)}>
        <option value="">All wards</option>{wards.map((row) => <option key={row.rooms[0].beds[0].ward_id} value={row.rooms[0].beds[0].ward_id}>{row.ward}</option>)}
      </SelectInput></label>}
    </div>
    {byRoom(shown).map((row) => <Card key={row.rooms[0].beds[0].ward_id} className="er-stack"><h2>{row.ward}</h2>
      {row.rooms.map((room) => <section key={room.beds[0].room_id} className="ipd-room"><h3>Room {room.room}</h3>
        <ul className="ipd-beds">{room.beds.map((bed) => <Bed key={bed.id} bed={bed} open={open === bed.id}
          onToggle={() => setOpen(open === bed.id ? "" : bed.id)} onChanged={() => { setOpen(""); reload(); }} />)}</ul>
      </section>)}
    </Card>)}
  </div>;
}

function Bed({ bed, open, onToggle, onChanged }: { bed: BoardBed; open: boolean; onToggle: () => void; onChanged: () => void }) {
  const { user } = useAuth();
  const reads = hasPermission(user, "ipd.read");
  return <li className={`ipd-bed ipd-${bed.status} ${open ? "ipd-open" : ""}`}>
    <strong>{bed.code}</strong>
    <span className="ipd-bed-state">{BED_STATUS[bed.status]}</span>
    <span>{bed.bed_class}</span>
    {bed.patient_name ? bed.admission_id && reads ? <Link to={`/inpatients/${bed.admission_id}`}>{bed.patient_name}</Link> : <span>{bed.patient_name}</span>
      : (bed.status === "occupied" || bed.status === "reserved") && <span className="field-help">Patient not shown to your role</span>}
    {bed.blocked_reason && <span>{bed.blocked_reason}</span>}
    {bed.reservation_note && <span>{bed.reservation_note}</span>}
    <span className="field-help">Since {formatHospitalDateTime(bed.status_since)}</span>
    <Button type="button" variant="quiet" className="button-sm" aria-expanded={open} onClick={onToggle}>{open ? "Close" : "Manage"}</Button>
    {open && <BedActions bed={bed} onChanged={onChanged} />}
  </li>;
}

function BedActions({ bed, onChanged }: { bed: BoardBed; onChanged: () => void }) {
  const { user } = useAuth();
  const canState = hasPermission(user, "ipd.write") || hasPermission(user, "ipd.configure");
  const canReserve = hasPermission(user, "ipd.write") || hasPermission(user, "ipd.admit");
  const [reserving, setReserving] = useState(false);
  const [patient, setPatient] = useState<PatientSearchResult | null>(null);
  const [note, setNote] = useState("");
  const [history, setHistory] = useState<BedEvent[] | null>(null);
  const { busy, save, error } = useSave();
  const act = (task: () => Promise<unknown>) => void save(task).then((done) => { if (done) onChanged(); });
  return <div className="er-stack">
    {error}
    <div className="ipd-actions">
      {bed.status === "vacated" && canState && <Button type="button" disabled={busy} onClick={() => act(() => changeBed(bed.id, "cleaned"))}>Mark as cleaned</Button>}
      {bed.status === "blocked" && canState && <Button type="button" disabled={busy} onClick={() => act(() => changeBed(bed.id, "unblock"))}>Unblock</Button>}
      {bed.status === "reserved" && canReserve && <Button type="button" variant="secondary" disabled={busy} onClick={() => act(() => releaseBed(bed.id))}>Release the reservation</Button>}
      {bed.status === "available" && canReserve && !reserving && <Button type="button" variant="secondary" onClick={() => setReserving(true)}>Reserve for a patient</Button>}
      {hasPermission(user, "ipd.read") && !history && <Button type="button" variant="quiet" disabled={busy}
        onClick={() => void save(async () => setHistory(await fetchBedHistory(bed.id)))}>Show history</Button>}
    </div>
    {bed.status === "available" && canState && !reserving && <ReasonForm label="Block this bed because" action="Block" busy={busy}
      onSubmit={(reason) => act(() => changeBed(bed.id, "block", reason))} />}
    {reserving && (patient ? <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); act(() => reserveBed(bed.id, patient.id, note)); }}>
      <p>Reserve for <strong>{patient.name}</strong> ({patient.uhid})</p>
      <label>Note (optional)<TextInput maxLength={300} value={note} onChange={(event) => setNote(event.target.value)} /></label>
      <Button type="submit" disabled={busy}>Reserve</Button>
      <Button type="button" variant="quiet" onClick={() => setPatient(null)}>Choose another</Button>
    </form> : <PatientPicker onPick={setPatient} />)}
    {history && (history.length === 0 ? <p className="field-help">Nothing has happened to this bed yet.</p>
      : <ul className="er-history">{history.map((row) => <li key={row.id}>{BED_STATUS[row.from_status]} to {BED_STATUS[row.to_status].toLowerCase()}
        {row.reason && <span>{row.reason}</span>}<span className="field-help">{row.recorded_by_name}, {formatHospitalDateTime(row.at)}</span></li>)}</ul>)}
  </div>;
}
