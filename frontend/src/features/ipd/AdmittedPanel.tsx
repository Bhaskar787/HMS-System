import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Badge, Button, EmptyState, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { cancelAdmission, fetchAdmissions, type AdmissionRow, type AdmissionStatus } from "./api";
import { LoadStatus, ReasonForm } from "./common";
import { useLoad, useSave } from "./hooks";
import ParticularsCard from "./ParticularsCard";
import { ADMISSION_STATUS, placeText } from "./presentation";

/** Admissions by status. The front desk, without the clinical record, manages attendant and consent here. */
export default function AdmittedPanel() {
  const { user } = useAuth();
  const [status, setStatus] = useState<AdmissionStatus | "">("admitted");
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState("");
  const fetcher = useCallback(() => fetchAdmissions(status, search), [status, search]);
  const { data, problem, reload } = useLoad(fetcher, "Could not load admissions.");
  const reads = hasPermission(user, "ipd.read");
  return <div className="er-stack">
    <form className="ipd-bar" onSubmit={(event) => { event.preventDefault(); setSearch(query.trim()); }}>
      <label>Show<SelectInput value={status} onChange={(event) => setStatus(event.target.value as AdmissionStatus | "")}>
        {Object.entries(ADMISSION_STATUS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}<option value="">All</option></SelectInput></label>
      <div className="er-inline-form"><label>IP number, UHID or name<TextInput maxLength={40} value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        <Button type="submit" variant="secondary">Search</Button></div>
    </form>
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading patients…" />
    {data && (data.length === 0 ? <EmptyState title="No patients" description={search ? "Nothing matches this search." : "Admitted patients appear here."} />
      : <ul className="ipd-rows">{data.map((row) => <li key={row.id} className="ipd-row">
        <div className="er-who"><strong>{reads ? <Link to={`/inpatients/${row.id}`}>{row.patient.name}</Link> : row.patient.name}</strong><span>{row.number} · {row.patient.uhid}</span></div>
        <div className="er-who"><span>{placeText(row.bed)}</span><span>{row.bed_class}</span></div>
        <div className="er-who"><span>{row.doctor_name}</span><span>{formatHospitalDateTime(row.admitted_at)}</span></div>
        {reads ? <Badge tone={row.status === "admitted" ? "info" : "neutral"}>{ADMISSION_STATUS[row.status]}</Badge>
          : <Button type="button" variant="secondary" className="button-sm" aria-expanded={open === row.id} onClick={() => setOpen(open === row.id ? "" : row.id)}>{open === row.id ? "Close" : "Manage"}</Button>}
        {open === row.id && <div className="er-stack"><ParticularsCard admissionId={row.id} canEdit={row.status !== "cancelled"} />
          {row.status === "admitted" && <CancelAdmission admission={row} onDone={reload} />}</div>}
      </li>)}</ul>)}
  </div>;
}

/** Undo an admission registered by mistake. The server refuses once any care is recorded. */
export function CancelAdmission({ admission, onDone }: { admission: AdmissionRow; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const { busy, save, error } = useSave();
  return <div className="er-stack">
    {!open ? <div><Button type="button" variant="quiet" onClick={() => setOpen(true)}>Admitted by mistake?</Button></div>
      : <><p className="field-help">Only possible before any care is recorded. The number {admission.number} stays used and the bed is marked for cleaning.</p>
        <ReasonForm label="Why is this admission a mistake?" action="Cancel admission" danger maxLength={200} busy={busy} onCancel={() => setOpen(false)}
          onSubmit={(reason) => void save(() => cancelAdmission(admission.id, reason)).then((done) => { if (done) { toast.success("Admission cancelled."); onDone(); } })} /></>}
    {error}
  </div>;
}
