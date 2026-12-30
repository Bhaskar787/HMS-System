import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { accountPath } from "../billing/presentation";
import { Badge, Button, Card, EmptyState } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { clearSettlement, fetchLeaving, issueGatePass, type GatePass, type LeavingRow } from "./api";
import { LoadStatus, ReasonForm } from "./common";
import { useLoad, useSave } from "./hooks";
import { OUTCOMES, settlementText } from "./presentation";

/** Patients who left the ward and still need clearance or a gate pass. */
export default function LeavingPanel() {
  const { data, problem, reload } = useLoad(fetchLeaving, "Could not load patients.", true);
  const [issued, setIssued] = useState<{ row: LeavingRow; pass: GatePass } | null>(null);
  return <div className="er-stack">
    {issued && <GatePassSlip pass={issued.pass} name={issued.row.patient.name} uhid={issued.row.patient.uhid} number={issued.row.number} />}
    <p className="field-help">The gate pass opens when every charge is billed and the bill is paid or on approved credit.</p>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading patients…" />
    {data && (data.length === 0 ? <EmptyState title="Nobody is waiting" description="Patients appear here after the ward records that they are leaving." />
      : data.map((row) => <Leaving key={row.id} row={row} onCleared={reload} onIssued={(pass) => { setIssued({ row, pass }); reload(); }} />))}
  </div>;
}

function Leaving({ row, onCleared, onIssued }: { row: LeavingRow; onCleared: () => void; onIssued: (pass: GatePass) => void }) {
  const { user } = useAuth();
  const { busy, save, error } = useSave();
  return <Card className="er-stack">
    <div className="ipd-bar"><div className="er-who"><strong>{row.patient.name}</strong><span>{row.patient.uhid} · {row.number}</span>
      <span>{OUTCOMES[row.outcome]}{row.closed_at && `, ${formatHospitalDateTime(row.closed_at)}`}</span></div>
      <Badge tone={row.settlement.is_clear ? "success" : "warning"}>{row.settlement.is_clear ? "Bill cleared" : "Bill not cleared"}</Badge></div>
    <p>{settlementText(row.settlement)} {!row.settlement.is_clear && isModuleEnabled(user, "billing") && hasPermission(user, "billing.read") && <Link to={accountPath(row.patient.id)}>Open the account</Link>}</p>
    {row.charges.length > 0 && <div><h3>Charges waiting to be billed</h3>
        <ul className="er-history">{row.charges.map((charge) => <li key={charge.id}>{charge.description} × {Number(charge.quantity)}
          <span className="field-help">{charge.unit_price ? `NPR ${charge.unit_price} each` : "Priced by billing"}</span></li>)}</ul></div>}
    {error}
    {row.clearance && <p className="field-help">Exception by {row.clearance.recorded_by_name}: {row.clearance.reason}</p>}
    {!row.settlement.is_clear && hasPermission(user, "ipd.clear_settlement") && <ReasonForm label="Exception: why may the patient leave with an open bill?" action="Allow to leave" danger busy={busy}
        onSubmit={(reason) => void save(() => clearSettlement(row.id, reason)).then((done) => { if (done) onCleared(); })} />}
    {row.settlement.is_clear && hasPermission(user, "ipd.gate_pass") && <ReasonForm label="Who is the patient leaving with? (or self)" action="Issue gate pass" maxLength={200} busy={busy}
      onSubmit={(name) => void save(async () => onIssued(await issueGatePass(row.id, name)))} />}
  </Card>;
}

export function GatePassSlip({ pass, name, uhid, number }: { pass: GatePass; name: string; uhid: string; number: string }) {
  return <Card className="er-stack ipd-pass">
    <h2>Gate pass {pass.number}</h2>
    <dl className="er-facts er-facts-row">
      <div><dt>Patient</dt><dd>{name}, {uhid}</dd></div><div><dt>Admission</dt><dd>{number}</dd></div>
      <div><dt>Leaving with</dt><dd>{pass.released_to}</dd></div>
      <div><dt>Issued</dt><dd>{pass.recorded_by_name}, {formatHospitalDateTime(pass.created_at)}</dd></div>
    </dl>
    <div><Button type="button" variant="secondary" onClick={() => window.print()}>Print</Button></div>
  </Card>;
}
