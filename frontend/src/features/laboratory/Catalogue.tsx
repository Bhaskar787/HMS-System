import { useState } from "react";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { useAuth } from "../auth/AuthProvider";
import { labGrant } from "../auth/access";
import { type CatalogueDefinition, type CatalogueVersion, type LabRow, writeLab } from "./api";
import { cleanEntries, DefinitionSection, sections, useCatalogueChoices, type Entry, type Section } from "./CatalogueFields";
import { LabList, LoadState, ReviewDialog, Status, useCommand, useLab, words } from "./components";

const reasons = ["superseded", "configured_in_error", "service_discontinued"];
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
      {row => <><div><strong>{row.code} · {row.name ?? row.symbol}</strong></div>
        {configure && <Button variant="secondary" onClick={() => { setMaster(row); setEditing("master"); }}>Edit {tab === "units" ? "unit" : "category"}</Button>}</>}
    </LabList> : <LabList<CatalogueVersion> key={tab} path="catalogue/" title="Test and panel versions" base={{ scope: tab }}
      wide={tab === "drafts"} refresh={revision} filters={[{ name: "code", label: "Test code" }]}>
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

function DefinitionForm({ mode, row, close, done }: {
  mode: string; row?: CatalogueDefinition; close: () => void; done: (row: CatalogueVersion) => void;
}) {
  const cmd = useCommand();
  const choices = useCatalogueChoices();
  const [addingCategory, setAddingCategory] = useState(false);
  const [categoryCode, setCategoryCode] = useState("");
  const [categoryName, setCategoryName] = useState("");
  const categoryCommand = useCommand();
  const [kind, setKind] = useState(row?.kind ?? "single");
  const [category, setCategory] = useState(row?.category_id ?? "");
  const [department, setDepartment] = useState(String(row?.department_id ?? ""));
  const [entries, setEntries] = useState<Record<Section, Entry[]>>(() => ({
    members: cleanEntries(row?.members ?? []),
    parameters: cleanEntries(row?.parameters ?? []),
    specimen_requirements: cleanEntries(row?.specimen_requirements ?? []),
    reference_rules: cleanEntries(row?.reference_rules ?? []),
  }));
  if (mode !== "new-test" && !row) return null;
  const isPanel = kind === "panel";
  return <ReviewDialog title={mode === "edit-version" ? "Edit draft definition" : "Create draft definition"} busy={cmd.busy} close={close}>
    <form className="catalogue-wide space-y-5" onSubmit={event => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      const body = {
        name: String(data.get("name") ?? ""), category_id: category, department_id: Number(department),
        method: String(data.get("method") ?? ""), instructions: String(data.get("instructions") ?? ""),
        members: isPanel ? entries.members : [],
        parameters: isPanel ? [] : entries.parameters,
        specimen_requirements: isPanel ? [] : entries.specimen_requirements,
        reference_rules: isPanel ? [] : entries.reference_rules,
      };
      const path = !row ? "tests/" : mode === "new-version" ? `tests/${row.test_id}/versions/` : `versions/${row.id}/`;
      const payload = !row ? { code: data.get("code"), kind, draft: body }
        : mode === "new-version" ? body : { ...body, expected_revision: row.revision };
      void cmd.run(signal => writeLab<CatalogueVersion>("catalogue/" + path, payload, signal,
        { facilityWide: true, method: mode === "edit-version" ? "PATCH" : "POST" }), done);
    }}>
      <div className="rounded-xl bg-blue-50 p-4 text-sm text-blue-900">Start with the test details, then add the clinical definition. Save as a draft for review before publication.</div>
      <section className="space-y-3">
        <h3 className="font-semibold text-slate-800">1. Test details</h3>
        {!choices.data && <p role="status">{choices.error || "Loading categories, departments and units…"}</p>}
        {choices.error && <Button type="button" variant="secondary" onClick={choices.retry}>Retry</Button>}
        <div className="grid gap-3 sm:grid-cols-2">
          {!row && <><label>Test code<TextInput name="code" placeholder="e.g. TEST-001" maxLength={32} required /></label>
            <label>Test type<SelectInput value={kind} onChange={e => setKind(e.target.value)}><option value="single">Individual test</option><option value="panel">Panel</option></SelectInput></label></>}
          <label className="sm:col-span-2">Test or panel name<TextInput name="name" placeholder="e.g. Serum glucose" defaultValue={row?.name} required /></label>
          <label>Category<SelectInput required value={category} onChange={e => setCategory(e.target.value)}>
            <option value="">Select a category</option>{choices.data?.categories.map(c => <option key={c.id} value={c.id}>{c.name} · {c.code}</option>)}
          </SelectInput></label>
          <div className="sm:col-span-2">
            <button type="button" className="text-sm font-semibold text-blue-700 underline" onClick={() => setAddingCategory(v => !v)}>
              {addingCategory ? "Cancel new category" : "Add a category"}
            </button>
            {addingCategory && <div className="mt-3 space-y-3 rounded-xl border border-blue-200 bg-blue-50 p-4"
              onKeyDown={e => { if (e.key === "Enter") e.preventDefault(); }}>
              <p className="text-sm text-blue-900">Create a category and select it for this draft.</p>
              <div className="grid gap-3 sm:grid-cols-2">
                <label>Category code<TextInput value={categoryCode} onChange={e => setCategoryCode(e.target.value)} placeholder="e.g. CHEM" maxLength={32} /></label>
                <label>Category name<TextInput value={categoryName} onChange={e => setCategoryName(e.target.value)} placeholder="e.g. Chemistry" maxLength={120} /></label>
              </div>
              {categoryCommand.message && <p role="alert" className="text-sm text-red-700">{categoryCommand.message}</p>}
              <Button type="button" variant="secondary" disabled={!choices.data || categoryCommand.busy || !categoryCode.trim() || !categoryName.trim()}
                onClick={() => void categoryCommand.run(signal => writeLab<{ id: string; code: string; name: string }>("catalogue/categories/",
                  { code: categoryCode.trim(), name: categoryName.trim() }, signal, { facilityWide: true }), created => {
                    choices.addCategory(created); setCategory(created.id); setAddingCategory(false); setCategoryCode(""); setCategoryName("");
                  })}>Save category</Button>
            </div>}
          </div>
          <label>Performing department<SelectInput required value={department} onChange={e => setDepartment(e.target.value)}>
            <option value="">Select a department</option>{choices.data?.departments.map(d => <option key={d.id} value={d.id}>{d.name} · {d.code}</option>)}
          </SelectInput></label>
          <p className="text-sm text-slate-600 sm:col-span-2">Choose an existing category. The department must be configured as an eligible performing laboratory.</p>
          {!isPanel && <label>Method code<TextInput name="method" placeholder="Optional method code" defaultValue={row?.method} /></label>}
          <label className="sm:col-span-2">Instructions<textarea className="text-input w-full" name="instructions" placeholder="Optional guidance for staff" defaultValue={row?.instructions} maxLength={1000} rows={3} /></label>
        </div>
      </section>
      {choices.data && <section className="space-y-4">
        <h3 className="font-semibold text-slate-800">2. Clinical definition</h3>
        {sections.filter(section => isPanel ? section === "members" : section !== "members").map(section =>
          <DefinitionSection key={section} section={section} entries={entries[section]} choices={choices.data!}
            change={value => setEntries(current => ({ ...current, [section]: value }))}
            parameters={entries.parameters} specimens={entries.specimen_requirements} />)}
      </section>}
      <FormButtons busy={cmd.busy || categoryCommand.busy || !choices.data || addingCategory} message={cmd.message} close={close} />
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
