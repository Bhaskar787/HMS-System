import { Fragment, useCallback, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, DataTable, PageHeader, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime, formatHospitalTime } from "../../shared/formatting";
import { ageText } from "../emergency/presentation";
import "../emergency/emergency.css";
import { LoadStatus } from "../ipd/common";
import { useLoad } from "../ipd/hooks";
import "../ipd/ipd.css";
import { placeText } from "../ipd/presentation";
import { patientSexLabel } from "../patients/patientFormatting";
import { shiftDay } from "../theatre/presentation";
import "../theatre/theatre.css";
import { fetchFlowsheet, type Entry, type Flowsheet, type Hour } from "./api";
import EntryForm from "./EntryForm";
import FluidsCard from "./FluidsCard";
import "./icu.css";
import { gcsText, hoursText, HOUR_STATES, hourState, signed, UNIT_KINDS, ventilatorText, vitalsText } from "./presentation";
import SofaCard from "./SofaCard";

export default function FlowsheetPage() {
  const { admissionId = "" } = useParams();
  return <Sheet key={admissionId} id={admissionId} />;
}

function Sheet({ id }: { id: string }) {
  const { user } = useAuth();
  const [date, setDate] = useState("");
  const [correcting, setCorrecting] = useState<Entry | null>(null);
  const fetcher = useCallback(() => fetchFlowsheet(id, date), [id, date]);
  const { data, problem, reload } = useLoad(fetcher, "Could not open the flowsheet.", true);
  const back = <Link className="button button-secondary" to="/icu">Back to intensive care</Link>;
  if (!data) return <div className="page-stack"><LoadStatus data={data} problem={problem} reload={reload} label="Opening the flowsheet…" />{problem && <div>{back}</div>}</div>;
  const { admission: { patient }, admission } = data;
  const canWrite = hasPermission(user, "icu.write") && admission.status !== "cancelled";
  const here = data.periods.some((period) => period.ended_at === null);
  const isOpen = admission.status === "admitted";
  const stale = Boolean(date) && data.date !== date;
  const move = (next: string) => { setCorrecting(null); setDate(next); };
  return <div className="page-stack">
    <PageHeader eyebrow="Patient care · Intensive care" title={patient.name}
      description={`${patient.uhid} · ${admission.number} · ${patientSexLabel(patient.sex)}, ${ageText(patient.dob, patient.dob_is_estimated, Date.parse(data.now))}`}
      actions={<>{back}{hasPermission(user, "ipd.read") && <Link className="button button-secondary" to={`/inpatients/${id}`}>Admission</Link>}</>} />
    <div className="er-summary"><Badge tone={here ? "info" : "neutral"}>{here ? "In the unit" : "Has left the unit"}</Badge><span>{placeText(admission.bed)}</span><span>{admission.doctor_name}</span>
      {data.periods.map((period) => <span key={period.started_at}>{period.ward} ({UNIT_KINDS[period.kind]}): {formatHospitalDateTime(period.started_at)} to {period.ended_at ? formatHospitalDateTime(period.ended_at) : "now"}</span>)}</div>
    {data.missing_in_stay > 0 && <FeedbackMessage kind="error">{hoursText(data.missing_in_stay)} in this stay. They are marked in the chart of each day.</FeedbackMessage>}
    <LoadStatus data={data} problem={problem} reload={reload} label="" />
    {canWrite && (isOpen || correcting) && <EntryForm key={correcting?.id ?? "new"} id={id} sheet={data} correcting={correcting} onStop={() => setCorrecting(null)} onSaved={() => { setCorrecting(null); reload(); }} />}
    <Card className="er-stack">
      <div className="ipd-bar"><h2>Chart by the hour</h2>
        <div className="er-inline-form"><Button type="button" variant="secondary" onClick={() => move(shiftDay(data.date, -1))}>Day before</Button>
          <label>Day<TextInput type="date" value={date || data.date} onChange={(event) => move(event.target.value)} /></label>
          <Button type="button" variant="secondary" onClick={() => move(shiftDay(data.date, 1))}>Day after</Button></div></div>
      {stale ? <p className="field-help">Loading the other day…</p> : <Hours sheet={data} canCorrect={canWrite} onCorrect={(entry) => { setCorrecting(entry); window.scrollTo({ top: 0 }); }} />}
    </Card>
    {!stale && <FluidsCard id={id} sheet={data} canWrite={canWrite} isOpen={isOpen} onSaved={reload} />}
    <SofaCard id={id} rows={data.sofa} canWrite={canWrite} isOpen={isOpen} onSaved={reload} />
  </div>;
}

function Hours({ sheet, canCorrect, onCorrect }: { sheet: Flowsheet; canCorrect: boolean; onCorrect: (entry: Entry) => void }) {
  return <DataTable><table className="icu-sheet"><thead><tr><th scope="col">Hour</th><th scope="col">Vitals</th><th scope="col">Ventilator, GCS and notes</th>
    <th scope="col" className="icu-number">In (ml)</th><th scope="col" className="icu-number">Out (ml)</th></tr></thead>
    <tbody>{sheet.hours.map((row) => <HourRow key={row.hour} row={row} now={sheet.now} canCorrect={canCorrect} onCorrect={onCorrect} />)}</tbody>
    <tfoot><tr><th scope="row" colSpan={3}>Whole day, balance {signed(sheet.day_total.balance)} ml</th><td className="icu-number">{sheet.day_total.intake}</td><td className="icu-number">{sheet.day_total.output}</td></tr></tfoot>
  </table></DataTable>;
}

function HourRow({ row, now, canCorrect, onCorrect }: { row: Hour; now: string; canCorrect: boolean; onCorrect: (entry: Entry) => void }) {
  const state = hourState(row, now);
  return <tr className={state === "missing" ? "icu-missing" : state === "outside" || state === "later" ? "icu-outside" : ""}>
    <th scope="row">{formatHospitalTime(row.hour)}</th>
    <td>{state === "missing" ? <strong>{HOUR_STATES.missing}</strong> : HOUR_STATES[state]}
      {row.vitals.map((vitals) => <div key={vitals.id} className={vitals.corrected ? "ipd-corrected" : ""}><span>{vitalsText(vitals)}</span> <span className="field-help">{formatHospitalTime(vitals.taken_at)}, {vitals.recorded_by_name}{vitals.corrected && ", corrected"}</span></div>)}</td>
    <td>{row.entries.map((entry) => {
      const parts = [ventilatorText(entry), gcsText(entry) && `GCS ${gcsText(entry)}`, entry.note].filter(Boolean);
      return <div key={entry.id} className={entry.corrected ? "ipd-corrected" : ""}><span>{parts.length ? parts.map((part, index) => <Fragment key={part}>{index > 0 && <br />}{part}</Fragment>) : "Vitals only"}</span>{" "}
        <span className="field-help">{formatHospitalTime(entry.at)}, {entry.recorded_by_name}{entry.corrected && ", corrected"}</span>
        {canCorrect && !entry.corrected && <> <Button type="button" variant="quiet" className="button-sm" onClick={() => onCorrect(entry)}>Correct</Button></>}</div>;
    })}</td>
    <td className="icu-number">{row.intake || ""}</td><td className="icu-number">{row.output || ""}</td>
  </tr>;
}
