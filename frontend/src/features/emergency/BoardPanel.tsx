import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, EmptyState, LoadingState } from "../../shared/components/ui";
import { errorText } from "../emr/api";
import { patientSexLabel } from "../patients/patientFormatting";
import { fetchBoard, type Board, type VisitRow } from "./api";
import { ageText, levelLabel, waitState } from "./presentation";

const POLL_MS = 15_000;

/** Live board: untriaged first, then by level, longest wait first (the server's order).
 * It reloads every 15 seconds and counts time against the server's clock in between. */
export default function BoardPanel() {
  const [board, setBoard] = useState<Board | null>(null);
  const [now, setNow] = useState(0);
  const [problem, setProblem] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    let offset: number | null = null;
    const load = () => fetchBoard()
      .then((data) => {
        if (!active) return;
        offset = Date.parse(data.now) - Date.now();
        setBoard(data); setNow(Date.parse(data.now)); setProblem("");
      })
      .catch((reason) => { if (active) setProblem(errorText(reason, "Could not load the board.")); });
    void load();
    const poll = window.setInterval(() => { if (!document.hidden) void load(); }, POLL_MS);
    const tick = window.setInterval(() => { if (offset !== null) setNow(Date.now() + offset); }, 5_000);
    const onVisible = () => { if (!document.hidden) void load(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      active = false;
      window.clearInterval(poll); window.clearInterval(tick);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [attempt]);

  if (!board) return problem
    ? <div className="er-stack"><FeedbackMessage kind="error">{problem}</FeedbackMessage>
      <div><Button type="button" variant="secondary" onClick={() => setAttempt(attempt + 1)}>Try again</Button></div></div>
    : <LoadingState label="Loading the board…" />;

  const late = board.visits.filter((visit) => waitState(visit, now).breached).length;
  return <div className="er-stack">
    {problem && <FeedbackMessage kind="error">The board is not updating, so times and patients may be out of date. {problem}</FeedbackMessage>}
    <dl className="er-counts">
      <div><dt>In the ER</dt><dd>{board.visits.length + board.hidden_count}</dd></div>
      <div><dt>Not triaged</dt><dd>{board.untriaged}</dd></div>
      <div className={late ? "er-late" : ""}><dt>Over target</dt><dd>{late}</dd></div>
    </dl>
    {board.hidden_count > 0 && <FeedbackMessage kind="notice">
      {board.hidden_count === 1 ? "1 more patient is" : `${board.hidden_count} more patients are`} in the ER, but your access does not include their record.
    </FeedbackMessage>}
    {board.visits.length === 0
      ? <EmptyState title="No patients on the board" description="Patients appear here as soon as they are registered." />
      : <ul className="er-board">{board.visits.map((visit) => <BoardRow key={visit.id} visit={visit} now={now} />)}</ul>}
  </div>;
}

function BoardRow({ visit, now }: { visit: VisitRow; now: number }) {
  const wait = waitState(visit, now);
  return <li className={`er-row er-level-${visit.level ?? 0} ${wait.breached ? "er-breached" : ""}`}>
    <span className="er-level">{levelLabel(visit.level)}</span>
    <div className="er-who">
      <strong><Link to={`/emergency/visits/${visit.id}`}>{visit.patient.name}</Link></strong>
      <span>{patientSexLabel(visit.patient.sex)}, {ageText(visit.patient.dob, visit.patient.dob_is_estimated, now)} · {visit.number}</span>
      <span>{visit.complaint}</span>
    </div>
    <div className="er-wait">
      <strong>{wait.seen ? `Seen after ${wait.waiting}` : `Waiting ${wait.waiting}`}</strong>
      {wait.target && <span className={wait.breached ? "er-over" : ""}>{wait.target}</span>}
    </div>
    <div className="er-place">
      <span>{visit.doctor_name || "No doctor yet"}</span>
      <span>{visit.bed ? `Bed ${visit.bed.code}` : "No bed"}</span>
    </div>
    {visit.is_unknown && <Badge tone="warning">Unidentified</Badge>}
  </li>;
}
