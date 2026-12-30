import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button, Card, TextInput } from "../../shared/components/ui";
import { useAuth } from "../auth/AuthProvider";
import { labGrant } from "../auth/access";
import { getLabPdf, type Confirmation, type Eligibility, type LabRow, writeLab } from "./api";
import { Blockers, ConfirmCommand, History, LabList, LoadState, Status, TwoStepCommand, useCommand, useLab } from "./components";

type Report = LabRow & { number: string; accession: string; latest_version: number; artifact_status: string };
type Version = LabRow & Eligibility & { report_id: string; number: number; eligible: boolean; artifact: { attempt: number; status: string } | null;
  lifecycle: Eligibility & { state: string; sequence: number; disclosure_authorized: boolean };
  snapshot?: { report: string; accession: string };
  results?: { test: string; result_number: number; sealed_revision: number; verified_by: string; authorized_by: string }[] };
type Readiness = { expected_order_revision: number; can_prepare: boolean; blockers: string[] };
const captions: Record<string, string> = { generate: "Generate private PDF", issue: "Issue report", disclose: "Clear for patient portal", amend: "Register amendment", withdraw: "Withdraw report" };
const isUuid = (input: string) => /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(input);

export default function Reports() {
  const { user } = useAuth();
  const [params] = useSearchParams();
  const routed = params.get("order") ?? "";
  const [entered, setEntered] = useState<string>();
  const order = entered ?? (isUuid(routed) ? routed : "");
  const [report, setReport] = useState("");
  const [version, setVersion] = useState("");
  const [revision, setRevision] = useState(0);
  const [prepare, setPrepare] = useState(false);
  const readiness = useLab<Readiness>(order && labGrant(user, "report_prepare") ? `orders/${order}/reports/` : null, false, revision);
  function changed() { setRevision(value => value + 1); }
  return <div className="lab-stack">
    {labGrant(user, "report_prepare") && <Card><h2>Report preparation</h2>
      <form className="lab-filters" key={routed} onSubmit={event => {
        event.preventDefault();
        const value = String(new FormData(event.currentTarget).get("order")).trim();
        if (isUuid(value)) setEntered(value);
      }}><label>Laboratory order UUID<TextInput name="order" defaultValue={order} required pattern="[0-9a-fA-F-]{36}" /></label>
        <Button variant="secondary" type="submit">Check order readiness</Button></form>
      <LoadState state={readiness}>{data => <>
        <Blockers reasons={data.blockers} />
        {data.can_prepare && <Button onClick={() => setPrepare(true)}>Prepare report</Button>}
        {prepare && <ConfirmCommand title="Prepare report" description={`Seal the authorized results at order revision ${data.expected_order_revision}.`}
          close={() => setPrepare(false)} done={() => { setPrepare(false); changed(); }}
          execute={async (_reason, signal, key) => {
            const row = await writeLab<Version>(`orders/${order}/reports/`, { expected_order_revision: data.expected_order_revision }, signal, { key });
            if (!signal.aborted) { setVersion(row.id); setReport(row.report_id); }
          }} />}
      </>}</LoadState></Card>}
    {version && <ReportVersion key={version + ":" + revision} id={version} changed={changed} close={() => setVersion("")} />}
    {report && labGrant(user, "report_internal_read") && <LabList<Version> key={"versions:" + report} refresh={revision}
      path={`reports/${report}/versions/`} title="Report versions">
      {row => <><strong>Version {row.number}</strong><Status value={row.eligible ? row.artifact?.status ?? "prepared" : "ineligible"} />
        <Button variant="secondary" onClick={() => setVersion(row.id)}>Open report version</Button></>}
    </LabList>}
    {report && labGrant(user, "report_history") && <History key={"history:" + report + ":" + revision}
      path={`reports/${report}/lifecycle-history/`} title="Protected publication history" />}
    {labGrant(user, "report_internal_read") && <LabList<Report> path="reports/" title="Report worklist" refresh={revision}
      filters={[{ name: "accession", label: "Exact accession" }, { name: "report_number", label: "Exact report number" },
        { name: "artifact_status", label: "PDF status", choices: ["pending", "ready", "failed"] }]}>
      {row => <><div><strong>{row.number}</strong><div>{row.accession} · Latest version {row.latest_version}</div></div>
        <Status value={row.artifact_status} /><Button variant="secondary" onClick={() => { setReport(row.id); setVersion(""); }}>Open reports</Button></>}
    </LabList>}
  </div>;
}

