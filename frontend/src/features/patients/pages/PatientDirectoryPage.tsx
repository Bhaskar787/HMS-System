import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Eye, MoreHorizontal, Pencil, SlidersHorizontal } from "lucide-react";
import { PatientStatus } from "../PatientStatus";
import { patientDate, patientSexLabel } from "../patientFormatting";
import { useAuth } from "../../auth/AuthProvider";
import { hasPermission } from "../../auth/access";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { Button, Card, DataTable, EmptyState, LoadingState, PageHeader, SearchField, SelectInput } from "../../../shared/components/ui";
import { fetchPatientDirectory, type PatientDirectoryFilters, type PatientDirectoryResponse } from "../api";

const PAGE_SIZE_OPTIONS = [20, 50, 100];

export default function PatientDirectoryPage() {
  const { user } = useAuth();
  const canRegister = hasPermission(user, "registration.write");
  const [search, setSearch] = useState("");
  const [settledSearch, setSettledSearch] = useState("");
  const [gender, setGender] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [ordering, setOrdering] = useState<NonNullable<PatientDirectoryFilters["ordering"]>>("-registration_date");
  const [pageSize, setPageSize] = useState(20);
  const [page, setPage] = useState(1);
  const [moreFilters, setMoreFilters] = useState(false);
  const activeFilters = [gender, dateFrom, dateTo].filter(Boolean).length;
  const [result, setResult] = useState<PatientDirectoryResponse | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const revalidate = () => {
      if (document.visibilityState !== "hidden") setRetry(value => value + 1);
    };
    const timer = window.setInterval(revalidate, 60_000);
    window.addEventListener("focus", revalidate);
    document.addEventListener("visibilitychange", revalidate);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", revalidate);
      document.removeEventListener("visibilitychange", revalidate);
    };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => setSettledSearch(search.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [search]);

  const filters = useMemo(() => ({
    search: settledSearch || undefined,
    gender: (gender || undefined) as PatientDirectoryFilters["gender"],
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
    ordering,
    page,
    page_size: pageSize,
  }), [settledSearch, gender, dateFrom, dateTo, ordering, page, pageSize]);

  useEffect(() => {
    let active = true;
    const load = async () => {
      setBusy(true);
      setError(null);
      try {
        const data = await fetchPatientDirectory(filters);
        if (active) setResult(data);
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : "Could not load patient records.");
      } finally {
        if (active) setBusy(false);
      }
    };
    void Promise.resolve().then(() => { if (active) return load(); });
    return () => { active = false; };
  }, [filters, retry]);

  const hasFilters = Boolean(settledSearch || gender || dateFrom || dateTo);
  const isLoading = !result && (busy || search.trim() !== settledSearch);
  const totalPages = result ? Math.max(1, Math.ceil(result.count / result.page_size)) : 1;

  function clearFilters() {
    setSearch("");
    setSettledSearch("");
    setGender("");
    setDateFrom("");
    setDateTo("");
    setOrdering("-registration_date");
    setPageSize(20);
    setPage(1);
  }

  function updateFilter(update: () => void) {
    update();
    setPage(1);
  }

  return <div className="page-stack patient-directory-page">
    <PageHeader
      title="Patients"
      description="Search and review patient records available to your facility."
      actions={<div className="patient-profile-actions">{(hasPermission(user, "registration.review_duplicates") || hasPermission(user, "registration.merge_patient") || hasPermission(user, "registration.read_merge_history")) &&
        <Link className="button button-secondary" to="/patients/duplicates">Duplicate review</Link>}
        {canRegister && <Link className="button button-primary" to="/patients/register">Register patient</Link>}</div>}
    />

    <Card className="patient-directory-filter-card">
      <div className="patient-directory-filter-heading">
        <div><h2>Patient directory</h2><p>Search by patient name, UHID or phone. Results follow your facility access.</p></div>
        {result && <span className="patient-directory-total">{result.count.toLocaleString()} records</span>}
      </div>
      <div className="patient-directory-filters">
        <div className="patient-directory-search-field"><span aria-hidden="true">Search patients</span><SearchField label="Search by patient name, UHID, or phone" maxLength={100} value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); }} placeholder="Name, UHID, or phone number" /></div>
        <Button className="patient-directory-more" variant="secondary" type="button" aria-expanded={moreFilters} aria-controls="patient-more-filters" onClick={() => setMoreFilters(open => !open)}>
          <SlidersHorizontal size={16}/> {moreFilters ? "Fewer filters" : "More filters"}{activeFilters > 0 && <span className="patient-directory-active">{activeFilters} on</span>}</Button>
        {hasFilters && <Button className="patient-directory-clear" variant="quiet" type="button" onClick={clearFilters}>Clear filters</Button>}
      </div>
      <div className="patient-directory-filters patient-directory-extra" id="patient-more-filters" hidden={!moreFilters}>
        <label><span>Gender</span><SelectInput value={gender} onChange={(event) => updateFilter(() => setGender(event.target.value))}><option value="">All</option><option value="M">Male</option><option value="F">Female</option><option value="O">Other</option><option value="U">Unknown</option></SelectInput></label>
        <label><span>Registered from</span><input type="date" value={dateFrom} max={dateTo || undefined} onChange={(event) => updateFilter(() => setDateFrom(event.target.value))} /></label>
        <label><span>Registered to</span><input type="date" value={dateTo} min={dateFrom || undefined} onChange={(event) => updateFilter(() => setDateTo(event.target.value))} /></label>
        <label><span>Sort by</span><SelectInput value={ordering} onChange={(event) => updateFilter(() => setOrdering(event.target.value as NonNullable<PatientDirectoryFilters["ordering"]>))}><option value="-registration_date">Newest registered</option><option value="registration_date">Oldest registered</option><option value="name">Name A to Z</option><option value="-name">Name Z to A</option><option value="uhid">UHID ascending</option><option value="-uhid">UHID descending</option><option value="date_of_birth">Date of birth ascending</option><option value="-date_of_birth">Date of birth descending</option></SelectInput></label>
        <label><span>Rows per page</span><SelectInput value={pageSize} onChange={(event) => { setPageSize(Number(event.target.value)); setPage(1); }}>{PAGE_SIZE_OPTIONS.map((size) => <option key={size} value={size}>{size}</option>)}</SelectInput></label>
      </div>
    </Card>

    {error && <Card><FeedbackMessage kind="error">{error}</FeedbackMessage><Button variant="secondary" type="button" onClick={() => setRetry((value) => value + 1)}>Retry</Button></Card>}
    {isLoading && <Card><LoadingState label="Loading patient directory…" /></Card>}
    {!isLoading && !error && result && result.results.length === 0 && <Card>
      {hasFilters
        ? <EmptyState title="No matching patients" description="Try another name, UHID, phone number, or date range." action={<Button variant="secondary" type="button" onClick={clearFilters}>Clear filters</Button>} />
        : <EmptyState title="No patient records yet" description="Registered patient records for this facility will appear here." action={canRegister ? <Link className="button button-primary" to="/patients/register">Register the first patient</Link> : undefined} />}
    </Card>}
    {!isLoading && !error && result && result.results.length > 0 && <Card className="patient-directory-results">
      <DataTable>
        <thead><tr><th scope="col">UHID</th><th scope="col">Patient name</th><th scope="col">Gender</th><th scope="col">Date of birth</th><th scope="col">Primary contact</th><th scope="col">Registered</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead>
        <tbody>{result.results.map((patient) => <tr key={patient.id}>
          <td data-label="UHID"><strong className="patient-directory-uhid">{patient.uhid}</strong></td>
          <td data-label="Patient name"><Link to={`/patients/${encodeURIComponent(patient.id)}`} className="patient-directory-name">{patient.name}</Link>{patient.name_local && <small>{patient.name_local}</small>}</td>
          <td data-label="Gender">{patientSexLabel(patient.sex)}</td>
          <td data-label="Date of birth">{patientDate(patient.dob)}</td>
          <td data-label="Primary contact">{patient.primary_contact ? <span aria-label="Masked primary contact">{patient.primary_contact}</span> : "Not recorded"}</td>
          <td data-label="Registered">{patientDate(patient.registered_at)}</td>
          <td data-label="Status"><PatientStatus status={patient.status}/></td>
          <td data-label="Actions"><DropdownMenu.Root>
            <DropdownMenu.Trigger asChild><button type="button" className="patient-menu-trigger" aria-label={`Actions for ${patient.name}`}><MoreHorizontal size={20}/></button></DropdownMenu.Trigger>
            <DropdownMenu.Portal><DropdownMenu.Content className="patient-action-menu" align="end" sideOffset={5}>
              <DropdownMenu.Label>Patient actions</DropdownMenu.Label>
              <DropdownMenu.Item asChild><Link to={`/patients/${encodeURIComponent(patient.id)}`}><Eye size={16}/> View profile</Link></DropdownMenu.Item>
              {canRegister && <DropdownMenu.Item asChild><Link to={`/patients/${encodeURIComponent(patient.id)}?edit=1`}><Pencil size={16}/> Edit profile</Link></DropdownMenu.Item>}
            </DropdownMenu.Content></DropdownMenu.Portal>
          </DropdownMenu.Root></td>
        </tr>)}</tbody>
      </DataTable>
      <div className="patient-directory-pagination" aria-label="Patient directory pagination">
        <span>Showing {(page - 1) * result.page_size + 1}-{Math.min(page * result.page_size, result.count)} of {result.count.toLocaleString()}</span>
        <div><Button variant="secondary" type="button" disabled={isLoading || page <= 1} onClick={() => setPage((value) => value - 1)}>Previous</Button><span>Page {page} of {totalPages}</span><Button variant="secondary" type="button" disabled={isLoading || page >= totalPages} onClick={() => setPage((value) => value + 1)}>Next</Button></div>
      </div>
    </Card>}
  </div>;
}
