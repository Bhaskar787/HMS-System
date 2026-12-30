import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import { useSave } from "../ipd/hooks";
import { addSofa, type Sofa, type SofaPart } from "./api";
import { SOFA, sofaText } from "./presentation";

/** Staff choose each score from the hospital's own chart. The system only adds them up. */
export default function SofaCard({ id, rows, canWrite, isOpen, onSaved }: { id: string; rows: Sofa[]; canWrite: boolean; isOpen: boolean; onSaved: () => void }) {
  const [scores, setScores] = useState<Partial<Record<SofaPart, string>>>({});
  const [rest, setRest] = useState({ at: "", note: "" });
  const [correcting, setCorrecting] = useState<Sofa | null>(null);
  const { busy, save, error } = useSave();
  const stop = () => { setScores({}); setRest({ at: "", note: "" }); setCorrecting(null); };
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(() => addSofa(id, {
      ...Object.fromEntries(SOFA.map(({ key }) => [key, scores[key] ? Number(scores[key]) : null])), at: hospitalTimeToIso(rest.at), note: rest.note,
      ...(correcting ? { corrects_id: correcting.id } : {}),
    })).then((done) => { if (done) { toast.success(correcting ? "Correction saved." : "Score saved."); stop(); onSaved(); } });
  }
  return <Card className="er-stack"><h2>SOFA score</h2>
    <p className="field-help">You choose every score. The system only adds them up, and shows a total when all six are there.</p>
    {canWrite && (isOpen || correcting) && <form className="er-stack" onSubmit={submit}>
      {correcting && <p className="field-help">Correcting the score of {formatHospitalDateTime(correcting.at)}.</p>}
      <div className="ot-readings">{SOFA.map(({ key, label }) => <label key={key}>{label}<SelectInput value={scores[key] ?? ""} onChange={(event) => setScores({ ...scores, [key]: event.target.value })}>
        <option value="">Not scored</option>{[0, 1, 2, 3, 4].map((value) => <option key={value} value={value}>{value}</option>)}</SelectInput></label>)}</div>
      <div className="er-inline-form"><label>{correcting ? "What was wrong" : "Note (optional)"}<TextInput required={Boolean(correcting)} maxLength={500} value={rest.note} onChange={(event) => setRest({ ...rest, note: event.target.value })} /></label>
        <label>Time, if not {correcting ? "the same" : "now"}<TextInput type="datetime-local" value={rest.at} onChange={(event) => setRest({ ...rest, at: event.target.value })} /></label>
        <Button type="submit" disabled={busy}>{correcting ? "Save correction" : "Save score"}</Button>{correcting && <Button type="button" variant="quiet" onClick={stop}>Cancel</Button>}</div>
      {error}</form>}
    {rows.length === 0 ? <p className="field-help">No score yet.</p> : <ul className="er-history">{rows.map((row) => <li key={row.id} className={row.corrected ? "ipd-corrected" : ""}>
      <span><strong>{sofaText(row)}</strong>: {SOFA.map(({ key, label }) => `${label} ${row[key] ?? "not scored"}`).join(", ")}</span>{row.note && <span>{row.note}</span>}
      <span className="field-help">{formatHospitalDateTime(row.at)}, {row.recorded_by_name}</span>
      <span className="ipd-actions">{row.corrected && <Badge tone="warning">Corrected</Badge>}{row.corrects_id && <Badge tone="info">Correction</Badge>}
        {canWrite && !row.corrected && <Button type="button" variant="quiet" className="button-sm" disabled={busy}
          onClick={() => { setCorrecting(row); setScores(Object.fromEntries(SOFA.filter(({ key }) => row[key] !== null).map(({ key }) => [key, String(row[key])]))); }}>Correct</Button>}</span></li>)}</ul>}
  </Card>;
}