function ReportVersion({ id, changed, close }: { id: string; changed: () => void; close: () => void }) {
  const [focusRevision, setFocusRevision] = useState(0);
  const state = useLab<Version>(`report-versions/${id}/`, false, focusRevision);
  const [action, setAction] = useState("");
  const [pdf, setPdf] = useState<Blob>();
  const [url, setUrl] = useState("");
  const command = useCommand();
  useEffect(() => {
    if (!pdf) return;
    const objectUrl = URL.createObjectURL(pdf);
    const frame = requestAnimationFrame(() => setUrl(objectUrl));
    return () => { cancelAnimationFrame(frame); URL.revokeObjectURL(objectUrl); };
  }, [pdf]);
  useEffect(() => {
    function clear() { setPdf(undefined); setUrl(""); setFocusRevision(value => value + 1); }
    window.addEventListener("focus", clear);
    return () => window.removeEventListener("focus", clear);
  }, []);
  function done() { setAction(""); changed(); }
  const root = `report-versions/${id}/`;
  return <Card><div className="lab-actions"><h2>Exact report version</h2><Button variant="quiet" onClick={close}>Close version</Button></div>
    <LoadState state={state}>{row => {
      const lifecycle = row.lifecycle;
      const base = { expected_version: row.number, expected_sequence: lifecycle.sequence };
      return <>
        <p>{row.snapshot?.report} · Version {row.number} · <Status value={lifecycle.state} /> · Sequence {lifecycle.sequence}</p>
        {lifecycle.disclosure_authorized && <p>Disclosed to the eligible synthetic patient portal.</p>}
        <Blockers reasons={[...new Set([...row.blocking_reasons, ...lifecycle.blocking_reasons])]} />
        <div className="lab-rows">{row.results?.map(result => <div className="lab-row" key={result.test + result.result_number}>
          <strong>{result.test}</strong><span>Result v{result.result_number} · Revision {result.sealed_revision}</span>
          <span>Verified by {result.verified_by} · Authorized by {result.authorized_by}</span>
        </div>)}</div>
        <div className="lab-actions">
          {[...row.available_actions, ...lifecycle.available_actions].filter(name => captions[name]).map(name =>
            <Button variant="secondary" key={name} onClick={() => setAction(name)}>{captions[name]}</Button>)}
          {row.available_actions.includes("download") && <Button variant="secondary" disabled={command.busy} onClick={() => {
            if (pdf) { setPdf(undefined); setUrl(""); }
            else void command.run(signal => getLabPdf(root + "pdf/", signal), setPdf);
          }}>{pdf ? "Close PDF preview" : "Preview private PDF"}</Button>}
        </div>
        {command.message && <p role="alert" className="lab-error">{command.message}</p>}
        {url && <iframe className="lab-preview" title="Private synthetic laboratory report" src={url} referrerPolicy="no-referrer" />}
        {action === "withdraw" && <TwoStepCommand title={captions[action]} choices={["synthetic_safety_hold", "synthetic_identity_hold"]}
          close={() => setAction("")} done={done}
          preview={(reason, signal) => writeLab<Confirmation>(root + "withdraw/preview/", { ...base, reason }, signal)}
          commit={(reason, confirmation, signal, key) => writeLab(root + "withdraw/", { ...base, reason, confirmation, confirmed: true }, signal, { key })} />}
        {action && action !== "withdraw" && <ConfirmCommand title={captions[action]} close={() => setAction("")} done={done}
          description={`Report version ${row.number} · Publication sequence ${lifecycle.sequence}`}
          execute={(_reason, signal, key) => {
            if (action === "generate") return writeLab(root + "generate/", { expected_version: row.number, expected_attempt: row.artifact?.attempt ?? 0 }, signal, { key });
            if (action === "amend") return writeLab(`reports/${row.report_id}/amendments/`, { ...base, version_id: id, reason: "synthetic_correction" }, signal, { key });
            return writeLab(root + (action === "issue" ? "issue/" : "disclose-to-portal/"),
              { ...base, reason: action === "issue" ? "synthetic_issue" : "synthetic_disclosure_review" }, signal, { key });
          }} />}
      </>;
    }}</LoadState>
  </Card>;
}
