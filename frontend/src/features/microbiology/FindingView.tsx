import { Badge } from "../../shared/components/ui";
import { CATEGORIES, headline, type Finding } from "./presentation";
import "./microbiology.css";

/** One culture or histopathology result, exactly as entered. Shown on the bench and in the doctor's visit. */
export default function FindingView({ finding }: { finding: Finding }) {
  return <div className="micro-finding">
    <p><strong>{headline(finding)}</strong> {finding.stage === "preliminary" && <Badge tone="warning">Final result to follow</Badge>}</p>
    {finding.amendment_reason && <p>Reason for the amendment: {finding.amendment_reason}</p>}
    {finding.isolates?.map((row, index) => <div key={index} className="micro-isolate">
      <p><strong>{row.organism}</strong>{row.quantity && ` · ${row.quantity}`}</p>
      {row.susceptibilities.length > 0 && <table>
        <thead><tr><th scope="col">Antibiotic</th><th scope="col">Result</th></tr></thead>
        <tbody>{row.susceptibilities.map((item) => <tr key={item.antibiotic_id}>
          <td>{item.antibiotic}</td><td><strong>{item.result}</strong> {CATEGORIES[item.result]}</td></tr>)}</tbody>
      </table>}
    </div>)}
    {finding.comment && <p className="micro-text">{finding.comment}</p>}
    {finding.kind === "histopathology" && <dl>
      <dt>Diagnosis</dt><dd>{finding.diagnosis}</dd>
      <dt>Gross examination</dt><dd>{finding.gross}</dd>
      <dt>Microscopy</dt><dd>{finding.microscopy}</dd>
      <dt>Blocks and slides</dt><dd>{finding.blocks?.map((row) => row.slides ? `${row.number}: ${row.slides}` : row.number).join("\n")}</dd>
      <dt>Reported by</dt><dd>{finding.reported_by}</dd>
    </dl>}
  </div>;
}
