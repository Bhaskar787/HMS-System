import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, ConfirmDialog, TextInput } from "../../shared/components/ui";
import {
  addDiagnosis, errorText, fetchDiagnoses, removeDiagnosis, searchDiagnosisCodes, type Diagnosis, type DiagnosisCode,
} from "./api";

/**
 * Diagnoses for this visit: pick a code from the search, write your own words,
 * or both. One primary diagnosis per visit. A wrong one is removed with a reason and stays
 * in the history, struck through.
 */
export default function DiagnosisPanel({ encounterId, canWrite }: { encounterId: number; canWrite: boolean }) {
  const [rows, setRows] = useState<Diagnosis[]>([]);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<DiagnosisCode[]>([]);
  const [picked, setPicked] = useState<DiagnosisCode | null>(null);
  const [text, setText] = useState("");
  const [primary, setPrimary] = useState(false);
  const [removing, setRemoving] = useState<Diagnosis | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchDiagnoses(encounterId)
      .then((data) => { if (!cancelled) setRows(data); })
      .catch((error) => { if (!cancelled) setProblem(errorText(error, "Could not load diagnoses")); });
    return () => { cancelled = true; };
  }, [encounterId]);

  useEffect(() => {
    const term = query.trim();
    if (term.length < 2 || picked) return undefined;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      searchDiagnosisCodes(term)
        .then((codes) => { if (!cancelled) setResults(codes); })
        .catch(() => { if (!cancelled) setResults([]); });
    }, 250);                                    // wait until the doctor pauses typing
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [query, picked]);

  const hasPrimary = rows.some((row) => row.status === "active" && row.is_primary);
  const anyDemo = results.some((code) => code.source === "demo") || picked?.source === "demo";

  function pick(code: DiagnosisCode) {
    setPicked(code);
    setQuery(`${code.code} ${code.title}`);
    setResults([]);
  }

  function clearForm() {
    setPicked(null); setQuery(""); setResults([]); setText(""); setPrimary(false);
  }

  async function add() {
    setBusy(true);
    try {
      await addDiagnosis(encounterId, { ...(picked ? { code_id: picked.id } : {}), text, is_primary: primary });
      clearForm();
      setRows(await fetchDiagnoses(encounterId));
      toast.success("Diagnosis added.");
    } catch (error) {
      toast.error(errorText(error, "Could not add the diagnosis"));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!removing) return;
    setBusy(true);
    try {
      await removeDiagnosis(encounterId, removing.id, reason);
      setRemoving(null); setReason("");
      setRows(await fetchDiagnoses(encounterId));
      toast.success("Diagnosis removed. It stays in the history.");
    } catch (error) {
      toast.error(errorText(error, "Could not remove the diagnosis"));
    } finally {
      setBusy(false);
    }
  }

  return <section className="card emr-panel" aria-labelledby="dx-heading">
    <div className="emr-panel-heading"><h2 id="dx-heading">Diagnoses</h2></div>
    {problem && <p className="error" role="alert">{problem}</p>}

    {rows.length === 0 ? <p className="field-help">No diagnosis recorded yet.</p>
      : <ul className="emr-list">{rows.map((row) => <li key={row.id} className={row.status === "removed" ? "emr-corrected" : ""}>
        <span>
          {row.code_value && <strong>{row.code_value} </strong>}{row.code_title}
          {row.text && <>{row.code_value ? " · " : ""}<em>{row.text}</em></>}
          {row.status === "removed" && <span className="field-help"> (removed: {row.removed_reason})</span>}
        </span>
        {row.is_primary && row.status === "active" && <Badge tone="success">Primary</Badge>}
        {canWrite && row.status === "active" && <Button type="button" variant="quiet" className="button-sm" disabled={busy}
          onClick={() => setRemoving(row)}>Remove</Button>}
      </li>)}</ul>}

    {canWrite && <div className="emr-dx-form">
      <label className="emr-dx-search">Search code or name
        <TextInput value={query} placeholder="e.g. j20 or bronch" autoComplete="off"
          onChange={(event) => { setQuery(event.target.value); setPicked(null); if (event.target.value.trim().length < 2) setResults([]); }} />
        {results.length > 0 && <div className="emr-dx-results" role="listbox">{results.map((code) =>
          <button key={code.id} type="button" role="option" aria-selected={false} onClick={() => pick(code)}>
            <strong>{code.code}</strong> {code.title}
          </button>)}</div>}
      </label>
      <label>Your words (optional)<TextInput value={text} maxLength={500} placeholder="e.g. viral fever"
        onChange={(event) => setText(event.target.value)} /></label>
      <label className="check-option"><input type="checkbox" checked={primary} disabled={hasPrimary}
        onChange={(event) => setPrimary(event.target.checked)} /> Primary diagnosis{hasPrimary ? " (already chosen)" : ""}</label>
      <div className="emr-actions">
        <Button type="button" disabled={busy || (!picked && !text.trim())} onClick={() => void add()}>Add diagnosis</Button>
        {(picked || text || query) && <Button type="button" variant="quiet" onClick={clearForm}>Clear</Button>}
      </div>
      {anyDemo && <p className="field-help">Demo code list (development only). The hospital's licensed list is loaded before go-live.</p>}
    </div>}

    <ConfirmDialog open={removing !== null} title="Remove this diagnosis?" confirmLabel="Remove"
      description="It stays in the visit's history, marked removed, with your reason."
      onConfirm={() => { if (reason.trim()) void remove(); else toast.error("Give a reason for removing the diagnosis."); }}
      onCancel={() => { setRemoving(null); setReason(""); }}>
      <label className="dialog-field">Reason<TextInput value={reason} maxLength={200} autoFocus
        onChange={(event) => setReason(event.target.value)} placeholder="e.g. X-ray shows pneumonia" /></label>
    </ConfirmDialog>
  </section>;
}