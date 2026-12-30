import { useState } from "react";
import { Link } from "react-router-dom";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { useAuth } from "../auth/AuthProvider";
import { routes } from "../../app/routePaths";
import { canOpenMicrobiology, labGrant } from "../auth/access";
import { type BenchItem, type LabPage, type Observation, type Parameter, type Result, type Sample, writeLab } from "./api";
import { Blockers, ConfirmCommand, History, LabList, LoadState, Status, useCommand, useLab, words } from "./components";

const workflow = ["awaiting_collection", "awaiting_receipt", "awaiting_specimen_acceptance", "recollection_required",
  "ready_for_testing", "result_entry_in_progress", "submitted_for_verification", "independently_verified", "clinically_authorized", "returned_for_correction"];
const writable = ["none", "working", "returned", "invalidated"];

export default function Worklist() {
  const { user } = useAuth();
  const [item, setItem] = useState("");
  const [revision, setRevision] = useState(0);
  return <div className="lab-stack">
    {item && <Bench key={item} id={item} changed={() => setRevision(value => value + 1)} close={() => setItem("")} />}
    <LabList<BenchItem> path="worklists/" title="Result worklist" refresh={revision}
      filters={[{ name: "accession", label: "Exact accession" }, { name: "workflow_status", label: "Workflow", choices: workflow },
        { name: "priority", label: "Priority", choices: ["routine", "urgent"] }, { name: "receipt_date", label: "Receipt date", type: "date" }]}>
      {row => <><div><strong>{row.accession} · {row.test_code}</strong><div className="lab-muted">{row.assigned_to_id ? `Practitioner ${row.assigned_to_id}` : "Unassigned"}</div></div>
        <Status value={row.workflow_status} />{row.specialty
          ? canOpenMicrobiology(user) && <Link className="button button-secondary" to={`${routes.microbiology}?item=${row.id}`}>Open in microbiology</Link>
          : <Button variant="secondary" onClick={() => setItem(row.id)}>Open bench item</Button>}</>}
    </LabList>
  </div>;
}

function Bench({ id, close, changed }: { id: string; close: () => void; changed: () => void }) {
  const { user } = useAuth();
  const [history, setHistory] = useState("");
  const [revision, setRevision] = useState(0);
  const [claimed, setClaimed] = useState(false);
  const command = useCommand();
  const state = useLab<BenchItem>(`items/${id}/`, false, revision);
  const results = useLab<LabPage<Result>>(`items/${id}/results/?page_size=1`, false, revision);
  function reload() { setRevision(value => value + 1); changed(); }
  return <Card><div className="lab-actions"><h2>Bench item</h2><Button variant="quiet" onClick={close}>Close bench item</Button></div>
    <LoadState state={state}>{item => <div className="lab-stack">
      <p><strong>{item.accession} · {item.test_code}</strong> · <Status value={item.workflow_status} /> · Assignment revision {item.work_revision}</p>
      <LoadState state={results}>{page => {
        const result = page.results[0];
        const canEnter = labGrant(user, "result_enter") && item.ready_for_testing && writable.includes(item.result_status);
        return <>
          <div className="lab-actions">
            {canEnter && !item.assigned_to_id && <Button disabled={command.busy} onClick={() =>
              void command.run(signal => writeLab(`items/${id}/claim/`, { expected_revision: item.work_revision }, signal), () => { setClaimed(true); reload(); })}>Claim work</Button>}
            {canEnter && item.assigned_to_id && (!result || result.invalidated_by_id || result.state === "returned") &&
              <Button disabled={command.busy} onClick={() => void command.run(signal => writeLab(`items/${id}/results/`, {
                expected_revision: item.work_revision,
              }, signal), reload)}>{result ? "Start correction revision" : "Start result entry"}</Button>}
            {claimed && <span className="lab-muted">Claim recorded</span>}
            {labGrant(user, "report_prepare") && <Link to={`/laboratory/reports?order=${item.order_id}`}>Report preparation</Link>}
          </div>
          {item.ready_for_testing && writable.includes(item.result_status) && labGrant(user, "worklist_assign") &&
            <form className="lab-filters" onSubmit={event => {
              event.preventDefault();
              const form = new FormData(event.currentTarget);
              void command.run(signal => writeLab(`items/${id}/reassign/`, {
                expected_revision: item.work_revision, assignee_id: Number(form.get("assignee")),
              }, signal), reload);
            }}><label>Eligible technologist practitioner ID<TextInput name="assignee" type="number" min={1} required /></label>
              <Button type="submit" variant="secondary" disabled={command.busy}>Assign work</Button></form>}
          {command.message && <div role="alert" className="lab-error">{command.message} <Button variant="quiet" onClick={reload}>Reload item</Button></div>}
          {canEnter && result?.state === "working" && result.entered_by_id === user?.id && !result.invalidated_by_id &&
            <ResultEditor key={result.id + ":" + result.revision} result={result} item={item} updated={reload} />}
          {result && <LabList<Result> key={revision} title="Result revisions" path={`items/${id}/results/`}>
            {row => <><div>Version {row.number} · Revision {row.revision}</div><Status value={row.invalidated_by_id ? "invalidated" : row.state} />
              <Button variant="secondary" onClick={() => setHistory(row.id)}>Decision history</Button></>}
          </LabList>}
          {history && <History key={history + revision} title="Result decision history" path={`results/${history}/reviews/`} />}
        </>;
      }}</LoadState>
    </div>}</LoadState>
  </Card>;
}

