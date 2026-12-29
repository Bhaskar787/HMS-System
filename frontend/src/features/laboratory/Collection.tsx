import { useState } from "react";
import { Button, Card, TextInput } from "../../shared/components/ui";
import { type LabRow, writeLab } from "./api";
import { LabList, Status, useCommand } from "./components";
import { LabelPrint, Scan, type Specimen, type SpecimenReply } from "./specimens";

type Slot = { ordered_test_id: string; requirement_id: string; test_code: string; requirement_code: string; specimen_type: string; container_type: string; sharing_group: string; replaces_assignment_id: string | null };
type Task = LabRow & { accession: string; revision: number; status: string; patient_name: string; patient_uhid: string; requirements: Slot[] };
const slotKey = (slot: Slot) => slot.ordered_test_id + ":" + slot.requirement_id;

export default function Collection() {
  const [task, setTask] = useState<Task>();
  const [specimen, setSpecimen] = useState<Specimen>();
  const [revision, setRevision] = useState(0);
  return <div className="lab-stack">
    <Card><h2>Find a collected specimen</h2><Scan scope="collection" found={setSpecimen} />
      {specimen && <><p>{specimen.accession} · {specimen.barcode} · <Status value={specimen.status} /></p>
        {specimen.status === "collected" && <LabelPrint key={`${specimen.id}:${specimen.revision}`} specimen={specimen} />}</>}
    </Card>
    {task && <Collect key={task.id + ":" + task.revision} task={task} close={() => setTask(undefined)} collected={row => {
      setSpecimen(row); setTask(undefined); setRevision(value => value + 1);
    }} />}
    <LabList<Task> path="collection/" title="Collection and recollection tasks" refresh={revision}
      filters={[{ name: "order_id", label: "Exact order UUID" }]}>
      {row => <><div><strong>{row.accession}</strong><div>{row.patient_name} · {row.patient_uhid}</div></div>
        <span>{row.requirements.length} specimen requirements</span>
        <Button variant="secondary" onClick={() => setTask(row)}>Open collection</Button></>}
    </LabList>
  </div>;
}

function Collect({ task, close, collected }: { task: Task; close: () => void; collected: (row: Specimen) => void }) {
  const cmd = useCommand();
  const [keys, setKeys] = useState<string[]>([]);
  const selected = task.requirements.filter(slot => keys.includes(slotKey(slot)));
  const first = selected[0];
  return <Card><h2>Collect specimen for {task.accession}</h2>
    <p>{task.patient_name} · {task.patient_uhid} · Revision {task.revision}</p>
    <form onSubmit={event => {
      event.preventDefault();
      if (!first) return;
      const data = new FormData(event.currentTarget);
      void cmd.run((signal, key) => writeLab<SpecimenReply>(`orders/${task.id}/collect/`, {
        expected_revision: task.revision, confirmed_uhid: data.get("uhid"), confirmed_patient_name: data.get("patient"),
        specimen_type: first.specimen_type, container_type: first.container_type,
        assignments: selected.map(({ ordered_test_id, requirement_id }) => ({ ordered_test_id, requirement_id })),
      }, signal, { key }), reply => collected(reply.specimen));
    }}>
      <fieldset className="lab-choices"><legend>Requirements for this specimen</legend>
        {task.requirements.map(slot => {
          const value = slotKey(slot);
          const compatible = !first || keys.includes(value) || (first.sharing_group && first.sharing_group === slot.sharing_group &&
            first.specimen_type === slot.specimen_type && first.container_type === slot.container_type);
          return <label key={value}><input type="checkbox" checked={keys.includes(value)} disabled={!compatible}
            onChange={event => setKeys(current => event.target.checked ? [...current, value] : current.filter(key => key !== value))} />
            <span>{slot.test_code} · {slot.requirement_code} · {slot.specimen_type}/{slot.container_type}{slot.replaces_assignment_id ? " · Recollection" : ""}</span></label>;
        })}
      </fieldset>
      <div className="lab-fields">
        <label>Confirm patient UHID<TextInput name="uhid" autoComplete="off" required /></label>
        <label>Confirm patient name<TextInput name="patient" autoComplete="off" required /></label>
      </div>
      {cmd.message && <p role="alert" className="lab-error">{cmd.message}</p>}
      <div className="lab-actions"><Button type="button" variant="secondary" onClick={close}>Close collection</Button>
        <Button type="submit" disabled={!first || cmd.busy || Boolean(cmd.message?.startsWith("The record changed"))}>Record collection</Button></div>
    </form>
  </Card>;
}
