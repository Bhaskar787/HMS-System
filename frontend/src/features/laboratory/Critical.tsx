import { useState } from "react";
import { Button, Card, SelectInput } from "../../shared/components/ui";
import { useAuth } from "../auth/AuthProvider";
import { labGrant } from "../auth/access";
import { type LabRow, writeLab } from "./api";
import { ConfirmCommand, History, LabList, LoadState, Status, useLab, words } from "./components";

type Notice = LabRow & { accession: string; status: string; sequence: number; sealed_revision: number; assessment: string; responsible_clinician_id: number | null; available_actions: string[] };

export default function Critical() {
  const { user } = useAuth();
  const notify = labGrant(user, "critical_notify");
  const acknowledge = labGrant(user, "critical_ack");
  const [selection, setSelection] = useState("");
  const audience = selection || (notify ? "laboratory" : "recipient");
  const [id, setId] = useState("");
  const [revision, setRevision] = useState(0);
  const [action, setAction] = useState("");
  const detail = useLab<Notice>(id ? `critical-notifications/${id}/?audience=${audience}` : null, false, revision);
  return <div className="lab-stack">
    {notify && acknowledge && <label>Communication inbox<SelectInput value={audience} onChange={event => {
      setSelection(event.target.value); setId("");
    }}><option value="laboratory">Laboratory</option><option value="recipient">Doctor recipient</option></SelectInput></label>}
    {id && <Card><div className="lab-actions"><h2>Critical communication</h2><Button variant="quiet" onClick={() => setId("")}>Close notification</Button></div>
      <LoadState state={detail}>{row => <>
        <p>{row.accession} · <Status value={row.status} /> · {words(row.assessment)}</p>
        <p className="lab-muted">Synthetic in-app communication · Exact revision {row.sealed_revision} · Sequence {row.sequence}</p>
        <div className="lab-actions">{row.available_actions.map(value => <Button key={value} variant="secondary" onClick={() => setAction(value)}>
          {value === "communicate" ? "Record synthetic communication" : "Acknowledge communication"}
        </Button>)}</div>
        {action && <ConfirmCommand title={action === "communicate" ? "Record synthetic communication" : "Acknowledge communication"}
          choices={action === "communicate" ? ["delivered", "failed"] : undefined}
          close={() => setAction("")} done={() => { setAction(""); setRevision(value => value + 1); }}
          execute={(scenario, signal, key) => writeLab(`critical-notifications/${row.id}/${action}/`, {
            expected_revision: row.sealed_revision, expected_sequence: row.sequence, ...(scenario ? { scenario } : {}),
          }, signal, { key })} />}
      </>}</LoadState>
      <History key={id + ":" + revision} title="Communication history" path={`critical-notifications/${id}/history/?audience=${audience}`} />
    </Card>}
    <LabList<Notice> key={audience} title={audience === "laboratory" ? "Laboratory notifications" : "Doctor acknowledgment inbox"}
      path="critical-notifications/" base={{ audience }} refresh={revision}
      filters={[{ name: "accession", label: "Exact accession" }, { name: "created_from", label: "Created from", type: "date" },
        { name: "created_through", label: "Created through", type: "date" }]}>
      {row => <><div><strong>{row.accession}</strong><div className="lab-muted">{words(row.assessment)}</div></div><Status value={row.status} />
        <Button variant="secondary" onClick={() => setId(row.id)}>Open notification</Button></>}
    </LabList>
  </div>;
}
