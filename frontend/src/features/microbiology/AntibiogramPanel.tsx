import { useCallback, useState } from "react";
import { Button, Card, EmptyState, TextInput } from "../../shared/components/ui";
import { LoadStatus } from "../ipd/common";
import { useLoad } from "../ipd/hooks";
import { fetchAntibiogram } from "./api";

/** The last twelve months, on the hospital's calendar. */
function lastYear() {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu" }).format(new Date());
  const from = new Date(`${today}T00:00:00Z`);
  from.setUTCDate(from.getUTCDate() - 364);
  return { from: from.toISOString().slice(0, 10), to: today, first: false };
}

export default function AntibiogramPanel() {
  const [form, setForm] = useState(lastYear);
  const [period, setPeriod] = useState(form);
  const { data, problem, reload } = useLoad(
    useCallback(() => fetchAntibiogram(period.from, period.to, period.first), [period]), "Could not count the results.");
  return <Card className="er-stack">
    <h2>Antibiogram counts</h2>
    <form className="er-inline-form micro-form" onSubmit={(event) => { event.preventDefault(); setPeriod(form); }}>
      <label>From<TextInput type="date" required value={form.from} max={form.to} onChange={(event) => setForm({ ...form, from: event.target.value })} /></label>
      <label>To<TextInput type="date" required value={form.to} min={form.from} onChange={(event) => setForm({ ...form, to: event.target.value })} /></label>
      <label className="micro-check"><input type="checkbox" checked={form.first} onChange={(event) => setForm({ ...form, first: event.target.checked })} />Only the first isolate per patient</label>
      <Button type="submit">Count</Button>
    </form>
    <LoadStatus data={data} problem={problem} reload={reload} label="Counting…" />
    {data && <>
      <dl className="er-counts">
        <div><dt>Final cultures</dt><dd>{data.final_cultures}</dd></div><div><dt>With growth</dt><dd>{data.cultures_with_growth}</dd></div>
        <div><dt>Isolates counted</dt><dd>{data.isolates}</dd></div><div><dt>Patients</dt><dd>{data.patients}</dd></div>
      </dl>
      <p className="field-help">{data.denominator}</p>
      {data.organisms.length === 0 && <EmptyState title="No isolates in this period" description="Counts appear once cultures with growth have a final authorized result." />}
      {data.organisms.map((row) => <section key={row.organism} className="er-stack">
        <h3>{row.organism} · {row.isolates} {row.isolates === 1 ? "isolate" : "isolates"}</h3>
        {row.antibiotics.length === 0 ? <p className="field-help">No susceptibility was recorded.</p>
          : <div className="micro-antibiogram"><table className="data-table">
            <thead><tr><th scope="col">Antibiotic</th><th scope="col">Tested</th><th scope="col">S</th><th scope="col">I</th><th scope="col">R</th></tr></thead>
            <tbody>{row.antibiotics.map((item) => <tr key={item.antibiotic}><td>{item.antibiotic}</td><td>{item.tested}</td><td>{item.S}</td><td>{item.I}</td><td>{item.R}</td></tr>)}</tbody>
          </table></div>}
      </section>)}
    </>}
  </Card>;
}
