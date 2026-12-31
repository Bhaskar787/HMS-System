import { useCallback, useState } from "react";
import { toast } from "sonner";
import { Button, Card, ConfirmDialog } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { LoadStatus, ReasonForm } from "../ipd/common";
import { useLoad, useSave } from "../ipd/hooks";
import { addNoteAddendum, fetchNote, saveNote, signNote, type NoteSections, type OperationStatus } from "./api";
import { NO_NOTE, NOTE_FIELDS, NOTE_LABELS } from "./presentation";

/** The surgeon's note: a draft with versions, then signed, then only addenda. */
export default function NotePanel({ id, status, isSurgeon, surgeon, onSigned }: { id: string; status: OperationStatus; isSurgeon: boolean; surgeon: string; onSigned: () => void }) {
  // A new surgeon (taken over) or a new status changes what may be done here, so the note is loaded again.
  const fetcher = useCallback(() => { void isSurgeon; void status; return fetchNote(id); }, [id, isSurgeon, status]);
  const { data, setData, problem, reload } = useLoad(fetcher, "Could not load the operation note.");
  const [edited, setEdited] = useState<NoteSections | null>(null);
  const [asking, setAsking] = useState(false);
  const { busy, save, error } = useSave();
  if (!data) return <Card><LoadStatus data={data} problem={problem} reload={reload} label="Loading the note…" /></Card>;
  const sections = edited ?? data.sections ?? NO_NOTE;
  if (data.signed_at) return <Card className="er-stack"><h2>Operation note</h2>
    <p className="field-help">Signed by {data.signed_by_name}, {formatHospitalDateTime(data.signed_at)}</p>
    <dl className="er-facts">{NOTE_FIELDS.filter((field) => sections[field]).map((field) => <div key={field}><dt>{NOTE_LABELS[field]}</dt><dd>{sections[field]}</dd></div>)}</dl>
    {data.addenda.length > 0 && <><h3>Addenda</h3><ul className="er-history">{data.addenda.map((row) => <li key={row.id}><span>{row.text}</span><span className="field-help">{row.recorded_by_name}, {formatHospitalDateTime(row.created_at)}</span></li>)}</ul></>}
    {isSurgeon && <ReasonForm key={data.addenda.length} label="Add to the signed note" action="Add" maxLength={5000} busy={busy} onSubmit={(text) => void save(async () => setData(await addNoteAddendum(id, text)))} />}{error}
  </Card>;
  if (!data.can_write || status === "signed_in") return <Card className="er-stack"><h2>Operation note</h2>
    <p className="field-help">{status === "signed_in" ? "The note can be started once the operation has begun." : `Not signed yet. ${surgeon} writes it.`}</p></Card>;
  const ready = Boolean(sections.performed.trim() && sections.findings.trim());
  const store = async () => { const next = await saveNote(id, data.version, sections); setData(next); setEdited(null); return next; };
  return <Card className="er-stack"><h2>Operation note</h2>
    <p className="field-help">{data.version ? `Draft ${data.version}, seen only by you until you sign it.` : "Not started. A draft is seen only by you."}</p>
    <LoadStatus data={data} problem={problem} reload={reload} label="" />
    <div className="ipd-summary">{NOTE_FIELDS.map((field) => <label key={field}>{NOTE_LABELS[field]}{(field === "performed" || field === "findings") && " (needed to sign)"}
      <textarea className="text-input" rows={field === "technique" ? 6 : 2} maxLength={20000} value={sections[field]} onChange={(event) => setEdited({ ...sections, [field]: event.target.value })} /></label>)}</div>
    {error}
    <div className="ipd-actions"><Button type="button" variant="secondary" disabled={busy || !edited} onClick={() => void save(store).then((done) => { if (done) toast.success("Draft saved."); })}>Save draft</Button>
      <Button type="button" disabled={busy || !ready || status === "operating"} onClick={() => setAsking(true)}>Sign the note</Button></div>
    {status === "operating" && <p className="field-help">You can sign after the sign-out checklist.</p>}
    <ConfirmDialog open={asking} title="Sign this operation note?" description="It cannot be changed afterwards, only added to." confirmLabel="Sign" onCancel={() => setAsking(false)}
      onConfirm={() => { setAsking(false); void save(async () => { const { version } = edited ? await store() : data; setData(await signNote(id, version)); onSigned(); }).then((done) => { if (done) toast.success("Note signed."); }); }} />
  </Card>;
}
