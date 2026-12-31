import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, Card, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { useSave } from "../ipd/hooks";
import { searchRecall, type Recall } from "./api";

/** Who received an implant of this batch or serial number. */
export default function RecallPanel() {
  const { user } = useAuth();
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<(Recall & { query: string }) | null>(null);
  const { busy, save, error } = useSave();
  const reads = hasPermission(user, "ot.read");
  return <Card className="er-stack"><h2>Find patients by implant</h2>
    <form className="er-search" onSubmit={(event) => { event.preventDefault(); const text = query.trim(); setResult(null); void save(async () => setResult({ ...await searchRecall(text), query: text })); }}>
      <label>Batch or serial number, or part of it<TextInput required minLength={2} maxLength={80} value={query} onChange={(event) => setQuery(event.target.value)} /></label>
      <Button type="submit" disabled={busy}>{busy ? "Searching…" : "Search"}</Button>
    </form>
    {error}
    {result && result.hidden_count > 0 && <FeedbackMessage kind="error">This list is not complete. {result.hidden_count} more matching implant{result.hidden_count === 1 ? " is" : "s are"} in patients you may not see. Ask someone with full access to repeat the search.</FeedbackMessage>}
    {result && result.implants.length === 0 && <p className="field-help">{result.hidden_count ? "No implant you may see matches." : `No implant matches "${result.query}".`}</p>}
    {result && result.implants.length > 0 && <ul className="ipd-rows">{result.implants.map((row) => <li key={row.id} className="ipd-row">
      <div className="er-who"><strong>{row.patient.name}</strong><span>{row.patient.uhid}</span></div>
      <div className="er-who"><span>{row.quantity > 1 && `${row.quantity} × `}{row.name}{row.manufacturer && `, ${row.manufacturer}`}</span><span>{[row.batch_no && `Batch ${row.batch_no}`, row.serial_no && `Serial ${row.serial_no}`].filter(Boolean).join(", ")}</span></div>
      <div className="er-who"><span>{row.body_site}</span><span>{row.surgeon_name}, {formatHospitalDateTime(row.operated_at)}</span></div>
      <span>{reads ? <Link to={`/theatre/${row.operation_id}`}>{row.operation_number}</Link> : row.operation_number}</span>
    </li>)}</ul>}
  </Card>;
}
