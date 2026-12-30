import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { addPayer, addTax, changePayer, fetchSetup, retireTax, saveSettings, type PayerKind, type SettingsFields, type Setup } from "./api";
import { PAYER_KINDS, taxText } from "./presentation";

/** Seller details, limits, taxes and payers. Nothing is preset: the hospital decides each of them. */
export default function RulesPanel() {
  const { data, setData, problem, reload } = useLoad(fetchSetup, "Could not load the billing rules.");
  const { busy, save, error } = useSave();
  const run = async (task: () => Promise<unknown>) => { const done = await save(task); if (done) reload(); return done; };
  if (!data) return <LoadStatus data={data} problem={problem} reload={reload} label="Loading rules…" />;
  return <div className="er-stack">
    <LoadStatus data={data} problem={problem} reload={reload} label="" />
    <SettingsCard key={data.settings?.created_at ?? "new"} setup={data} onSaved={setData} />
    {error}
    <Card className="er-stack"><h2>Taxes</h2>
      {data.taxes.length === 0 ? <p className="field-help">No tax yet. Add a rate only if some services are taxed; each service says which tax applies.</p>
        : <ul className="er-results">{data.taxes.map((row) => <li key={row.id}><span>{taxText(row)}</span>
          {row.is_active ? <Button type="button" variant="quiet" className="button-sm" disabled={busy} onClick={() => void run(() => retireTax(row.id))}>Stop using</Button> : <Badge>Out of use</Badge>}</li>)}</ul>}
      <TaxForm busy={busy} onAdd={(body) => run(() => addTax(body))} />
    </Card>
    <Card className="er-stack"><h2>Payers</h2>
      <p className="field-help">Schemes, insurers and companies with their own prices, or that pay later. The patient owes the bill until a credit is approved.</p>
      {data.payers.length > 0 && <ul className="er-results">{data.payers.map((row) => <li key={row.id}><span><strong>{row.name}</strong> {row.code} · {PAYER_KINDS[row.kind]}{row.tax_number && ` · PAN ${row.tax_number}`}</span>
        <span className="ipd-actions">{!row.is_active && <Badge>Out of use</Badge>}<Button type="button" variant="quiet" className="button-sm" disabled={busy}
          onClick={() => void run(() => changePayer(row.id, { is_active: !row.is_active }))}>{row.is_active ? "Stop using" : "Use again"}</Button></span></li>)}</ul>}
      <PayerForm busy={busy} onAdd={(body) => run(() => addPayer(body))} />
    </Card>
  </div>;
}

function SettingsCard({ setup, onSaved }: { setup: Setup; onSaved: (setup: Setup) => void }) {
  const { settings } = setup;
  const [form, setForm] = useState({
    legal_name: settings?.legal_name ?? "", address: settings?.address ?? "", tax_number: settings?.tax_number ?? "",
    medicine_tax: settings ? settings.medicine_tax_id ?? "none" : "", discount: settings?.discount_limit_percent ?? "", refund: settings?.refund_limit ?? "",
    low: settings?.low_deposit_level ?? "",
  });
  const { busy, save, error } = useSave();
  const field = (name: keyof typeof form, label: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) =>
    <label>{label}<TextInput required {...props} value={form[name]} onChange={(event) => setForm({ ...form, [name]: event.target.value })} /></label>;
  function submit(event: FormEvent) {
    event.preventDefault();
    const body: SettingsFields = {
      legal_name: form.legal_name, address: form.address, tax_number: form.tax_number, medicine_tax_id: form.medicine_tax === "none" ? null : form.medicine_tax,
      discount_limit_percent: form.discount, refund_limit: form.refund, low_deposit_level: form.low || null,
    };
    void save(async () => { onSaved(await saveSettings(body)); toast.success("Billing rules saved."); });
  }
  return <Card className="er-stack"><h2>Billing rules</h2>
    {settings ? <p className="field-help">Saved by {settings.recorded_by_name}, {formatHospitalDateTime(settings.created_at)}. Invoices already issued keep the rules they were made under.</p>
      : <FeedbackMessage kind="notice">No invoice can be finalised until these rules are saved. The system does not assume any of them.</FeedbackMessage>}
    <form className="er-stack" onSubmit={submit}><div className="bill-form">
      {field("legal_name", "Hospital name on the invoice", { maxLength: 200 })}{field("address", "Address on the invoice", { maxLength: 250 })}
      {field("tax_number", "PAN or VAT number", { maxLength: 20 })}
      <label>Tax on medicines<SelectInput required value={form.medicine_tax} onChange={(event) => setForm({ ...form, medicine_tax: event.target.value })}><option value="">Choose</option><option value="none">Not taxed</option>
        {setup.taxes.filter((row) => row.is_active || row.id === settings?.medicine_tax_id).map((row) => <option key={row.id} value={row.id}>{taxText(row)}</option>)}</SelectInput></label>
      {field("discount", "Largest discount without approval (% of the bill)", { inputMode: "decimal" })}
      {field("refund", "Largest refund without approval (Rs per patient per day)", { inputMode: "decimal" })}
      {field("low", "Warn when an inpatient's deposit leaves less than (Rs, empty for no warning)", { inputMode: "decimal", required: false })}
    </div>{error}<div><Button type="submit" disabled={busy}>Save rules</Button></div></form>
  </Card>;
}

function TaxForm({ busy, onAdd }: { busy: boolean; onAdd: (body: { name: string; rate: string; is_inclusive: boolean }) => Promise<boolean> }) {
  const [form, setForm] = useState({ name: "", rate: "", way: "" });
  return <form className="er-inline-form" onSubmit={(event) => { event.preventDefault();
    void onAdd({ name: form.name, rate: form.rate, is_inclusive: form.way === "inside" }).then((done) => { if (done) setForm({ name: "", rate: "", way: "" }); }); }}>
    <label>Tax name<TextInput required maxLength={60} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} /></label>
    <label>Rate (%)<TextInput required inputMode="decimal" value={form.rate} onChange={(event) => setForm({ ...form, rate: event.target.value })} /></label>
    <label>Prices are entered<SelectInput required value={form.way} onChange={(event) => setForm({ ...form, way: event.target.value })}><option value="">Choose</option>
      <option value="outside">Without this tax; it is added</option><option value="inside">With this tax inside</option></SelectInput></label>
    <Button type="submit" variant="secondary" disabled={busy}>Add tax</Button>
  </form>;
}

function PayerForm({ busy, onAdd }: { busy: boolean; onAdd: (body: { code: string; name: string; kind: PayerKind; tax_number: string }) => Promise<boolean> }) {
  const empty = { code: "", name: "", kind: "", tax_number: "" };
  const [form, setForm] = useState(empty);
  return <form className="er-inline-form" onSubmit={(event) => { event.preventDefault();
    void onAdd({ ...form, kind: form.kind as PayerKind }).then((done) => { if (done) setForm(empty); }); }}>
    <label>Code<TextInput required maxLength={20} value={form.code} onChange={(event) => setForm({ ...form, code: event.target.value })} /></label>
    <label>Name<TextInput required maxLength={160} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} /></label>
    <label>Kind<SelectInput required value={form.kind} onChange={(event) => setForm({ ...form, kind: event.target.value })}><option value="">Choose</option>
      {Object.entries(PAYER_KINDS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</SelectInput></label>
    <label>PAN (optional)<TextInput maxLength={20} value={form.tax_number} onChange={(event) => setForm({ ...form, tax_number: event.target.value })} /></label>
    <Button type="submit" variant="secondary" disabled={busy}>Add payer</Button>
  </form>;
}
