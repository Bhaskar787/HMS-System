import { useCallback, useState } from "react";
import { toast } from "sonner";
import { Button, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { fetchParticulars, saveParticulars, type ParticularsFields } from "./api";
import { LoadStatus } from "./common";
import { useLoad, useSave } from "./hooks";
import { NO_PARTICULARS } from "./presentation";

export function ParticularsFieldset({ value, onChange }: { value: ParticularsFields; onChange: (value: ParticularsFields) => void }) {
  const set = (change: Partial<ParticularsFields>) => onChange({ ...value, ...change });
  const signed = value.consent_treatment || value.consent_share_information || value.consent_estimate;
  return <div className="er-stack">
    <div className="form-grid">
      <label>Attendant or guardian<TextInput maxLength={200} value={value.attendant_name} onChange={(event) => set({ attendant_name: event.target.value })} /></label>
      <label>Relation to the patient<TextInput maxLength={60} value={value.attendant_relation} onChange={(event) => set({ attendant_relation: event.target.value })} /></label>
      <label>Attendant's phone<TextInput type="tel" maxLength={20} value={value.attendant_phone} onChange={(event) => set({ attendant_phone: event.target.value })} /></label>
      <label>Cost estimate in NPR (typed by staff)<TextInput type="number" min="0.01" step="0.01" required={value.consent_estimate} value={value.estimate_amount ?? ""}
        onChange={(event) => set({ estimate_amount: event.target.value || null })} /></label>
      <label>What the estimate covers<TextInput maxLength={500} value={value.estimate_note} onChange={(event) => set({ estimate_note: event.target.value })} /></label>
      <label>Consent signed by<TextInput maxLength={200} required={signed} value={value.consent_by} onChange={(event) => set({ consent_by: event.target.value })} /></label>
    </div>
    <div>
      <label className="check-option"><input type="checkbox" checked={value.consent_treatment} onChange={(event) => set({ consent_treatment: event.target.checked })} />Consents to treatment</label>
      <label className="check-option"><input type="checkbox" checked={value.consent_share_information} onChange={(event) => set({ consent_share_information: event.target.checked })} />Consents to sharing information with the attendant</label>
      <label className="check-option"><input type="checkbox" checked={value.consent_estimate} onChange={(event) => set({ consent_estimate: event.target.checked })} />The estimate was explained and accepted</label>
    </div>
  </div>;
}

/** Attendant, consent and estimate. Saving adds a version; earlier ones stay. */
export default function ParticularsCard({ admissionId, canEdit }: { admissionId: string; canEdit: boolean }) {
  const fetcher = useCallback(() => fetchParticulars(admissionId), [admissionId]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load attendant and consent.");
  const [form, setForm] = useState<ParticularsFields | null>(null);
  const { busy, save, error } = useSave();
  const latest = data?.[0];
  const consents = latest ? [latest.consent_treatment && "treatment", latest.consent_share_information && "sharing information", latest.consent_estimate && "the estimate"].filter(Boolean) : [];

  function edit() {
    setForm(latest ? Object.fromEntries(Object.keys(NO_PARTICULARS).map((key) => [key, latest[key as keyof ParticularsFields]])) as ParticularsFields : NO_PARTICULARS);
  }

  return <section className="card er-stack" aria-label="Attendant, consent and estimate">
    <h2>Attendant, consent and estimate</h2>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading…" />
    {data && !form && (latest ? <dl className="er-facts er-facts-row">
      <div><dt>Attendant</dt><dd>{latest.attendant_name || "Not recorded"}{latest.attendant_relation && `, ${latest.attendant_relation}`}{latest.attendant_phone && `, ${latest.attendant_phone}`}</dd></div>
      <div><dt>Consent</dt><dd>{consents.length ? `To ${consents.join(", ")}; signed by ${latest.consent_by}` : "None recorded"}</dd></div>
      <div><dt>Estimate</dt><dd>{latest.estimate_amount ? `NPR ${latest.estimate_amount}` : "None recorded"}{latest.estimate_note && ` (${latest.estimate_note})`}</dd></div>
      <div><dt>Recorded</dt><dd>{latest.recorded_by_name}, {formatHospitalDateTime(latest.created_at)}{data.length > 1 && ` (version ${data.length})`}</dd></div>
    </dl> : <p className="field-help">Nothing recorded yet.</p>)}
    {data && canEdit && !form && <div><Button type="button" variant="secondary" onClick={edit}>{latest ? "Update" : "Record"}</Button></div>}
    {form && <form className="er-stack" onSubmit={(event) => {
      event.preventDefault();
      void save(() => saveParticulars(admissionId, form)).then((done) => { if (done) { setForm(null); reload(); toast.success("Saved. Earlier versions are kept."); } });
    }}>
      <ParticularsFieldset value={form} onChange={setForm} />
      {error}
      <div className="ipd-actions"><Button type="submit" disabled={busy}>Save</Button>
        <Button type="button" variant="quiet" disabled={busy} onClick={() => setForm(null)}>Cancel</Button></div>
    </form>}
  </section>;
}
