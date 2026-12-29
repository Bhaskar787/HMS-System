import { useState } from "react";
import { Button, Card } from "../../shared/components/ui";
import { writeLab } from "./api";
import { ConfirmCommand, History, LabList, Status } from "./components";
import { Scan, type Specimen, type SpecimenReply } from "./specimens";

const commands = {
  receive: { title: "Receive specimen", reasons: undefined },
  accept: { title: "Accept specimen", reasons: undefined },
  reject: { title: "Reject specimen", reasons: ["synthetic_rejection", "synthetic_identity_hold"] },
  recollect: { title: "Request recollection", reasons: undefined },
  invalidate: { title: "Invalidate specimen", reasons: ["synthetic_invalidation", "synthetic_identity_hold"] },
};
type Action = keyof typeof commands;

export default function Receiving() {
  const [specimen, setSpecimen] = useState<Specimen>();
  const [action, setAction] = useState<Action>();
  const [revision, setRevision] = useState(0);
  const available: Action[] = specimen?.receiving_eligible ? ["receive"] : specimen?.status === "received" ? ["accept", "reject"] :
    specimen?.status === "accepted" ? ["invalidate"] : ["rejected", "invalidated"].includes(specimen?.status ?? "") ? ["recollect"] : [];
  return <div className="lab-stack">
    <Card><h2>Scan in the performing department</h2><Scan scope="receiving" found={setSpecimen} />
      {specimen && <>
        <p><strong>{specimen.accession}</strong> · {specimen.barcode} · <Status value={specimen.status} /></p>
        <p className="lab-muted">{specimen.specimen_type} / {specimen.container_type} · Revision {specimen.revision}</p>
        <div className="lab-actions">{available.map(choice => <Button key={choice} variant="secondary" onClick={() => setAction(choice)}>{commands[choice].title}</Button>)}
          <Button variant="quiet" onClick={() => setSpecimen(undefined)}>Close specimen</Button></div>
      </>}
    </Card>
    {specimen && <History key={specimen.id + ":" + revision} path={`specimens/${specimen.id}/history/`} title="Specimen custody history" />}
    {specimen && action && <ConfirmCommand title={commands[action].title} choices={commands[action].reasons}
      close={() => setAction(undefined)} danger={action === "invalidate" || action === "reject"}
      done={() => { setAction(undefined); setRevision(value => value + 1); }}
      execute={async (reason, signal, key) => {
        const reply = await writeLab<SpecimenReply>(`specimens/${specimen.id}/${action}/`,
          { expected_revision: specimen.revision, ...(reason ? { reason } : {}) }, signal, { key });
        if (!signal.aborted) setSpecimen(reply.specimen);
      }} />}
    <LabList<Specimen> path="receiving/" title="Receiving worklist" refresh={revision}
      filters={[{ name: "status", label: "Status", choices: ["collected", "received", "accepted", "rejected", "invalidated"] }]}>
      {row => <><div><strong>{row.accession}</strong><div>{row.barcode}</div></div><Status value={row.status} />
        <Button variant="secondary" onClick={() => setSpecimen(row)}>Open specimen</Button></>}
    </LabList>
  </div>;
}
