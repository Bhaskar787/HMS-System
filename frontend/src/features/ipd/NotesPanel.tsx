import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Badge, Button, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { hospitalTimeToIso } from "../emergency/presentation";
import type { Note, NoteInput } from "./api";
import { LoadStatus } from "./common";
import { useLoad, useSave } from "./hooks";

const EMPTY = { text: "", plan: "", at: "" };

/** Round notes or nursing notes. A note is never edited: "Correct" adds a new one and marks the old.
 * After the patient has left, only corrections are accepted. */
export default function NotesPanel({ title, fetcher, onAdd, canAdd, isOpen, withPlan = false }: {
  title: string; fetcher: () => Promise<Note[]>; onAdd: (body: NoteInput) => Promise<unknown>; canAdd: boolean; isOpen: boolean; withPlan?: boolean;
}) {
  const { data, problem, reload } = useLoad(fetcher, "Could not load the notes.");
  const [form, setForm] = useState(EMPTY);
  const [correcting, setCorrecting] = useState<Note | null>(null);
  const { busy, save, error } = useSave();
  const stop = () => { setCorrecting(null); setForm(EMPTY); };
  function submit(event: FormEvent) {
    event.preventDefault();
    void save(() => onAdd({ text: form.text, ...(withPlan ? { plan: form.plan } : {}), noted_at: hospitalTimeToIso(form.at), corrects_id: correcting?.id ?? null }))
      .then((done) => { if (done) { toast.success(correcting ? "Correction saved. The earlier note is kept and marked." : "Note saved."); stop(); reload(); } });
  }
  return <section className="card er-stack" aria-label={title}>
    <h2>{title}</h2>
    {canAdd && (isOpen || correcting) && <form className="er-stack" onSubmit={submit}>
      {correcting && <p className="field-help">Correcting the note of {formatHospitalDateTime(correcting.noted_at)}.</p>}
      <label className="er-field">{withPlan ? "Findings and progress" : "Note"}<textarea className="text-input" required rows={3} maxLength={5000} value={form.text} onChange={(event) => setForm({ ...form, text: event.target.value })} /></label>
      {withPlan && <label className="er-field">Plan (optional)<textarea className="text-input" rows={2} maxLength={5000} value={form.plan} onChange={(event) => setForm({ ...form, plan: event.target.value })} /></label>}
      <label className="er-field">Time, if not now<TextInput type="datetime-local" value={form.at} onChange={(event) => setForm({ ...form, at: event.target.value })} /></label>
      {error}
      <div className="ipd-actions"><Button type="submit" disabled={busy}>{busy ? "Saving…" : correcting ? "Save correction" : "Save note"}</Button>
        {correcting && <Button type="button" variant="quiet" onClick={stop}>Cancel</Button>}</div>
    </form>}
    <LoadStatus data={data} problem={problem} reload={reload} label="Loading notes…" />
    {data?.length === 0 && <p className="field-help">No notes yet.</p>}
    {data?.map((note) => <article key={note.id} className={`ipd-note ${note.corrected ? "ipd-corrected" : ""}`}>
      <span>{note.text}</span>{note.plan && <span>Plan: {note.plan}</span>}
      <span className="field-help">{note.recorded_by_name}, {formatHospitalDateTime(note.noted_at)}</span>
      <span className="ipd-actions">{note.corrected && <Badge tone="warning">Corrected</Badge>}{note.corrects_id && <Badge tone="info">Correction</Badge>}
        {canAdd && !note.corrected && <Button type="button" variant="quiet" className="button-sm" disabled={busy}
          onClick={() => { setCorrecting(note); setForm({ text: note.text, plan: note.plan, at: "" }); }}>Correct</Button>}</span>
    </article>)}
  </section>;
}
