import { useState, type FormEvent } from "react";
import { searchPatients, type PatientSearchResult } from "./api";
import { DataTable, EmptyState, SearchField } from "../../shared/components/ui";
import { Link } from "react-router-dom";

type PatientSearchPanelProps = { onError: (message: string | null) => void };

export default function PatientSearchPanel({ onError }: PatientSearchPanelProps) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<PatientSearchResult[]>([]);
  const [searched, setSearched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [count, setCount] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  async function runSearch(nextPage = 1) {
    onError(null);
    setBusy(true);
    setSearched(true);
    setPage(nextPage);
    try {
      const response = await searchPatients(query, nextPage, pageSize);
      setResults(response.results); setCount(response.count);
    } catch (reason) {
      setResults([]);
      setCount(0);
      onError(reason instanceof Error ? reason.message : "Could not search patients");
    } finally {
      setBusy(false);
    }
  }
  function submit(event: FormEvent<HTMLFormElement>) { event.preventDefault(); void runSearch(1); }

  return (
    <section>
      <form className="card" onSubmit={(event) => void submit(event)}>
        <h2>Find a patient</h2>
        <p className="lead">Search by exact UHID, name, or phone number. Restricted and merged records are excluded by the API.</p>
        <SearchField label="Patient search" required maxLength={100} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Enter UHID, name, or phone" />
        <label>Rows per page<select value={pageSize} onChange={(event) => setPageSize(Number(event.target.value))}><option value={20}>20</option><option value={50}>50</option><option value={100}>100</option></select></label>
        {searched && <button type="button" className="button-secondary" onClick={() => { setQuery(""); setResults([]); setSearched(false); setCount(0); setPage(1); }}>Clear search</button>}
        <button type="submit" disabled={busy}>{busy ? "Searching…" : "Search patients"}</button>
      </form>
      {searched && <article className="card table-wrap">
        <h2>Search results <span className="result-count">{count}</span></h2>
        {results.length === 0 ? <EmptyState title="No matching patient records" description="Check the UHID or search with a different name or phone number."/> : <DataTable>
          <thead><tr><th>UHID</th><th>Name</th><th>Sex</th><th>Date of birth</th><th>Status</th></tr></thead>
          <tbody>{results.map((patient) => <tr key={patient.id}>
            <td>{patient.uhid}</td><td><Link to={`/patients/${patient.id}`}>{patient.name}</Link>{patient.name_local ? <><br /><span className="meta">{patient.name_local}</span></> : null}</td>
            <td>{patient.sex}</td><td>{patient.dob ?? "Not recorded"}</td><td>{patient.status}</td>
          </tr>)}</tbody>
        </DataTable>}
        {count > pageSize && <div className="pagination-controls"><button type="button" disabled={busy || page <= 1} onClick={() => void runSearch(page - 1)}>Previous</button><span>Page {page} of {Math.ceil(count / pageSize)}</span><button type="button" disabled={busy || page * pageSize >= count} onClick={() => void runSearch(page + 1)}>Next</button></div>}
      </article>}
    </section>
  );
}
