import { Button, Card } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { useAuth } from "../auth/AuthProvider";
import type { Receipt } from "../billing/api";
import { isZero, METHODS, RECEIPT_TITLES, rupees } from "../billing/presentation";

/** The paper for the patient. Printing it prints nothing else on the page. */
export function ReceiptSlip({ receipt, onClose }: { receipt: Receipt; onClose: () => void }) {
  const { user } = useAuth();
  return <Card className="er-stack bill-print" aria-label={RECEIPT_TITLES[receipt.kind]}>
    <p className="bill-only-print bill-total">{user?.facility_name}</p>
    <h2>{RECEIPT_TITLES[receipt.kind]} {receipt.number}</h2>
    <dl className="er-facts er-facts-row">
      <div><dt>Patient</dt><dd>{receipt.patient_name}, {receipt.patient_uhid}</dd></div>
      <div><dt>Amount</dt><dd className="bill-total">{rupees(receipt.amount)}</dd></div>
      <div><dt>Paid by</dt><dd>{receipt.tenders.map((row) => `${METHODS[row.method]} ${rupees(row.amount)}${row.reference && ` (${row.reference})`}`).join(", ")}</dd></div>
      {receipt.invoice_number && <div><dt>Invoice</dt><dd>{receipt.invoice_number}{!isZero(receipt.to_deposit) && !isZero(receipt.to_invoice) && `; ${rupees(receipt.to_deposit)} kept as deposit`}</dd></div>}
      {receipt.payer_name && <div><dt>Received from</dt><dd>{receipt.payer_name}</dd></div>}
      {receipt.note && <div><dt>Note</dt><dd>{receipt.note}</dd></div>}
      <div><dt>Time and cashier</dt><dd>{formatHospitalDateTime(receipt.created_at)}, {receipt.recorded_by_name}</dd></div>
    </dl>
    <div className="ipd-actions"><Button type="button" onClick={() => window.print()}>Print</Button>
      <Button type="button" variant="quiet" onClick={onClose}>Close</Button></div>
  </Card>;
}
