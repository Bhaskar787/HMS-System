import { useEffect, useState } from "react";
import { fetchPatient, searchPatients, type PatientSearchResult } from "../api";

export function PatientReferenceLabel({ id }: { id: string }) {
  const [label, setLabel] = useState<{ id: string; text: string }>();
  useEffect(() => {
    let active = true;
    void fetchPatient(id).then(p => {
      if (active) setLabel({ id, text: `${p.name} · ${p.uhid}` });
    }).catch(() => {});
    return () => { active = false; };
  }, [id]);
  return <>{label?.id === id ? label.text : "Patient record"}</>;
}

export function PatientReferencePicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<PatientSearchResult[]>([]);
  const [selected, setSelected] = useState<PatientSearchResult>();
  const [status, setStatus] = useState<"idle" | "loading" | "done" | "error">("idle");
  async function search() {
    if (!query.trim()) return;
    setStatus("loading"); setResults([]);
    try {
      const response = await searchPatients(query.trim());
      setResults(response.results); setStatus("done");
    } catch { setStatus("error"); }
  }
  return <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
    <div className="font-semibold text-slate-800">1. Find the patient</div>
    {value ? <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-blue-200 bg-blue-50 p-3">
      <span className="font-medium text-blue-900">{selected?.id === value ? `${selected.name} · ${selected.uhid}` : <PatientReferenceLabel id={value} />}</span>
      <button type="button" className="text-sm font-semibold text-blue-700 underline" onClick={() => { onChange(""); setSelected(undefined); setStatus("idle"); }}>Change patient</button>
    </div> : <>
      <label className="block text-sm font-medium text-slate-700">Patient UHID or name
        <input className="text-input mt-1 w-full" placeholder="e.g. A01-0000004-0 or patient name" value={query}
          onChange={e => { setQuery(e.target.value); setStatus("idle"); setResults([]); }}
          onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); void search(); } }} />
      </label>
      <button type="button" className="rounded-lg border border-blue-300 bg-white px-4 py-2 text-sm font-semibold text-blue-700 disabled:opacity-50" disabled={!query.trim() || status === "loading"} onClick={() => void search()}>Search patients</button>
      {status === "loading" && <p role="status">Searching…</p>}
      {status === "error" && <p role="alert" className="text-sm text-red-700">Patient search is unavailable or you do not have access. Contact central registration.</p>}
      {status === "done" && !results.length && <p className="text-sm text-slate-600">No visible patients found. Check the UHID or contact central registration.</p>}
      {results.map(p => <button type="button" key={p.id} className="block w-full rounded-lg border border-slate-200 bg-white p-3 text-left hover:border-blue-400"
        onClick={() => { setSelected(p); onChange(p.id); setResults([]); setStatus("idle"); }}>
        <strong>{p.name}</strong><span className="ml-2 text-sm text-slate-600">{p.uhid}</span>
      </button>)}
      <p className="text-sm text-slate-600">Search only returns patients visible to your account. Select the matching record to continue.</p>
    </>}
  </div>;
}
