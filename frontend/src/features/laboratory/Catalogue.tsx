import { useState } from "react";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { useAuth } from "../auth/AuthProvider";
import { labGrant } from "../auth/access";
import { type CatalogueDefinition, type CatalogueVersion, type LabRow, writeLab } from "./api";
import { LabList, LoadState, ReviewDialog, Status, useCommand, useLab, words } from "./components";

const reasons = ["superseded", "configured_in_error", "service_discontinued"];
const definitionFields = ["name", "category_id", "department_id", "method", "instructions", "members", "parameters", "specimen_requirements", "reference_rules"] as const;
type Master = LabRow & { code: string; name?: string; symbol?: string; standard_code?: string; revision: number };

export default function Catalogue() {
  const { user } = useAuth();
  const configure = labGrant(user, "catalog_configure", true);
  const approve = labGrant(user, "catalog_approve", true);
  const [tab, setTab] = useState("current");
  const [id, setId] = useState("");
  const [revision, setRevision] = useState(0);
  const [master, setMaster] = useState<Master>();
  const [editing, setEditing] = useState("");
  const [decision, setDecision] = useState("");
  const detail = useLab<CatalogueDefinition>(id ? `catalogue/versions/${id}/` : null, tab === "drafts", revision);
  const masterType = tab === "categories" || tab === "units";
  function updated() { setEditing(""); setDecision(""); setRevision(value => value + 1); }
  function switchTab(value: string) { setTab(value); setId(""); setEditing(""); setMaster(undefined); }
  return <div className="lab-stack">
    <div className="lab-actions">
      <label>Catalogue view<SelectInput value={tab} onChange={event => switchTab(event.target.value)}>
        <option value="current">Current tests</option><option value="history">Published history</option>
        {(configure || approve) && <option value="drafts">Draft versions</option>}
        <option value="categories">Categories</option><option value="units">Units</option>
      </SelectInput></label>
      {configure && <Button variant="secondary" onClick={() => { setMaster(undefined); setEditing(masterType ? "master" : "new-test"); }}>
        {masterType ? (tab === "units" ? "Add unit" : "Add category") : "Create test or panel"}
      </Button>}
    </div>
    {detail.data && <Card><h2>{detail.data.name} · v{detail.data.number}</h2>
      <div className="lab-actions">
        {configure && (detail.data.published_at ? <Button variant="secondary" onClick={() => setEditing("new-version")}>Create new version</Button>
          : <Button variant="secondary" onClick={() => setEditing("edit-version")}>Edit draft</Button>)}
        {approve && !detail.data.published_at && <Button onClick={() => setDecision("publish")}>Publish version</Button>}
        {approve && detail.data.published_at && !detail.data.retired_at && <Button variant="secondary" onClick={() => setDecision("retire")}>Retire version</Button>}
        <Button variant="quiet" onClick={() => setId("")}>Close catalogue detail</Button>
      </div>
      <p>Revision {detail.data.revision} · {detail.data.effective_from ?? "Unpublished"} · {detail.data.effective_until ?? "No end date"}</p>
      <p>{detail.data.parameters.length} parameters · {detail.data.members.length} panel members · {detail.data.specimen_requirements.length} specimen requirements · {detail.data.reference_rules.length} reference rules</p>
    </Card>}
    {id && <LoadState state={detail}>{() => null}</LoadState>}
    {masterType ? <LabList<Master> key={tab} path={`catalogue/${tab}/`} title={tab === "units" ? "Measurement units" : "Test categories"} refresh={revision}>
      {row => <><div><strong>{row.code} · {row.name ?? row.symbol}</strong><div className="lab-muted">{row.id}</div></div>
        {configure && <Button variant="secondary" onClick={() => { setMaster(row); setEditing("master"); }}>Edit {tab === "units" ? "unit" : "category"}</Button>}</>}
    </LabList> : <LabList<CatalogueVersion> key={tab} path="catalogue/" title="Test and panel versions" base={{ scope: tab }}
      wide={tab === "drafts"} refresh={revision} filters={[{ name: "code", label: "Exact test code" }, { name: "category_id", label: "Category UUID" }]}>
      {row => <><div><strong>{row.name}</strong><div className="lab-muted">{row.code} · {row.kind} · v{row.number}</div></div>
        <Status value={row.retired_at ? "retired" : row.published_at ? "published" : "draft"} />
        <Button variant="secondary" onClick={() => setId(row.id)}>Open catalogue version</Button></>}
    </LabList>}
    {editing === "master" && <MasterForm kind={tab} row={master} close={() => setEditing("")} done={updated} />}
    {editing && editing !== "master" && <DefinitionForm mode={editing} row={editing === "new-test" ? undefined : detail.data}
      close={() => setEditing("")} done={row => { switchTab("drafts"); setId(row.id); updated(); }} />}
    {decision && detail.data && <PublicationForm action={decision} row={detail.data} close={() => setDecision("")}
      done={() => { switchTab("history"); updated(); }} />}
  </div>;
}

function MasterForm({ row, kind, close, done }: { row?: Master; kind: string; close: () => void; done: () => void }) {
  const cmd = useCommand();
  const isUnit = kind === "units";
  return <ReviewDialog title={`${row ? "Edit" : "Add"} ${isUnit ? "unit" : "category"}`} busy={cmd.busy} close={close}>
    <form onSubmit={event => {
      event.preventDefault();
      const data = Object.fromEntries(new FormData(event.currentTarget));
      void cmd.run(signal => writeLab(`catalogue/${kind}/${row ? row.id + "/" : ""}`, {
        ...data, ...(row ? { expected_revision: row.revision } : {}),
      }, signal, { facilityWide: true, method: row ? "PATCH" : "POST" }), done);
    }}>
      <div className="lab-fields">
        {!row && <label>Code<TextInput name="code" required maxLength={32} /></label>}
        <label>{isUnit ? "Symbol" : "Name"}<TextInput name={isUnit ? "symbol" : "name"} defaultValue={row?.symbol ?? row?.name} required /></label>
        {isUnit && <label>Standard code<TextInput name="standard_code" defaultValue={row?.standard_code} maxLength={64} /></label>}
      </div><FormButtons busy={cmd.busy} message={cmd.message} close={close} />
    </form>
  </ReviewDialog>;
}