function observationInput(form: FormData, parameter: Parameter, samples: Sample[]) {
  const prefix = parameter.id;
  if (form.get(prefix + ":unavailable")) return { parameter_id: prefix, unavailable_reason: "synthetic_unavailable" };
  const value = String(form.get(prefix + ":value") ?? "");
  if (!value.trim()) return null;
  const field = { decimal: "numeric_value", coded: "coded_value", text: "text_value" }[parameter.value_type];
  if (!field) return null;
  const selected = form.getAll(prefix + ":sample").map(String);
  return {
    parameter_id: prefix, [field]: value,
    ...(parameter.value_type === "decimal" && parameter.unit_id ? { unit_id: parameter.unit_id } : {}),
    sample_assignment_ids: samples.length === 1 ? [samples[0].id] : selected,
  };
}

function ResultEditor({ result, item, updated }: { result: Result; item: BenchItem; updated: () => void }) {
  const command = useCommand();
  const [submit, setSubmit] = useState(false);
  const [dirty, setDirty] = useState(false);
  const parameters = item.parameters ?? [];
  const samples = item.accepted_samples ?? [];
  return <section><h3>Result version {result.number} · Revision {result.revision}</h3>
    <form onChange={() => setDirty(true)} onSubmit={event => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      const observations = parameters.map(parameter => observationInput(form, parameter, samples)).filter(Boolean);
      void command.run(signal => writeLab(`results/${result.id}/`, {
        expected_revision: result.revision, observations,
      }, signal, { method: "PATCH" }), updated);
    }}>
      <div className="lab-stack">{parameters.map(parameter => <ObservationField key={parameter.id} parameter={parameter}
        saved={result.observations.find(observation => observation.parameter_id === parameter.id)} samples={samples} />)}</div>
      {command.message && <p className="lab-error" role="alert">{command.message}</p>}
      <div className="lab-actions"><Button type="submit" disabled={!dirty || command.busy || Boolean(command.message?.startsWith("The record changed"))}>Save observations</Button>
        <Button type="button" variant="secondary" disabled={dirty || command.busy || !result.observations.length} onClick={() => setSubmit(true)}>Submit for verification</Button></div>
    </form>
    {submit && <ConfirmCommand title="Submit for verification" description={`Seal version ${result.number}, revision ${result.revision}.`}
      close={() => setSubmit(false)} done={() => { setSubmit(false); updated(); }}
      execute={(_reason, signal) => writeLab(`results/${result.id}/submit/`, { expected_revision: result.revision }, signal)} />}
  </section>;
}

function ObservationField({ parameter, saved, samples }: { parameter: Parameter; saved?: Observation; samples: Sample[] }) {
  const [unavailable, setUnavailable] = useState(Boolean(saved?.unavailable_reason));
  const name = parameter.id + ":value";
  if (saved?.analyzer_imported) return <fieldset className="lab-stack">
    <legend>{parameter.name} · Analyzer import</legend>
    <span>{saved.numeric_literal || saved.coded_value || saved.text_value}</span>
    <Blockers reasons={saved.reference_status === "matched" ? [] : [saved.reference_status]} />
  </fieldset>;
  return <fieldset className="lab-stack"><legend>{parameter.name} · {words(parameter.value_type)}{parameter.required ? " · Required" : ""}</legend>
    {parameter.value_type === "coded"
      ? <label>Value<SelectInput name={name} defaultValue={saved?.coded_value ?? ""} disabled={unavailable}>
        <option value="">Choose a code</option>{parameter.allowed_values.map(code => <option key={code}>{code}</option>)}</SelectInput></label>
      : <label>Value<TextInput name={name} inputMode={parameter.value_type === "decimal" ? "decimal" : "text"}
        pattern={parameter.value_type === "decimal" ? "-?[0-9]{1,12}(\\.[0-9]{1,8})?" : undefined}
        maxLength={parameter.value_type === "decimal" ? 22 : 1000} autoComplete="off" disabled={unavailable}
        defaultValue={saved?.numeric_literal || saved?.text_value || ""} /></label>}
    <label><input type="checkbox" name={parameter.id + ":unavailable"} checked={unavailable}
      onChange={event => setUnavailable(event.target.checked)} /> Synthetic value unavailable</label>
    {samples.length > 1 && <div className="lab-choices">{samples.map(sample => <label key={sample.id}>
      <input type="checkbox" disabled={unavailable} name={parameter.id + ":sample"} value={sample.id}
        defaultChecked={saved?.samples.some(link => link.id === sample.id)} />{sample.specimen_type} · {sample.collected_at}</label>)}</div>}
    {saved && <Blockers reasons={saved.reference_status === "matched" ? [] : [saved.reference_status]} />}
  </fieldset>;
}
