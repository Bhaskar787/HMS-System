import { useState } from "react";
import { Link } from "react-router-dom";
import { routes } from "../../app/routePaths";
import { Button, Card } from "../../shared/components/ui";
import { type BenchItem, type Confirmation, type Eligibility, type LabRow, type Result, writeLab } from "./api";
import { Blockers, ConfirmCommand, History, LabList, LoadState, Status, TwoStepCommand, useLab, words } from "./components";

type QueueResult = LabRow & Eligibility & { accession: string; test_code: string; state: string; number: number };
const labels: Record<string, string> = { verify: "Verify independently", return: "Return for correction", authorize: "Authorize result" };

export default function Review() {
  const [id, setId] = useState("");
  const [revision, setRevision] = useState(0);
  return <div className="lab-stack">
    {id && <ResultReview key={id} id={id} revision={revision}
      changed={() => setRevision(value => value + 1)} close={() => setId("")} />}
    <LabList<QueueResult> path="review-worklist/" title="Independent review and authorization" refresh={revision}
      filters={[{ name: "accession", label: "Exact accession" }, { name: "status", label: "Result status", choices: ["submitted", "verified", "authorized", "returned", "invalidated"] },
        { name: "submitted_from", label: "Submitted from", type: "date" }, { name: "submitted_through", label: "Submitted through", type: "date" }]}>
      {row => <><div><strong>{row.accession} · {row.test_code}</strong><p className="lab-muted">Result version {row.number}</p></div>
        <Status value={row.state} /><Button variant="secondary" onClick={() => setId(row.id)}>Review result</Button></>}
    </LabList>
  </div>;
}

function ResultReview({ id, revision, changed, close }: { id: string; revision: number; changed: () => void; close: () => void }) {
  const state = useLab<Result>(`results/${id}/`, false, revision);
  const item = useLab<BenchItem>(state.data ? `items/${state.data.ordered_test_id}/` : null);
  const [action, setAction] = useState("");
  function done() { setAction(""); changed(); }
  return <Card><div className="lab-actions"><h2>Review exact result revision</h2><Button variant="quiet" onClick={close}>Close review</Button></div>
    <LoadState state={state}>{row => {
      const base = { expected_revision: row.revision, expected_review_version: row.review_version };
      return <>
        <p>Version {row.number} · Sealed revision {row.revision} · Decision sequence {row.review_version} · <Status value={row.state} /></p>
        <LoadState state={item}>{detail => <div className="lab-rows">
          {row.observations.map(observation => <div className="lab-row" key={observation.parameter_id}>
            <strong>{detail.parameters?.find(parameter => parameter.id === observation.parameter_id)?.name ?? "Observation"}</strong>
            <span>{observation.numeric_literal || observation.coded_value || observation.text_value || words(observation.unavailable_reason)}
              {observation.analyzer_imported && " · Analyzer import"}</span>
            <span className="lab-muted">{words(observation.reference_status)} · {observation.samples.length} linked specimens</span>
          </div>)}
          {detail.specialty && <p>This line is only a summary. <Link to={`${routes.microbiology}?item=${row.ordered_test_id}`}>Read the full findings and decide in microbiology</Link></p>}
          <div className="lab-actions">{!detail.specialty && row.available_actions.filter(name => labels[name]).map(name =>
            <Button key={name} variant="secondary" onClick={() => setAction(name)}>{labels[name]}</Button>)}</div>
        </div>}</LoadState>
        <Blockers reasons={row.blocking_reasons} />
        <History key={revision} title="Review decisions" path={`results/${id}/reviews/`} />
        {action === "authorize" && <TwoStepCommand title={labels[action]} close={() => setAction("")} done={done}
          preview={(_reason, signal) => writeLab<Confirmation>(`results/${id}/authorize/preview/`, base, signal)}
          commit={(_reason, confirmation, signal, key) => writeLab(`results/${id}/authorize/`, { ...base, confirmed: true, confirmation }, signal, { key })} />}
        {action && action !== "authorize" && <ConfirmCommand title={labels[action]} close={() => setAction("")} done={done}
          choices={action === "return" ? ["synthetic_value_check", "synthetic_context_check"] : undefined}
          execute={(reason, signal, key) => writeLab(`results/${id}/${action}/`, { ...base, ...(reason ? { reason } : {}) }, signal, { key })} />}
      </>;
    }}</LoadState>
  </Card>;
}
