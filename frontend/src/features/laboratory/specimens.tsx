import { useEffect, useState } from "react";
import { Button, SelectInput, TextInput } from "../../shared/components/ui";
import { type LabRow, writeLab } from "./api";
import { useCommand, words } from "./components";

export type Specimen = LabRow & { accession: string; barcode: string; status: string; revision: number; specimen_type: string; container_type: string; receiving_eligible: boolean; assignments: (LabRow & { requirement_code: string })[] };
export type SpecimenReply = { specimen: Specimen };
type Label = { svg: string; specimen_revision: number };

export function Scan({ scope, found }: { scope: "collection" | "receiving"; found: (row: Specimen) => void }) {
  const cmd = useCommand();
  return <form className="lab-filters" onSubmit={event => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void cmd.run(signal => writeLab<Specimen>("specimens/lookup/", { barcode: String(data.get("barcode")).trim().toUpperCase(), scope }, signal), found);
  }}>
    <label>Specimen barcode<TextInput name="barcode" autoComplete="off" required minLength={24} maxLength={24} /></label>
    <Button type="submit" variant="secondary" disabled={cmd.busy}>Find specimen</Button>
    {cmd.message && <p role="alert" className="lab-error">{cmd.message}</p>}
  </form>;
}

export function LabelPrint({ specimen }: { specimen: Specimen }) {
  const cmd = useCommand();
  const [revision, setRevision] = useState(specimen.revision);
  const [label, setLabel] = useState<Label>();
  const [reprint, setReprint] = useState(false);
  const [reason, setReason] = useState("damaged_label");
  const [preview, setPreview] = useState("");
  useEffect(() => {
    if (!label) return;
    const url = URL.createObjectURL(new Blob([label.svg], { type: "image/svg+xml" }));
    // Decode in an image context, which does not execute SVG scripts.
    const image = new Image();
    image.onload = () => setPreview(url);
    image.src = url;
    return () => { image.onload = null; URL.revokeObjectURL(url); };
  }, [label]);
  function issue() {
    void cmd.run((signal, key) => writeLab<Label>(`specimens/${specimen.id}/label/${reprint ? "reprint/" : ""}`,
      { expected_revision: revision, ...(reprint ? { reason } : {}) }, signal, { key }), result => {
      setLabel(result); setRevision(result.specimen_revision); setReprint(true);
    });
  }
  return <div className="lab-stack">
    <div className="lab-actions">
      <label><input type="checkbox" checked={reprint} onChange={event => setReprint(event.target.checked)} /> Reprint an issued label</label>
      {reprint && <SelectInput aria-label="Label reprint reason" value={reason} onChange={event => setReason(event.target.value)}>
        {["damaged_label", "output_failure", "replacement_copy"].map(value => <option key={value} value={value}>{words(value)}</option>)}
      </SelectInput>}
      <Button onClick={issue} disabled={cmd.busy}>{reprint ? "Request label reprint" : "Issue barcode label"}</Button>
    </div>
    {cmd.message && <p className="lab-error" role="alert">{cmd.message}</p>}
    {preview && <div className="lab-label-print"><img className="lab-label" src={preview} alt="Synthetic Code 39 specimen label" />
      <Button variant="secondary" onClick={() => window.print()}>Print barcode label</Button></div>}
  </div>;
}
