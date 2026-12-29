import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, ConfirmDialog } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import { addAddendum, errorText, fetchNote, NOTE_SECTIONS, saveNote, signNote, type ClinicalNote, type NoteSection } from "./api";

type Draft = Record<NoteSection, string>;

const EMPTY: Draft = { chief_complaint: "", history: "", examination: "", assessment: "", plan: "" };

function toDraft(note: ClinicalNote | null): Draft {
  if (!note) return { ...EMPTY };
  return { chief_complaint: note.chief_complaint, history: note.history, examination: note.examination,
    assessment: note.assessment, plan: note.plan };
}

/**
 * The doctor's note. Draft, save as often as needed, then sign: a signed
 * note is locked and later additions are addenda. If the note was saved elsewhere since it
 * was opened (another tab), the save is refused and the doctor reloads first.
 */
export default function NotePanel({ encounterId, canWrite, canAddendum }: { encounterId: number; canWrite: boolean; canAddendum: boolean }) {
  const [note, setNote] = useState<ClinicalNote | null>(null);
  const [draft, setDraft] = useState<Draft>({ ...EMPTY });
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmSign, setConfirmSign] = useState(false);
  const [addendum, setAddendum] = useState("");
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchNote(encounterId)
      .then((data) => { if (!cancelled) { setNote(data); setDraft(toDraft(data)); setLoaded(true); } })
      .catch((reason) => { if (!cancelled) setProblem(errorText(reason, "Could not load the note")); });
    return () => { cancelled = true; };
  }, [encounterId]);

  const signed = note?.status === "signed";
  const changed = NOTE_SECTIONS.some(({ key }) => draft[key] !== (note ? note[key] : ""));

  async function reload() {
    const fresh = await fetchNote(encounterId);
    setNote(fresh);
    setDraft(toDraft(fresh));
  }

  async function save() {
    setBusy(true);
    try {
      const changedSections = Object.fromEntries(NOTE_SECTIONS
        .filter(({ key }) => draft[key] !== (note ? note[key] : ""))
        .map(({ key }) => [key, draft[key]]));
      const saved = await saveNote(encounterId, changedSections, note?.version);
      setNote(saved);
      setDraft(toDraft(saved));
      toast.success("Draft saved.");
    } catch (reason) {
      toast.error(errorText(reason, "Could not save the note"));
    } finally {
      setBusy(false);
    }
  }

  async function sign() {
    if (!note) return;
    setConfirmSign(false);
    setBusy(true);
    try {
      const saved = await signNote(encounterId, note.version);
      setNote(saved);
      setDraft(toDraft(saved));
      toast.success("Note signed. It is now locked.");
    } catch (reason) {
      toast.error(errorText(reason, "Could not sign the note"));
    } finally {
      setBusy(false);
    }
  }

  async function submitAddendum() {
    setBusy(true);
    try {
      await addAddendum(encounterId, addendum);
      setAddendum("");
      await reload();
      toast.success("Addendum added.");
    } catch (reason) {
      toast.error(errorText(reason, "Could not add the addendum"));
    } finally {
      setBusy(false);
    }
  }

  const editable = canWrite && !signed;

  return <section className="card emr-panel" aria-labelledby="note-heading">
    <div className="emr-panel-heading">
      <h2 id="note-heading">Doctor's note</h2>
      {note && <Badge tone={signed ? "success" : "info"}>{signed ? "Signed" : `Draft · v${note.version}`}</Badge>}
    </div>
    {problem && <p className="error" role="alert">{problem}</p>}
    {loaded && !note && !canWrite && <p className="field-help">No note has been written for this visit yet.</p>}

    {loaded && (note || canWrite) && <div className="emr-note-sections">{NOTE_SECTIONS.map((section) => <label key={section.key}>
      <span>{section.label}</span>
      {editable
        ? <textarea rows={section.rows} value={draft[section.key]} placeholder={section.placeholder}
          onChange={(event) => setDraft({ ...draft, [section.key]: event.target.value })} />
        : <p className="emr-note-text">{draft[section.key] || "-"}</p>}
    </label>)}</div>}

    {editable && <div className="emr-actions">
      <Button type="button" disabled={busy || !changed} onClick={() => void save()}>{busy ? "Saving…" : "Save draft"}</Button>
      <Button type="button" variant="secondary" disabled={busy || !note || changed || !note.chief_complaint}
        onClick={() => setConfirmSign(true)}>Sign note</Button>
      {changed && <span className="field-help">Save the draft before signing.</span>}
      <Button type="button" variant="quiet" disabled={busy} onClick={() => void reload()}>Reload</Button>
    </div>}

    {signed && note && <p className="field-help">Signed by {note.signed_by_name || note.author_name}
      {note.signed_at ? ` on ${formatHospitalDateTime(note.signed_at)}` : ""}. The note is locked; add an addendum for anything new.</p>}

    {signed && note && <div className="emr-addenda">
      {note.addenda.map((item) => <div key={item.id} className="emr-addendum">
        <p className="page-eyebrow">Addendum · {item.author_name} · {formatHospitalDateTime(item.created_at)}</p>
        <p className="emr-note-text">{item.text}</p>
      </div>)}
      {canAddendum && <label className="emr-wide">Add an addendum
        <textarea rows={2} maxLength={5000} value={addendum} onChange={(event) => setAddendum(event.target.value)}
          placeholder="e.g. CBC result: WBC 14,000" />
        <span><Button type="button" variant="secondary" disabled={busy || !addendum.trim()} onClick={() => void submitAddendum()}>Add addendum</Button></span>
      </label>}
    </div>}

    <ConfirmDialog open={confirmSign} title="Sign this note?" confirmLabel="Sign note"
      description="After signing, the note cannot be changed. Anything you want to add later becomes an addendum."
      onConfirm={() => void sign()} onCancel={() => setConfirmSign(false)} />
  </section>;
}