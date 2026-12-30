import { useState, type FormEvent } from "react";
import { Badge, Button, Card, EmptyState, TextInput } from "../../shared/components/ui";
import { LoadStatus } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { addEntry, fetchSetup, setEntryActive, type Entry, type ListKind } from "./api";

const LISTS: [ListKind, string, string][] = [["organisms", "Organisms", "organism"], ["antibiotics", "Antibiotics", "antibiotic"]];

export default function ListsPanel() {
  const { data, problem, reload } = useLoad(fetchSetup, "Could not load the lists.");
  return <>
    {!data && <Card><LoadStatus data={data} problem={problem} reload={reload} label="Loading the lists…" /></Card>}
    {data && LISTS.map(([kind, title, one]) => <EntryList key={kind} kind={kind} title={title} one={one} entries={data[kind]} reload={reload} />)}
  </>;
}

function EntryList({ kind, title, one, entries, reload }: { kind: ListKind; title: string; one: string; entries: Entry[]; reload: () => void }) {
  const [form, setForm] = useState({ code: "", name: "" });
  const { busy, save, error } = useSave();
  async function add(event: FormEvent) {
    event.preventDefault();
    if (await save(() => addEntry(kind, form))) { setForm({ code: "", name: "" }); reload(); }
  }
  return <Card className="er-stack">
    <h2>{title}</h2>
    <p className="field-help">Your hospital keeps this list. A name cannot be edited later because past results use it: retire the entry and add a new one.</p>
    {entries.length === 0 ? <EmptyState title={`No ${kind} yet`} description={`Add the first ${one} below.`} />
      : <ul className="er-results">{entries.map((row) => <li key={row.id}>
        <span><strong>{row.name}</strong> {row.code}</span>
        <span className="ipd-actions">{!row.is_active && <Badge>Retired</Badge>}
          <Button type="button" variant="quiet" className="button-sm" disabled={busy} aria-label={`${row.is_active ? "Retire" : "Use again"} ${row.name}`}
            onClick={() => void save(() => setEntryActive(kind, row.id, !row.is_active)).then((ok) => { if (ok) reload(); })}>{row.is_active ? "Retire" : "Use again"}</Button></span>
      </li>)}</ul>}
    {error}
    <form className="er-inline-form" onSubmit={(event) => void add(event)}>
      <label>Code<TextInput required maxLength={32} value={form.code} onChange={(event) => setForm({ ...form, code: event.target.value })} /></label>
      <label>Name<TextInput required maxLength={160} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} /></label>
      <Button type="submit" disabled={busy}>Add {one}</Button>
    </form>
  </Card>;
}
