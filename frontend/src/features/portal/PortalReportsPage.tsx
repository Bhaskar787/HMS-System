import { Download, FileText, Search } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../shared/api/session";
import { usePortalAuth } from "./PortalProvider";
import {
  portalReport, portalReportPdf, portalReports, portalSession,
  type PortalReportDetail, type PortalReportFilters, type PortalReportPage, type PortalReportReference,
} from "./api";

const emptyFilters: PortalReportFilters = { q: "", category: "", issued_from: "", issued_through: "" };
const reportDate = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "Asia/Kathmandu" });
const specimenDate = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" });

function unavailable(error: unknown) {
  return error instanceof ApiError && [401, 403, 404, 409].includes(error.status);
}

function syntheticMark() {
  return <span className="portal-report-badge">Synthetic</span>;
}

export default function PortalReportsPage() {
  const { versionId } = useParams();
  const { patient, capabilities } = usePortalAuth();
  if (!capabilities?.lab_reports_available) {
    return <section className="portal-panel" role="status"><h1>Laboratory reports unavailable</h1>
      <p className="portal-muted">This service is currently unavailable.</p>
      <Link className="portal-secondary" to="/portal">Back to overview</Link>
    </section>;
  }
  const accountKey = `${patient?.uhid}:${portalSession.version()}`;
  return versionId
    ? <ReportDetail key={`${accountKey}:${versionId}`} versionId={versionId} />
    : <ReportList key={accountKey} />;
}

function ReportList() {
  const [draft, setDraft] = useState(emptyFilters);
  const [filters, setFilters] = useState(emptyFilters);
  const [page, setPage] = useState(1);
  const [retry, setRetry] = useState(0);
  const [facets, setFacets] = useState<string[]>([]);
  const [result, setResult] = useState<{ key: string; value?: PortalReportPage; error?: string }>();
  const requestKey = JSON.stringify([filters, page, retry]);
  const current = result?.key === requestKey ? result : undefined;

  useEffect(() => {
    const controller = new AbortController();
    void portalReports(filters, page, controller.signal).then(value => {
      if (controller.signal.aborted) return;
      setFacets(value.categories);
      setResult({ key: requestKey, value });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) {
        setFacets([]);
        setResult({ key: requestKey, error: unavailable(error) ? "Laboratory reports are unavailable for this account." : "Could not load reports. Try again." });
      }
    });
    return () => controller.abort();
  }, [filters, page, requestKey]);

  function apply(event: FormEvent) {
    event.preventDefault();
    setFilters({ ...draft });
    setPage(1);
    setRetry(version => version + 1);
  }

  return <>
    <header className="portal-page-heading"><h1>My Reports</h1>
      <p>View laboratory reports shared with your patient account.</p>
    </header>
    <section className="portal-panel portal-report-list" aria-label="Laboratory reports">
      <form className="portal-report-filters" onSubmit={apply}>
        <label>Search reports<input type="search" maxLength={64} value={draft.q} placeholder="Report number or accession"
          onChange={event => setDraft({ ...draft, q: event.target.value })} /></label>
        <label>Category<select value={draft.category} onChange={event => setDraft({ ...draft, category: event.target.value })}>
          <option value="">All categories</option>
          {draft.category && !facets.includes(draft.category) && <option>{draft.category}</option>}
          {facets.map(category => <option key={category}>{category}</option>)}
        </select></label>
        <label>Issued from<input type="date" value={draft.issued_from} max={draft.issued_through || undefined}
          onChange={event => setDraft({ ...draft, issued_from: event.target.value })} /></label>
        <label>Issued through<input type="date" value={draft.issued_through} min={draft.issued_from || undefined}
          onChange={event => setDraft({ ...draft, issued_through: event.target.value })} /></label>
        <button className="portal-primary" type="submit"><Search size={16} aria-hidden="true" />Apply filters</button>
      </form>
      {!current && <p className="portal-loading-inline" role="status">Loading reports…</p>}
      {current?.error && <div className="portal-error" role="alert">{current.error}
        <button className="portal-secondary" onClick={() => { setPage(1); setRetry(value => value + 1); }}>Try again</button>
      </div>}
      {current?.value?.results.length === 0 && <div className="portal-empty">
        <FileText size={24} aria-hidden="true" /><strong>No reports found</strong>
        <span>Reports shared with you will appear here. Try changing your filters.</span>
      </div>}
      {Boolean(current?.value?.results.length) && <div className="portal-report-cards">
        {current?.value?.results.map(report => <article className="portal-report-card" key={report.id}>
          <span className="portal-quick-icon"><FileText size={20} aria-hidden="true" /></span>
          <div className="portal-report-copy">
            <h2>{report.categories.join(", ") || "Laboratory report"}</h2>
            <p>{report.report_number} · v{report.version}</p>
            <p>{report.accession} · {reportDate.format(new Date(report.issued_at))}</p>
          </div>
          {syntheticMark()}
          <Link className="portal-secondary" to={`/portal/reports/${report.id}`}>View report</Link>
        </article>)}
      </div>}
      {current?.value && (current.value.previous || current.value.next) && <nav className="portal-report-pagination" aria-label="Report pages">
        <button className="portal-secondary" disabled={!current.value.previous} onClick={() => setPage(value => value - 1)}>Previous</button>
        <span>Page {page}</span>
        <button className="portal-secondary" disabled={!current.value.next} onClick={() => setPage(value => value + 1)}>Next</button>
      </nav>}
    </section>
  </>;
}

