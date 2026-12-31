import { useState } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Button, Card, SelectInput } from "../../shared/components/ui";
import { getLabPdf, writeLab, type CatalogueVersion, type LabPage, type Order } from "../laboratory/api";
import { LabList, LoadState, Status, useCommand, useLab } from "../laboratory/components";
import FindingView from "../microbiology/FindingView";
import type { Finding } from "../microbiology/presentation";
import type { Encounter } from "./api";
import "../laboratory/laboratory.css";

type IssuedReport = {
  id: string; number: number; report_number: string; accession: string; pdf_available: boolean;
  issued_snapshot: { results?: { test: string; specialist?: Finding; observations: { parameter: string; value: string; unit: string }[] }[] };
};

export default function LaboratoryPanel({ encounter }: { encounter: Encounter }) {
  const { user } = useAuth();
  const [revision, setRevision] = useState(0);
  const [create, setCreate] = useState(false);
  const [selected, setSelected] = useState<CatalogueVersion[]>([]);
  const command = useCommand();
  const [orderPage, setOrderPage] = useState(1);
  const [reportPage, setReportPage] = useState(1);
  const orders = useLab<LabPage<Order>>(`orders/?scope=clinical&encounter_id=${encounter.id}&page=${orderPage}`, false, revision);
  const reports = useLab<LabPage<IssuedReport>>(`orders/encounters/${encounter.id}/reports/?page=${reportPage}`, false, revision);
  const [opened, setOpened] = useState("");
  const detail = useLab<(Order & { specimen_statuses: string[] })>(opened ? `orders/${opened}/?scope=clinical` : null);
  return <Card className="lab-stack">
    <h2>Laboratory</h2>
    <p className="lab-muted">Synthetic orders and eligible issued reports for this treatment relationship.</p>
    {hasPermission(user, "laboratory.order_place") && <div>
      <Button variant="secondary" onClick={() => setCreate(!create)}>{create ? "Close order form" : "New synthetic order"}</Button>
    </div>}
    {create && <div className="lab-stack">
      <LabList<CatalogueVersion> title="Published tests and panels" path={`orders/encounters/${encounter.id}/catalogue/`}
>
        {test => <><strong>{test.name} · v{test.number}</strong><Button variant="secondary"
          disabled={selected.length >= 30 || selected.some(row => row.id === test.id || row.specialty) || Boolean(test.specialty && selected.length)}
          onClick={() => setSelected(rows => [...rows, test])}>Add</Button></>}
      </LabList>
      <form onSubmit={event => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        void command.run((signal, key) => writeLab<Order>("orders/", {
          encounter_id: encounter.id, patient_id: encounter.patient_id, priority: form.get("priority"),
          tests: selected.map(test => ({ test_version_id: test.id,
            optional_member_version_ids: String(form.get(test.id) ?? "").split(/[\s,]+/).filter(Boolean) })),
        }, signal, { key }), () => { setSelected([]); setCreate(false); setRevision(n => n + 1); });
      }}>
        {selected.map(test => <div className="lab-row" key={test.id}><span>{test.name}</span>
          {test.kind === "panel" && <label>Optional member version UUIDs <input name={test.id} /></label>}
          <Button type="button" variant="quiet" onClick={() => setSelected(rows => rows.filter(r => r.id !== test.id))}>Remove</Button>
        </div>)}
        {selected.some(test => test.specialty) && <p className="lab-muted">A culture or histopathology test is ordered on its own, because its final report takes longer.</p>}
        <label>Priority <SelectInput name="priority"><option value="routine">Routine</option><option value="urgent">Urgent</option></SelectInput></label>
        {command.message && <p role="alert">{command.message}</p>}
        <Button type="submit" disabled={!selected.length || command.busy}>Place synthetic order</Button>
      </form>
    </div>}
    <h3>Visit orders</h3>
    <LoadState state={orders}>{data => <div className="lab-rows">
      {!data.results.length && <p>No orders for this visit.</p>}
      {data.results.map(row => <div className="lab-row" key={row.id}><strong>{row.accession}</strong>
        <Status value={row.status} /><Button variant="secondary" onClick={() => setOpened(row.id)}>Processing details</Button></div>)}
      <div className="lab-actions">
        <Button variant="secondary" disabled={!data.previous} onClick={() => setOrderPage(n => n - 1)}>Previous</Button>
        <Button variant="secondary" disabled={!data.next} onClick={() => setOrderPage(n => n + 1)}>Next</Button>
      </div>
    </div>}</LoadState>
    {opened && <div><Button variant="quiet" onClick={() => setOpened("")}>Close details</Button>
      <LoadState state={detail}>{row => <p>{row.items?.map(item => item.test_name).join(", ")} · Specimens: {row.specimen_statuses.join(", ") || "Awaiting collection"}</p>}</LoadState>
      {detail.data && hasPermission(user, "laboratory.critical_ack") && <CriticalNotices accession={detail.data.accession} />}
    </div>}
    <h3>Issued reports</h3>
    <LoadState state={reports}>{data => <div className="lab-stack">
      {!data.results.length && <p>No eligible issued reports.</p>}
      {data.results.map(row => <ReportCard key={row.id} row={row} encounterId={encounter.id} />)}
      <div className="lab-actions">
        <Button variant="secondary" disabled={!data.previous} onClick={() => setReportPage(n => n - 1)}>Previous</Button>
        <Button variant="secondary" disabled={!data.next} onClick={() => setReportPage(n => n + 1)}>Next</Button>
      </div>
    </div>}</LoadState>
  </Card>;
}

function ReportCard({ row, encounterId }: { row: IssuedReport; encounterId: number }) {
  const command = useCommand();
  return <details className="lab-row"><summary>{row.report_number} · v{row.number} · {row.accession}</summary>
    {row.issued_snapshot.results?.map((result, i) => <div key={i}><strong>{result.test}</strong>
      {result.specialist ? <FindingView finding={result.specialist} />
        : result.observations.map((o, j) => <p key={j}>{o.parameter} · {o.value} {o.unit}</p>)}</div>)}
    {row.pdf_available && <Button disabled={command.busy} variant="secondary" onClick={() => {
      void command.run(signal => getLabPdf(`orders/encounters/${encounterId}/reports/${row.id}/pdf/`, signal), blob => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a"); a.href = url; a.download = `${row.report_number}-v${row.number}.pdf`; a.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      });
    }}>Download private PDF</Button>}
    {command.message && <p role="alert">{command.message}</p>}
  </details>;
}

function CriticalNotices({ accession }: { accession: string }) {
  const notices = useLab<LabPage<{ id: string; status: string }>>(
    `critical-notifications/?audience=recipient&accession=${encodeURIComponent(accession)}`
  );
  return <LoadState state={notices}>{data => <div>
    {data.results.map(notice => <p key={notice.id}>Critical notification · {notice.status.replaceAll("_", " ")}</p>)}
  </div>}</LoadState>;
}
