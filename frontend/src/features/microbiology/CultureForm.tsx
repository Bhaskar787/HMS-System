import { useState } from "react";
import { toast } from "sonner";
import { Button, SelectInput, TextInput } from "../../shared/components/ui";
import { useSave } from "../ipd/hooks";
import { saveFinding, type Setup, type Version } from "./api";
import { CATEGORIES, choices, cultureBody, cultureDraft, type Category, type CultureDraft, type IsolateDraft } from "./presentation";

const EMPTY: IsolateDraft = { organism_id: "", quantity: "", results: {} };

export default function CultureForm({ result, before, setup, onSaved }: { result: Version; before?: Version; setup: Setup; onSaved: () => void }) {
  const source = result.finding ?? before?.finding ?? null;
  const [draft, setDraft] = useState<CultureDraft>(() => cultureDraft(source, result.follow_up));
  const { busy, save, error } = useSave();
  const set = (change: Partial<CultureDraft>) => setDraft((current) => ({ ...current, ...change }));
  const change = (index: number, next: Partial<IsolateDraft>) =>
    set({ isolates: draft.isolates.map((row, at) => at === index ? { ...row, ...next } : row) });
  const amending = result.follow_up === "amendment";
  const organisms = choices(setup.organisms, source?.isolates?.map((row) => row.organism_id) ?? []);
  const drugs = choices(setup.antibiotics, source?.isolates?.flatMap((row) => row.susceptibilities.map((item) => item.antibiotic_id)) ?? []);

  return <form className="er-stack micro-form" onSubmit={(event) => {
    event.preventDefault();
    void save(() => saveFinding(result, "culture", cultureBody(draft))).then((ok) => { if (ok) { toast.success("Saved. Not sent yet."); onSaved(); } });
  }}>
    <h3>{amending ? "Amend the final result" : result.follow_up ? "Next reading" : "Culture result"}</h3>
    {!result.finding && source && <p className="field-help">Filled in from the version before. Change what is different.</p>}
    <div className="form-grid">
      <label>Reading<SelectInput value={draft.stage} disabled={amending} onChange={(event) => set({ stage: event.target.value as CultureDraft["stage"] })}>
        <option value="preliminary">Preliminary: more to follow</option><option value="final">Final</option></SelectInput></label>
      <label>Growth<SelectInput value={draft.growth} onChange={(event) => {
        const growth = event.target.value as CultureDraft["growth"];
        set({ growth, isolates: growth === "growth" && !draft.isolates.length && draft.stage === "final" ? [EMPTY] : draft.isolates });
      }}><option value="no_growth">No growth</option><option value="growth">Growth</option></SelectInput></label>
      {amending && <label>Reason for the amendment<TextInput required maxLength={500} value={draft.amendment_reason} onChange={(event) => set({ amendment_reason: event.target.value })} /></label>}
    </div>
    {draft.growth === "growth" && organisms.length === 0 && <p className="field-help">The hospital has no organisms on its list yet. A pathologist or an administrator adds them.</p>}
    {draft.growth === "growth" && draft.isolates.map((row, index) => <fieldset key={index} className="micro-draft">
      <legend>Organism {index + 1}</legend>
      <div className="form-grid">
        <label>Organism<SelectInput required value={row.organism_id} onChange={(event) => change(index, { organism_id: event.target.value })}>
          <option value="">Choose</option>{organisms.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</SelectInput></label>
        <label>Amount of growth (optional)<TextInput maxLength={120} value={row.quantity} onChange={(event) => change(index, { quantity: event.target.value })} /></label>
      </div>
      {drugs.length > 0 && <div className="micro-drugs">{drugs.map((drug) => <label key={drug.id}>{drug.name}
        <SelectInput value={row.results[drug.id] ?? ""} onChange={(event) => change(index, { results: { ...row.results, [drug.id]: event.target.value as Category | "" } })}>
          <option value="">Not tested</option>{Object.entries(CATEGORIES).map(([key, label]) => <option key={key} value={key}>{key} · {label}</option>)}</SelectInput></label>)}</div>}
      <div><Button type="button" variant="quiet" onClick={() => set({ isolates: draft.isolates.filter((_, at) => at !== index) })}>Remove this organism</Button></div>
    </fieldset>)}
    {draft.growth === "growth" && draft.isolates.length < 10 && organisms.length > 0 && <div><Button type="button" variant="secondary"
      onClick={() => set({ isolates: [...draft.isolates, EMPTY] })}>Add an organism</Button></div>}
    <label>Comment (optional)<textarea className="text-input" rows={2} maxLength={1000} value={draft.comment} onChange={(event) => set({ comment: event.target.value })} /></label>
    {error}
    <div><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save result"}</Button></div>
  </form>;
}
