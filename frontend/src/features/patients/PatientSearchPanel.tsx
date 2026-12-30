import { useState, type FormEvent } from "react";
import { searchPatients, type PatientSearchResult } from "./api";
import { patientDate, patientSexLabel } from "./patientFormatting";
import { PatientStatus } from "./PatientStatus";
import { Button, DataTable, EmptyState, SearchField } from "../../shared/components/ui";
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

  async function runSearch(nextPage = 1, nextPageSize = pageSize) {
    onError(null);
    setBusy(true);
    setSearched(true);
    setPage(nextPage);
    try {
      const response = await searchPatients(query, nextPage, nextPageSize);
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
        <p className="lead">Search by exact UHID, name, or phone number. Restricted and merged records are excluded.</p>
        <SearchField label="Patient search" required maxLength={100} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Enter UHID, name, or phone" />
        <label>Rows per page<select value={pageSize} onChange={(event) => {
          const nextSize = Number(event.target.value);
          setPageSize(nextSize);
          if (searched && query.trim()) void runSearch(1, nextSize);
        }}><option value={20}>20</option><option value={50}>50</option><option value={100}>100</option></select></label>
        <div className="patient-profile-actions">
          <Button type="submit" disabled={busy}>{busy ? "Searching…" : "Search patients"}</Button>
          {searched && <Button type="button" variant="secondary" onClick={() => { setQuery(""); setResults([]); setSearched(false); setCount(0); setPage(1); }}>Clear search</Button>}
        </div>
      </form>
      {searched && <article className="card table-wrap">
        <h2>Search results <span className="result-count">{count}</span></h2>
        {results.length === 0 ? <EmptyState title="No matching patient records" description="Check the UHID or search with a different name or phone number."/> : <DataTable>
          <thead><tr><th scope="col">UHID</th><th scope="col">Name</th><th scope="col">Sex</th><th scope="col">Date of birth</th><th scope="col">Status</th></tr></thead>
          <tbody>{results.map((patient) => <tr key={patient.id}>
            <td data-label="UHID">{patient.uhid}</td><td data-label="Name"><Link to={`/patients/${patient.id}`}>{patient.name}</Link>{patient.name_local ? <><br /><span className="meta">{patient.name_local}</span></> : null}</td>
            <td data-label="Sex">{patientSexLabel(patient.sex)}</td><td data-label="Date of birth">{patientDate(patient.dob)}</td><td data-label="Status"><PatientStatus status={patient.status}/></td>
          </tr>)}</tbody>
        </DataTable>}
        {count > pageSize && <div className="pagination-controls"><Button type="button" variant="secondary" disabled={busy || page <= 1} onClick={() => void runSearch(page - 1)}>Previous</Button><span>Page {page} of {Math.ceil(count / pageSize)}</span><Button type="button" variant="secondary" disabled={busy || page * pageSize >= count} onClick={() => void runSearch(page + 1)}>Next</Button></div>}
      </article>}
    </section>
  );
}
