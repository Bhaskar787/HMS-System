import { useCallback, useState, type FormEvent } from "react";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, EmptyState, SelectInput, TextInput } from "../../shared/components/ui";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import {
  addPrice, addService, changeService, fetchPrices, fetchServices, fetchSetup, fetchUnpriced, savePackage, type Head, type PackageItem, type Service, type Setup,
} from "./api";
import { HEADS, paisa, rupees, taxText } from "./presentation";

type Draft = { code: string; name: string; hasPrice: boolean };

/** What the hospital charges for. Prices are the hospital's own; codes on waiting charges without a price come first. */
export default function PricesPanel({ canChange }: { canChange: boolean }) {
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [open, setOpen] = useState("");
  const fetcher = useCallback(() => Promise.all([fetchServices(query), fetchUnpriced(), fetchSetup()]), [query]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load the price list.");
  const [services, unpriced, setup] = data ?? [];
  function price(code: string, name: string, hasPrice: boolean) {
    const known = services?.find((row) => row.code === code);
    if (known) setOpen(known.id);
    else { setDraft({ code, name, hasPrice }); window.scrollTo({ top: 0 }); }
  }
  return <div className="er-stack">
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading the price list…" />
    {canChange && setup && (draft ? <ServiceForm key={draft.code} draft={draft} setup={setup} onClose={() => setDraft(null)} onSaved={() => { setDraft(null); reload(); }} />
      : <div><Button type="button" onClick={() => setDraft({ code: "", name: "", hasPrice: false })}>Add a service</Button></div>)}
    {unpriced && unpriced.length > 0 && <Card className="er-stack"><h2>Waiting for a price or tax choice</h2>
      <p className="field-help">These were done and wait to be billed. Nothing is billed at zero because a price is missing.</p>
      <ul className="er-results">{unpriced.map((row) => <li key={row.code}><span><strong>{row.description}</strong> {row.code} · {row.waiting} waiting<span className="field-help">{row.problem}</span></span>
        {canChange && row.source_module !== "pharmacy" && <Button type="button" variant="secondary" className="button-sm" onClick={() => price(row.code, row.description, row.has_price)}>{row.has_price ? "Set tax" : "Set price"}</Button>}</li>)}</ul></Card>}
    <form className="er-search" onSubmit={(event) => { event.preventDefault(); setQuery(text.trim()); }}>
      <label>Find by name or code<TextInput value={text} onChange={(event) => { setText(event.target.value); if (!event.target.value) setQuery(""); }} /></label>
      <Button type="submit" variant="secondary">Search</Button></form>
    {services && setup && (services.length === 0 ? <EmptyState title={query ? "No matching service" : "The price list is empty"} description="Add the services this hospital charges for, with its own prices." />
      : <ul className="bill-services">{services.map((row) => <li key={row.id}><div className="ipd-bar"><span><strong>{row.name}</strong> {row.code} · {HEADS[row.head]} · {row.tax_name || "not taxed"}
        {row.package_items.length > 0 && <span className="field-help">Includes {row.package_items.map((item) => `${item.name} × ${Number(item.quantity)}`).join(", ")}</span>}</span>
        <span className="ipd-actions">{!row.is_active && <Badge>Not offered at the desk</Badge>}<strong>{row.price === null ? "No general price" : rupees(row.price)}</strong>
          <Button type="button" variant="quiet" className="button-sm" aria-expanded={open === row.id} onClick={() => setOpen(open === row.id ? "" : row.id)}>{open === row.id ? "Close" : canChange ? "Prices and details" : "Prices"}</Button></span></div>
        {open === row.id && <ServiceDetail service={row} setup={setup} canChange={canChange} onChange={reload} />}</li>)}</ul>)}
    {services && services.length >= 200 && <p className="field-help">The first 200 are shown. Search to find others.</p>}
  </div>;
}

function TaxSelect({ setup, value, onChange }: { setup: Setup; value: string; onChange: (value: string) => void }) {
  return <label>Tax<SelectInput required value={value} onChange={(event) => onChange(event.target.value)}><option value="">Choose</option><option value="none">Not taxed</option>
    {setup.taxes.filter((row) => row.is_active || row.id === value).map((row) => <option key={row.id} value={row.id}>{taxText(row)}</option>)}</SelectInput></label>;
}

function HeadSelect({ value, onChange }: { value: string; onChange: (value: Head) => void }) {
  return <label>Revenue head<SelectInput required value={value} onChange={(event) => onChange(event.target.value as Head)}><option value="">Choose</option>
    {Object.entries(HEADS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>;
}

function ServiceForm({ draft, setup, onSaved, onClose }: { draft: Draft; setup: Setup; onSaved: () => void; onClose: () => void }) {
  const [form, setForm] = useState({ code: draft.code, name: draft.name, head: "", tax: "", price: "", from: "" });
  const { busy, save, error } = useSave();
  const set = (change: Partial<typeof form>) => setForm({ ...form, ...change });
  async function submit(event: FormEvent) {
    event.preventDefault();
    const done = await save(() => addService({
      code: form.code, name: form.name, head: form.head, tax_id: form.tax === "none" ? null : form.tax, ...(form.price ? { price: form.price } : {}), ...(form.from ? { effective_from: form.from } : {}),
    }));
    if (done) { toast.success(`${form.name} added.`); onSaved(); }
  }
  return <Card className="er-stack"><h2>Add a service</h2><form className="er-stack" onSubmit={(event) => void submit(event)}><div className="bill-form">
    <label>Code<TextInput required maxLength={40} readOnly={Boolean(draft.code)} value={form.code} onChange={(event) => set({ code: event.target.value })} /></label>
    <label>Name<TextInput required maxLength={200} value={form.name} onChange={(event) => set({ name: event.target.value })} /></label>
    <HeadSelect value={form.head} onChange={(head) => set({ head })} /><TaxSelect setup={setup} value={form.tax} onChange={(tax) => set({ tax })} />
    <label>{draft.hasPrice ? "Price (optional, the source gives it)" : "Price (Rs)"}<TextInput required={!draft.hasPrice} inputMode="decimal" value={form.price} onChange={(event) => set({ price: event.target.value })} /></label>
    <label>Price counts from (empty: today)<TextInput type="date" value={form.from} onChange={(event) => set({ from: event.target.value })} /></label>
  </div>
  {draft.code && !draft.hasPrice && <p className="field-help">To price work that is already done, choose the date it was done or earlier.</p>}
  {error}<div className="ipd-actions"><Button type="submit" disabled={busy}>Add service</Button><Button type="button" variant="quiet" disabled={busy} onClick={onClose}>Close</Button></div></form></Card>;
}

function ServiceDetail({ service, setup, canChange, onChange }: { service: Service; setup: Setup; canChange: boolean; onChange: () => void }) {
  const fetcher = useCallback(() => fetchPrices(service.id), [service.id]);
  const { data, setData, problem, reload } = useLoad(fetcher, "Could not load prices.");
  const [form, setForm] = useState({ amount: "", payer: "", from: "" });
  const [details, setDetails] = useState({ name: service.name, head: service.head, tax: service.tax_id ?? "none" });
  const { busy, save, error } = useSave();
  const addOne = (amount: string | null) => void save(async () => {
    setData(await addPrice(service.id, { amount, payer_id: form.payer || null, ...(form.from ? { effective_from: form.from } : {}) }));
    setForm({ amount: "", payer: "", from: "" }); onChange();
  });
  return <div className="bill-panel er-stack">
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading prices…" />
    {data && (data.length === 0 ? <p className="field-help">No price has been set.</p> : <ul className="er-history">{data.map((row) => <li key={row.id}>
      <span><strong>{row.amount === null ? "No price" : rupees(row.amount)}</strong> {row.payer_name || "General price"}, from {row.effective_from}</span><span className="field-help">Set by {row.recorded_by_name}</span></li>)}</ul>)}
    {error}
    {canChange && <>
      <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); addOne(form.amount); }}>
        <label>New price (Rs)<TextInput required inputMode="decimal" value={form.amount} onChange={(event) => setForm({ ...form, amount: event.target.value })} /></label>
        <label>For<SelectInput value={form.payer} onChange={(event) => setForm({ ...form, payer: event.target.value })}><option value="">Everyone (general price)</option>
          {setup.payers.filter((row) => row.is_active).map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>
        <label>From (empty: today)<TextInput type="date" value={form.from} onChange={(event) => setForm({ ...form, from: event.target.value })} /></label>
        <Button type="submit" disabled={busy || paisa(form.amount) === null}>Set price</Button>
        <Button type="button" variant="quiet" disabled={busy} onClick={() => addOne(null)}>End this price</Button>
      </form>
      <form className="er-inline-form" onSubmit={(event) => { event.preventDefault(); void save(async () => {
        await changeService(service.id, { name: details.name, head: details.head, tax_id: details.tax === "none" ? null : details.tax }); onChange(); toast.success("Saved."); }); }}>
        <label>Name<TextInput required maxLength={200} value={details.name} onChange={(event) => setDetails({ ...details, name: event.target.value })} /></label>
        <HeadSelect value={details.head} onChange={(head) => setDetails({ ...details, head })} />
        <TaxSelect setup={setup} value={details.tax} onChange={(tax) => setDetails({ ...details, tax })} />
        <Button type="submit" variant="secondary" disabled={busy}>Save details</Button>
        <Button type="button" variant="quiet" disabled={busy} onClick={() => void save(async () => { await changeService(service.id, { is_active: !service.is_active }); onChange(); })}>
          {service.is_active ? "Stop offering at the desk" : "Offer at the desk"}</Button>
      </form>
      {service.head === "package" ? <PackageForm service={service} onSaved={onChange} /> : <p className="field-help">Choose the revenue head Package to list what a price includes.</p>}
    </>}
  </div>;
}

function PackageForm({ service, onSaved }: { service: Service; onSaved: () => void }) {
  const [items, setItems] = useState<PackageItem[]>(service.package_items);
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<Service[]>([]);
  const { busy, save, error } = useSave();
  const choices = found.filter((row) => row.id !== service.id && row.head !== "package" && !items.some((item) => item.service_id === row.id));
  return <div className="er-stack"><h3>Included in this package</h3>
    {items.length === 0 && <FeedbackMessage kind="notice">Nothing is included yet, so everything else is billed on top.</FeedbackMessage>}
    <ul className="er-results">{items.map((item) => <li key={item.service_id}><span>{item.name}</span><span className="ipd-actions">
      <label className="bill-check">Quantity<TextInput className="bill-qty" inputMode="decimal" value={item.quantity} onChange={(event) => setItems(items.map((row) => row === item ? { ...row, quantity: event.target.value } : row))} /></label>
      <Button type="button" variant="quiet" className="button-sm" onClick={() => setItems(items.filter((row) => row !== item))}>Remove</Button></span></li>)}</ul>
    <form className="er-search" onSubmit={(event) => { event.preventDefault(); void save(async () => setFound(await fetchServices(query.trim()))); }}>
      <label>Add a service to the package<TextInput required value={query} onChange={(event) => setQuery(event.target.value)} /></label><Button type="submit" variant="quiet" disabled={busy}>Search</Button></form>
    {choices.length > 0 && <ul className="er-results">{choices.slice(0, 10).map((row) => <li key={row.id}><span>{row.name} {row.code}</span>
      <Button type="button" variant="secondary" className="button-sm" onClick={() => setItems([...items, { service_id: row.id, name: row.name, quantity: "1" }])}>Add</Button></li>)}</ul>}
    {error}
    <div><Button type="button" disabled={busy} onClick={() => void save(async () => { await savePackage(service.id, items.map(({ service_id, quantity }) => ({ service_id, quantity }))); toast.success("Package saved."); onSaved(); })}>Save package</Button></div>
  </div>;
}
