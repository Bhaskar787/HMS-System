import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, SelectInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, labGrant } from "../auth/access";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { writeLab, type Confirmation } from "../laboratory/api";
import { Blockers, ConfirmCommand, TwoStepCommand, words } from "../laboratory/components";
import "../laboratory/laboratory.css";
import CultureForm from "./CultureForm";
import FindingView from "./FindingView";
import HistologyForm from "./HistologyForm";
import { fetchItem, fetchPeople, fetchSetup, startResult, type ItemDetail, type People, type Setup, type Version } from "./api";
import { nextStart, SPECIALTIES } from "./presentation";

const DECISIONS: Record<string, string> = { verify: "Verify", authorize: "Authorize", return: "Return for correction" };
const lab = (path: string, body: object) => writeLab(path, body, new AbortController().signal);

export default function ItemPanel({ id, close }: { id: string; close: () => void }) {
  const load = useCallback(async () => {
    const [detail, people, setup] = await Promise.all([fetchItem(id), fetchPeople(), fetchSetup()]);
    return { detail, people, setup };
  }, [id]);
  const { data, problem, reload } = useLoad(load, "Could not load this test.");
  return <Card className="er-stack">
    <div className="ipd-bar"><h2>{data ? `${data.detail.item.test_name} · ${data.detail.item.accession}` : "Test"}</h2>
      <Button type="button" variant="quiet" onClick={close}>Back to the worklist</Button></div>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading this test…" />
    {data && <Work key={`${data.detail.item.work_revision}:${data.detail.results[0]?.id}:${data.detail.results[0]?.revision}:${data.detail.results[0]?.state}`}
      {...data} reload={reload} />}
  </Card>;
}

function Work({ detail, people, setup, reload }: { detail: ItemDetail; people: People; setup: Setup; reload: () => void }) {
  const { user } = useAuth();
  const { item, results } = detail;
  const latest = results.at(0);
  const { busy, save, error } = useSave();
  const [submitting, setSubmitting] = useState(false);
  const [assignee, setAssignee] = useState("");
  const canEnter = hasPermission(user, "microbiology.write") && labGrant(user, "result_enter");
  const mine = item.assigned_to_id !== null && item.assigned_to_id === people.my_practitioner_id;
  const owner = people.technologists.find((person) => person.id === item.assigned_to_id)?.name;
  const start = item.ready_for_testing ? nextStart(latest) : null;
  const editing = latest?.state === "working" && !latest.invalidated_by_id;
  const run = (task: () => Promise<unknown>) => void save(task).then((ok) => { if (ok) reload(); });

  return <>
    <p>{SPECIALTIES[item.specialty]} · {words(item.workflow_status)} · {item.assigned_to_id ? `Assigned to ${owner ?? "a colleague"}` : "Not assigned"}</p>
    {!item.ready_for_testing && <p className="field-help">The laboratory has not accepted the specimen yet.</p>}
    {error}
    <div className="ipd-actions">
      {canEnter && item.ready_for_testing && !item.assigned_to_id && <Button type="button" disabled={busy}
        onClick={() => run(() => lab(`items/${item.id}/claim/`, { expected_revision: item.work_revision }))}>Take this test</Button>}
      {canEnter && mine && start && <Button type="button" disabled={busy} onClick={() => run(() => startResult(item.id, item.work_revision))}>{start}</Button>}
      {labGrant(user, "report_prepare") && <Link to={`/laboratory/reports?order=${item.order_id}`}>Prepare and issue the report</Link>}
    </div>
    {labGrant(user, "worklist_assign") && item.ready_for_testing && !["submitted", "verified"].includes(latest?.state ?? "") &&
      <form className="er-inline-form" onSubmit={(event) => {
        event.preventDefault();
        run(() => lab(`items/${item.id}/reassign/`, { expected_revision: item.work_revision, assignee_id: Number(assignee) }));
      }}>
        <label>{item.assigned_to_id ? "Move to another technologist" : "Assign to a technologist"}<SelectInput required value={assignee} onChange={(event) => setAssignee(event.target.value)}>
          <option value="">{people.technologists.length ? "Choose" : "No registered technologist"}</option>
          {people.technologists.filter((person) => person.id !== item.assigned_to_id).map((person) => <option key={person.id} value={person.id}>{person.name}</option>)}
        </SelectInput></label>
        <Button type="submit" variant="secondary" disabled={busy || !assignee}>Assign</Button>
      </form>}

    {editing && latest && canEnter && mine && <>
      {item.specialty === "culture"
        ? <CultureForm result={latest} before={results.at(1)} setup={setup} onSaved={reload} />
        : <HistologyForm result={latest} before={results.at(1)} pathologists={people.pathologists} onSaved={reload} />}
      {latest.finding && <div><Button type="button" variant="secondary" disabled={busy} onClick={() => setSubmitting(true)}>Send what is saved for verification</Button></div>}
    </>}
    {editing && !(canEnter && mine) && <p className="field-help">This version is still being entered.</p>}
    {submitting && latest && <ConfirmCommand title="Send for verification" description="The saved result is sealed. Another technologist verifies it, then a pathologist authorizes it."
      close={() => setSubmitting(false)} done={() => { setSubmitting(false); reload(); }}
      execute={(_reason, signal) => writeLab(`results/${latest.id}/submit/`, { expected_revision: latest.revision }, signal)} />}

    {results.length > 0 && <><h3>Versions</h3>
      <ul className="micro-versions">{results.map((row) => <li key={row.id}><VersionCard row={row} reload={reload} /></li>)}</ul></>}
  </>;
}

function VersionCard({ row, reload }: { row: Version; reload: () => void }) {
  const [action, setAction] = useState("");
  const base = { expected_revision: row.revision, expected_review_version: row.review_version };
  const root = `results/${row.id}/`;
  const done = () => { setAction(""); reload(); };
  return <>
    <div className="ipd-bar"><strong>Version {row.number}</strong>
      <Badge tone={row.invalidated_by_id ? "warning" : row.state === "authorized" ? "success" : "neutral"}>{row.invalidated_by_id ? "specimen invalidated" : words(row.state)}</Badge></div>
    <span className="field-help">Entered by {row.entered_by} · started {formatHospitalDateTime(row.created_at)}</span>
    {row.finding ? <FindingView finding={row.finding} /> : <span className="field-help">Nothing saved yet.</span>}
    {row.state !== "working" && row.state !== "authorized" && <Blockers reasons={row.blocking_reasons} />}
    {row.available_actions.some((name) => DECISIONS[name]) && <div className="ipd-actions">
      {row.available_actions.filter((name) => DECISIONS[name]).map((name) =>
        <Button key={name} type="button" variant={name === "return" ? "secondary" : "primary"} onClick={() => setAction(name)}>{DECISIONS[name]}</Button>)}
    </div>}
    {action === "authorize" && <TwoStepCommand title="Authorize result" close={() => setAction("")} done={done}
      preview={(_reason, signal) => writeLab<Confirmation>(`${root}authorize/preview/`, base, signal)}
      commit={(_reason, confirmation, signal, key) => writeLab(`${root}authorize/`, { ...base, confirmed: true, confirmation }, signal, { key })} />}
    {action && action !== "authorize" && <ConfirmCommand title={DECISIONS[action]} close={() => setAction("")} done={done}
      choices={action === "return" ? ["synthetic_value_check", "synthetic_context_check"] : undefined}
      execute={(reason, signal, key) => writeLab(`${root}${action}/`, { ...base, ...(reason ? { reason } : {}) }, signal, { key })} />}
  </>;
}
