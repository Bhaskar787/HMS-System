import { useState } from "react";
import { Link } from "react-router-dom";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { PatientReferencePicker } from "../patients/components/PatientReferencePicker";
import { useAuth } from "../auth/AuthProvider";
import { labGrant } from "../auth/access";
import { type CatalogueVersion, type Order, writeLab } from "./api";
import { ConfirmCommand, LabList, LoadState, Status, dateTime, useCommand, useLab } from "./components";

export default function Orders() {
  const { user } = useAuth();
  const [picked, setPicked] = useState("");
  const [revision, setRevision] = useState(0);
  const [create, setCreate] = useState(false);
  const scope = labGrant(user, "clinical_read") ? "clinical" : "worklist";
  return <div className="lab-stack">
    {labGrant(user, "order_place") && <div><Button onClick={() => setCreate(value => !value)}>{create ? "Close new order" : "New synthetic order"}</Button></div>}
    {create && <OrderForm done={order => { setPicked(order.id); setCreate(false); setRevision(value => value + 1); }} />}
    {picked && <OrderDetails key={picked} id={picked} scope={scope} close={() => setPicked("")} changed={() => setRevision(value => value + 1)} />}
    <LabList<Order> title="Laboratory orders" path="orders/" base={{ scope }} refresh={revision}
      filters={[{ name: "accession", label: "Exact accession" }, { name: "priority", label: "Priority", choices: ["routine", "urgent"] },
        { name: "status", label: "Status", choices: ["submitted", "in_progress", "cancellation_requested", "cancelled"] }]}>
      {row => <><div><strong>{row.accession}</strong><div className="lab-muted">{dateTime(row.requested_at)} · {row.priority}</div></div>
        <Status value={row.status} /><Button variant="secondary" onClick={() => setPicked(row.id)}>Open order</Button></>}
    </LabList>
  </div>;
}

function OrderForm({ done }: { done: (order: Order) => void }) {
  const command = useCommand();
  const [patientId, setPatientId] = useState("");
  const [selected, setSelected] = useState<CatalogueVersion[]>([]);
  return <div className="lab-stack">
    <Card><h2>New synthetic order</h2>
      <form onSubmit={event => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const tests = selected.map(test => ({
          test_version_id: test.id,
          optional_member_version_ids: String(form.get(test.id) ?? "").split(/[\s,]+/).filter(Boolean),
        }));
        void command.run((signal, key) => writeLab<Order>("orders/", {
          patient_id: patientId, priority: form.get("priority"),
          clinical_context: form.get("clinical_context"), tests,
        }, signal, { key }), done);
      }}>
        <PatientReferencePicker value={patientId} onChange={setPatientId} />
        <div className="lab-fields">
          
          <label>Priority<SelectInput name="priority"><option value="routine">Routine</option><option value="urgent">Urgent</option></SelectInput></label>
          <label>Order context<TextInput name="clinical_context" maxLength={280} /></label>
        </div>
        <div className="lab-stack">{selected.map(test => <div className="lab-row" key={test.id}>
          <strong>{test.name} · v{test.number}</strong>
          {test.kind === "panel" && <label>Optional panel member version UUIDs<TextInput name={test.id} /></label>}
          <Button type="button" variant="quiet" onClick={() => setSelected(rows => rows.filter(row => row.id !== test.id))}>Remove</Button>
        </div>)}</div>
        {command.message && <p className="lab-error" role="alert">{command.message}</p>}
        <Button type="submit" disabled={command.busy || !patientId || selected.length === 0}>Place synthetic order</Button>
      </form>
    </Card>
    <LabList<CatalogueVersion> title="Orderable test versions" path="orders/orderable-tests/"
      filters={[{ name: "code", label: "Test code" }]}>
      {test => <><div><strong>{test.name}</strong><div className="lab-muted">{test.code} · v{test.number} · {test.kind}</div></div>
        <Button variant="secondary" disabled={selected.length >= 30 || selected.some(row => row.id === test.id)}
          onClick={() => setSelected(rows => [...rows, test])}>Add test</Button></>}
    </LabList>
  </div>;
}

function OrderDetails({ id, scope, changed, close }: { id: string; scope: string; changed: () => void; close: () => void }) {
  const state = useLab<Order>(`orders/${id}/?scope=${scope}`);
  const { user } = useAuth();
  const [action, setAction] = useState("");
  return <Card><div className="lab-actions"><h2>Order detail</h2><Button variant="quiet" onClick={close}>Close detail</Button></div>
    <LoadState state={state}>{row => <>
      <p><strong>{row.accession}</strong> · Revision {row.revision} · <Status value={row.status} /></p>
      <ul>{row.items?.map(item => <li key={item.id}>{item.test_code} · {item.test_name} · {item.ready_for_testing ? "Ready" : "Awaiting specimen"}</li>)}</ul>
      <div className="lab-actions">
        {scope === "clinical" && labGrant(user, "order_cancel_request") && ["submitted", "in_progress"].includes(row.status) &&
          <Button variant="secondary" onClick={() => setAction("request-cancellation")}>Request cancellation</Button>}
        {scope === "worklist" && labGrant(user, "order_disposition") && ["submitted", "cancellation_requested"].includes(row.status) &&
          <Button variant="secondary" onClick={() => setAction("cancel")}>Cancel early order</Button>}
        {labGrant(user, "report_prepare") && <Link to={`/laboratory/reports?order=${row.id}`}>Report preparation</Link>}
      </div>
      {action && <ConfirmCommand title={action === "cancel" ? "Cancel early order" : "Request cancellation"}
        choices={action === "request-cancellation" ? ["no_longer_needed", "entered_in_error", "duplicate_request"] : undefined}
        close={() => setAction("")} done={() => { setAction(""); changed(); state.refresh(); }}
        execute={(reason, signal, key) => writeLab(`orders/${id}/${action}/`, {
          expected_revision: row.revision, ...(reason ? { reason } : {}),
        }, signal, { key })} />}
    </>}</LoadState></Card>;
}