function referenceLabel(reference: PortalReportReference | null) {
  if (!reference) return "—";
  if (reference.codes.length) return reference.codes.join(", ");
  const lower = reference.lower === null ? "−∞" : reference.lower;
  const upper = reference.upper === null ? "∞" : reference.upper;
  return `${reference.lower_inclusive ? "[" : "("}${lower}, ${upper}${reference.upper_inclusive ? "]" : ")"}`;
}

function ReportDetail({ versionId }: { versionId: string }) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ revision: number; report?: PortalReportDetail; error?: string }>();
  const [preview, setPreview] = useState("");
  const [busy, setBusy] = useState(false);
  const [fileError, setFileError] = useState("");
  const objectUrl = useRef("");
  const activeFile = useRef<AbortController | null>(null);
  const downloads = useRef(new Set<string>());
  const current = result?.revision === revision ? result : undefined;
  const report = current?.report;

  function clearPreview() {
    if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
    objectUrl.current = "";
  }

  useEffect(() => {
    const controller = new AbortController();
    void portalReport(versionId, controller.signal).then(report => {
      if (!controller.signal.aborted) setResult({ revision, report });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setResult({ revision, error: unavailable(error) ? "This report is no longer available." : "Could not load this report. Try again." });
    });
    return () => controller.abort();
  }, [versionId, revision]);

  useEffect(() => {
    const temporaryDownloads = downloads.current;
    function recheck() {
      activeFile.current?.abort();
      clearPreview();
      setPreview("");
      setFileError("");
      setBusy(false);
      setRevision(value => value + 1);
    }
    window.addEventListener("focus", recheck);
    return () => {
      window.removeEventListener("focus", recheck);
      temporaryDownloads.forEach(url => URL.revokeObjectURL(url));
      temporaryDownloads.clear();
      activeFile.current?.abort();
      clearPreview();
    };
  }, []);

  async function getPdf(mode: "preview" | "download") {
    if (!report || activeFile.current) return;
    const controller = new AbortController();
    activeFile.current = controller;
    setBusy(true);
    setFileError("");
    try {
      const file = await portalReportPdf(versionId, controller.signal);
      if (controller.signal.aborted) return;
      const url = URL.createObjectURL(file);
      if (mode === "preview") {
        clearPreview();
        objectUrl.current = url;
        setPreview(url);
      } else {
        const link = document.createElement("a");
        link.href = url;
        link.download = `${report.report_number.replace(/[^a-z0-9-]/gi, "")}-v${report.version}.pdf`;
        document.body.append(link);
        link.click();
        link.remove();
        const temporaryDownloads = downloads.current;
        temporaryDownloads.add(url);
        window.setTimeout(() => {
          if (temporaryDownloads.delete(url)) URL.revokeObjectURL(url);
        }, 1500);
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        clearPreview();
        setPreview("");
        if (unavailable(error)) {
          setResult({ revision, error: "This report is no longer available." });
        } else {
          setFileError("Could not open the PDF. Try again.");
        }
      }
    } finally {
      if (activeFile.current === controller) activeFile.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <>
    <Link className="portal-report-back" to="/portal/reports">← My Reports</Link>
    <header className="portal-page-heading"><h1>Laboratory report</h1></header>
    {!current && <p className="portal-loading-inline" role="status">Loading report…</p>}
    {current?.error && <section className="portal-panel" role="alert">
      <p>{current.error}</p><button className="portal-secondary" onClick={() => setRevision(value => value + 1)}>Try again</button>
    </section>}
    {report && <>
      <section className="portal-panel portal-report-overview">
        <div className="portal-panel-heading"><div><h2>{report.report_number}</h2><p>{report.facility} · {report.department}</p></div>{syntheticMark()}</div>
        <dl className="portal-report-meta">
          <div><dt>Accession</dt><dd>{report.accession}</dd></div>
          <div><dt>Issued</dt><dd>{reportDate.format(new Date(report.issued_at))}</dd></div>
          <div><dt>Version</dt><dd>{report.version}</dd></div>
        </dl>
        <p className="portal-privacy-note">Synthetic — not for clinical use.</p>
        <div className="portal-actions">
          <button className="portal-secondary" disabled={busy} onClick={() => {
            if (preview) { clearPreview(); setPreview(""); } else void getPdf("preview");
          }}><FileText size={16} aria-hidden="true" />{preview ? "Close PDF preview" : "Preview PDF"}</button>
          <button className="portal-primary" disabled={busy} onClick={() => void getPdf("download")}><Download size={16} aria-hidden="true" />Download PDF</button>
        </div>
        {busy && <p role="status">Verifying PDF…</p>}
        {fileError && <p className="portal-error" role="alert">{fileError}</p>}
        {preview && <iframe className="portal-report-preview" src={preview} title="Synthetic laboratory report PDF" referrerPolicy="no-referrer" />}
      </section>
      {report.tests.map((item, index) => <section className="portal-panel portal-report-test" key={index}>
        <div className="portal-panel-heading"><div><h2>{item.name}</h2><p>{[item.category, item.panel].filter(Boolean).join(" · ")}</p></div></div>
        {item.specimens.map((sample, i) => <p className="portal-muted" key={i}>
          {sample.type}{sample.collected && ` · Collected ${specimenDate.format(new Date(sample.collected))}`}
        </p>)}
        <div className="portal-report-values">
          {item.observations.map((observation, i) => <article className="portal-report-value" key={i}>
            <h3>{observation.parameter}</h3>
            <dl>
              <div><dt>Result</dt><dd>{observation.value}{observation.unit && ` ${observation.unit}`}</dd></div>
              <div><dt>Reference</dt><dd>{referenceLabel(observation.reference)}</dd></div>
              {observation.flag && <div><dt>Flag</dt><dd>{observation.flag}</dd></div>}
            </dl>
          </article>)}
        </div>
      </section>)}
    </>}
  </>;
}