const nestedFields = ["members", "parameters", "specimen_requirements", "reference_rules"] as const;

function DefinitionForm({ mode, row, close, done }: {
  mode: string; row?: CatalogueDefinition; close: () => void; done: (row: CatalogueVersion) => void;
}) {
  const cmd = useCommand();
  const [validation, setValidation] = useState("");
  if (mode !== "new-test" && !row) return null;
  return <ReviewDialog title={mode === "edit-version" ? "Edit complete draft" : "Create draft definition"} busy={cmd.busy} close={close}>
    <form onSubmit={event => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      const body: Record<string, unknown> = {};
      try {
        for (const field of definitionFields) {
          const raw = String(data.get(field) ?? "");
          if (nestedFields.some(key => key === field)) {
            const entries: unknown = JSON.parse(raw);
            if (!Array.isArray(entries)) throw new Error();
            body[field] = entries;
          } else {
            body[field] = field === "department_id" ? Number(raw) : raw;
          }
        }
      } catch { setValidation("Enter a valid JSON array for each definition section."); return; }
      setValidation("");
      const path = !row ? "tests/" : mode === "new-version" ? `tests/${row.test_id}/versions/` : `versions/${row.id}/`;
      const payload = !row ? { code: data.get("code"), kind: data.get("kind"), specialty: data.get("specialty"), draft: body }
        : mode === "new-version" ? body : { ...body, expected_revision: row.revision };
      void cmd.run(signal => writeLab<CatalogueVersion>("catalogue/" + path, payload, signal,
        { facilityWide: true, method: mode === "edit-version" ? "PATCH" : "POST" }), done);
    }}>
      <div className="lab-fields">
        {!row && <><label>Test code<TextInput name="code" maxLength={32} required /></label>
          <label>Kind<SelectInput name="kind"><option value="single">Test</option><option value="panel">Panel</option></SelectInput></label>
          <label>Result type<SelectInput name="specialty"><option value="">Ordinary values</option><option value="culture">Culture (microbiology)</option><option value="histopathology">Histopathology</option></SelectInput></label></>}
        <label>Name<TextInput name="name" defaultValue={row?.name} required /></label>
        <label>Category UUID<TextInput name="category_id" defaultValue={row?.category_id} pattern="[0-9a-fA-F-]{36}" required /></label>
        <label>Performing department ID<TextInput name="department_id" defaultValue={row?.department_id} type="number" min={1} required /></label>
        <label>Method code<TextInput name="method" defaultValue={row?.method} /></label>
        <label>Instructions<TextInput name="instructions" defaultValue={row?.instructions} maxLength={1000} /></label>
      </div>
      <p>Use the catalogue API definition arrays for the approved synthetic configuration. A culture or histopathology test can leave the parameters empty.</p>
      <div className="lab-fields">{nestedFields.map(field => <label key={field}>{words(field)} (JSON array)
        <textarea name={field} rows={4} className="text-input" required spellCheck={false}
          defaultValue={JSON.stringify((row?.[field] ?? []).map(entry =>
            Object.fromEntries(Object.entries(entry).filter(([key]) => !["id", "approved_at", "approved_by_id"].includes(key)))), null, 2)} />
      </label>)}</div>
      <FormButtons busy={cmd.busy} message={validation || cmd.message} close={close} />
    </form>
  </ReviewDialog>;
}

function PublicationForm({ action, row, close, done }: { action: string; row: CatalogueVersion; close: () => void; done: () => void }) {
  const cmd = useCommand();
  const publish = action === "publish";
  return <ReviewDialog title={publish ? "Publish catalogue version" : "Retire catalogue version"} close={close} busy={cmd.busy}>
    <form onSubmit={event => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      const effective_until = form.get("until") || null;
      const body = publish ? { effective_from: form.get("from"), effective_until } : { effective_until, reason: form.get("reason") };
      void cmd.run(signal => writeLab(`catalogue/versions/${row.id}/${action}/`, {
        ...body, expected_revision: row.revision,
      }, signal, { facilityWide: true }), done);
    }}>
      <p>{row.code} · Version {row.number} · Revision {row.revision}</p>
      <div className="lab-fields">
        {publish && <label>Effective from<TextInput name="from" type="date" required /></label>}
        <label>Effective until<TextInput name="until" type="date" required={!publish} /></label>
        {!publish && <label>Reason<SelectInput name="reason">{reasons.map(reason => <option key={reason} value={reason}>{words(reason)}</option>)}</SelectInput></label>}
      </div><FormButtons busy={cmd.busy} message={cmd.message} close={close} />
    </form>
  </ReviewDialog>;
}

function FormButtons({ busy, message, close }: { busy: boolean; message: string; close: () => void }) {
  return <>{message && <p className="lab-error" role="alert">{message}</p>}
    <div className="lab-actions"><Button type="button" variant="secondary" onClick={close} disabled={busy}>Close</Button>
      <Button type="submit" disabled={busy || message.startsWith("The record changed")}>Save decision</Button></div></>;
}
