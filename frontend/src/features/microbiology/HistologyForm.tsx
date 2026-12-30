import { useState } from "react";
import { toast } from "sonner";
import { Button, SelectInput, TextInput } from "../../shared/components/ui";
import { useSave } from "../ipd/hooks";
import { saveFinding, type Person, type Version } from "./api";

const PARTS = [["gross", "Gross examination", 10000], ["microscopy", "Microscopy", 10000], ["diagnosis", "Diagnosis", 5000]] as const;

export default function HistologyForm({ result, before, pathologists, onSaved }: {
  result: Version; before?: Version; pathologists: Person[]; onSaved: () => void;
}) {
  const source = result.finding ?? before?.finding;
  const amending = result.follow_up === "amendment";
  const [form, setForm] = useState({
    gross: source?.gross ?? "", microscopy: source?.microscopy ?? "", diagnosis: source?.diagnosis ?? "",
    reported_by_id: String(source?.reported_by_id ?? ""), blocks: source?.blocks ?? [{ number: "", slides: "" }],
    amendment_reason: amending ? result.finding?.amendment_reason ?? "" : "",
  });
  const { busy, save, error } = useSave();
  const set = (change: Partial<typeof form>) => setForm((current) => ({ ...current, ...change }));
  const block = (index: number, change: Partial<{ number: string; slides: string }>) =>
    set({ blocks: form.blocks.map((row, at) => at === index ? { ...row, ...change } : row) });

  return <form className="er-stack micro-form" onSubmit={(event) => {
    event.preventDefault();
    void save(() => saveFinding(result, "histopathology", { ...form, reported_by_id: Number(form.reported_by_id) }))
      .then((ok) => { if (ok) { toast.success("Saved. Not sent yet."); onSaved(); } });
  }}>
    <h3>{amending ? "Amend the report" : "Histopathology report"}</h3>
    {!result.finding && source && <p className="field-help">Filled in from the version before. Change what is different.</p>}
    {amending && <label>Reason for the amendment<TextInput required maxLength={500} value={form.amendment_reason} onChange={(event) => set({ amendment_reason: event.target.value })} /></label>}
    {PARTS.map(([key, label, limit]) => <label key={key}>{label}<textarea className="text-input" required rows={key === "diagnosis" ? 3 : 5} maxLength={limit}
      value={form[key]} onChange={(event) => set({ [key]: event.target.value })} /></label>)}
    <fieldset className="micro-draft"><legend>Blocks and slides</legend>
      {form.blocks.map((row, index) => <div key={index} className="micro-block">
        <label>Block number<TextInput required maxLength={40} value={row.number} onChange={(event) => block(index, { number: event.target.value })} /></label>
        <label>Slide numbers (optional)<TextInput maxLength={200} value={row.slides} onChange={(event) => block(index, { slides: event.target.value })} /></label>
        <Button type="button" variant="quiet" disabled={form.blocks.length === 1} onClick={() => set({ blocks: form.blocks.filter((_, at) => at !== index) })}>Remove</Button>
      </div>)}
      <div><Button type="button" variant="secondary" onClick={() => set({ blocks: [...form.blocks, { number: "", slides: "" }] })}>Add a block</Button></div>
    </fieldset>
    <label>Pathologist who read the slides<SelectInput required value={form.reported_by_id} onChange={(event) => set({ reported_by_id: event.target.value })}>
      <option value="">{pathologists.length ? "Choose" : "No registered pathologist"}</option>
      {pathologists.map((person) => <option key={person.id} value={person.id}>{person.name}</option>)}</SelectInput>
      <span className="field-help">A different pathologist authorizes the report.</span></label>
    {error}
    <div><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save report"}</Button></div>
  </form>;
}
