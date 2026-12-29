import { useState } from "react";
import { Button, Card } from "../../shared/components/ui";
import { writeLab, type LabRow } from "./api";
import { ConfirmCommand, LabList, LoadState, Status, dateTime, useLab, words } from "./components";

const path = "analyzers/inbox/";

type Receipt = LabRow & {
  instrument_id: string;
  received_at: string;
  transport_status: string;
  review_status: string;
  review_number: number | null;
  imported: boolean;
};
type Attempt = LabRow & { number: number; status: string; reason: string; created_at: string };
type ReceiptDetail = Receipt & {
  review: Attempt | null;
  blocker: string;
  candidates: (LabRow & { parameter: string; value: string; unit: string; ordered_test_id: string })[];
  targets: { ordered_test_id: string; result_id: string; expected_revision: number }[];
};

function receiptStatus(receipt: Receipt) {
  return receipt.imported ? "imported" : receipt.review_number ? receipt.review_status : receipt.transport_status;
}

export default function AnalyzerInbox() {
  const [id, setId] = useState("");
  const [revision, setRevision] = useState(0);
  const [action, setAction] = useState<"validate" | "import">();
  const detail = useLab<ReceiptDetail>(id ? `${path}${id}/` : null, false, revision);
  function updated() { setAction(undefined); setRevision(value => value + 1); }
  return <div className="lab-stack">
    {id && <Card>
      <div className="lab-actions">
        <h2>Analyzer receipt</h2>
        <Button variant="quiet" onClick={() => { setId(""); setAction(undefined); }}>Close receipt</Button>
      </div>
      <LoadState state={detail}>{row => <>
        <p><Status value={receiptStatus(row)} /> · Received {dateTime(row.received_at)}</p>
        {row.review?.reason && <p>Validation outcome: {words(row.review.reason)}</p>}
        {row.blocker && <p className="lab-muted">Current blocker: {words(row.blocker)}</p>}
        {row.candidates.length > 0 && <div className="lab-rows">
          {row.candidates.map(candidate => <div className="lab-row" key={candidate.id}>
            <strong>{candidate.parameter}</strong><span>{candidate.value} {candidate.unit}</span>
          </div>)}
        </div>}
        <div className="lab-actions">
          {!row.imported && <Button variant="secondary" onClick={() => setAction("validate")}>
            {row.review ? "Revalidate receipt" : "Validate receipt"}
          </Button>}
          {row.targets.length > 0 && <Button onClick={() => setAction("import")}>Import into working results</Button>}
        </div>
        {action && <ConfirmCommand
          title={action === "import" ? "Import into working results" : "Validate synthetic receipt"}
          description={action === "import"
            ? "The working results will still require submission and independent review."
            : "This records a new validation attempt for the exact receipt."}
          close={() => setAction(undefined)} done={updated}
          execute={(_reason, signal) => writeLab(
            `${path}${row.id}/${action === "import" ? "import" : "reviews"}/`,
            { expected_review: row.review_number ?? 0, ...(action === "import" ? { targets: row.targets } : {}) },
            signal,
          )}
        />}
      </>}</LoadState>
      <LabList<Attempt> key={id} path={`${path}${id}/reviews/`} title="Validation history" refresh={revision}>
        {row => <><div><strong>Attempt {row.number}</strong><div>{dateTime(row.created_at)}</div></div>
          <Status value={row.status} />{row.reason && <span>{words(row.reason)}</span>}</>}
      </LabList>
    </Card>}
    <LabList<Receipt> title="Analyzer inbox" path={path} refresh={revision}
      filters={[{ name: "status", label: "Review status", choices: ["pending", "validated", "quarantined", "imported"] },
        { name: "instrument_id", label: "Instrument ID", maxLength: 36 }]}>
      {row => <><div><strong>Receipt {row.id}</strong><div>{dateTime(row.received_at)}</div></div>
        <Status value={receiptStatus(row)} />
        <Button variant="secondary" onClick={() => setId(row.id)}>Open receipt</Button></>}
    </LabList>
  </div>;
}
