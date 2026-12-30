import { useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useAuth } from "../../auth/AuthProvider";
import { authorizationScope } from "../../auth/access";
import { api, facilityApi } from "../../../shared/api/client";
import { ApiError } from "../../../shared/api/session";
import { Button, PageHeader, Card } from "../../../shared/components/ui";
import { RBACWorkspaceTabs } from "../components/RBACWorkspaceTabs";
import { safeEventMetadata } from "../rbacPresentation";

type Kind = "history" | "events";
type Row = {
  id: number; role?: string; changed_by?: string; scope?: string; added?: string[]; removed?: string[];
  changed_at?: string; actor?: string | null; action?: string; resource_type?: string;
  result?: string; target_reference?: string; metadata?: Record<string, unknown>; created_at?: string;
};
type Page = { results: Row[]; next: string | null; previous: string | null };
const fields = {
  history: [["role", "Role"], ["actor", "Actor"], ["module", "Permission module"], ["permission", "Permission code"], ["change_type", "Change type"]],
  events: [["actor", "Actor"], ["module", "Event category"], ["action", "Action"], ["resource_type", "Resource type"], ["result", "Result"]],
};
const time = (value?: string) => value ? new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu",
}).format(new Date(value)) : "—";

export default function AuditWorkspacePage({ kind }: { kind: Kind }) {
  const { user } = useAuth();
  if (!user) return null;
  return <div className="page-stack">
    <PageHeader eyebrow="Administration" title="Roles & permissions" description="Review permission changes and security activity." />
    <RBACWorkspaceTabs user={user} />
    <AuditTable key={kind + authorizationScope(user)} kind={kind} />
  </div>;
}

function AuditTable({ kind }: { kind: Kind }) {
  const [input, setInput] = useState<Record<string, string>>({ page_size: "25", sort: "newest" });
  const [filters, setFilters] = useState(input);
  const [cursor, setCursor] = useState("");
  const [response, setResponse] = useState<{ key: string; page?: Page; error?: string } | null>(null);
  const [selected, setSelected] = useState<Row | null>(null);
  const detailTrigger = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    const timer = window.setTimeout(() => { setCursor(""); setFilters(input); }, 350);
    return () => window.clearTimeout(timer);
  }, [input]);
  const query = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => { if (value) query.set(key, value); });
  if (cursor) query.set("cursor", cursor);
  const path = "/api/v1/rbac/workspace/" + (kind === "history" ? "history/" : "security-events/") + "?" + query;
  const loading = response?.key !== path;
  const page = loading ? null : response?.page;
  const error = loading ? "" : response?.error;
  useEffect(() => {
    let active = true;
    const request = kind === "events" ? facilityApi<Page>(path) : api<Page>(path);
    void request.then(page => { if (active) setResponse({ key: path, page }); })
      .catch((reason: unknown) => { if (active) setResponse({ key: path, error: reason instanceof ApiError && reason.status === 403
        ? "You do not have access to this audit history." : reason instanceof Error ? reason.message : "Could not load audit records." }); });
    return () => { active = false; };
  }, [kind, path]);
  const update = (key: string, value: string) => {
    setSelected(null);
    setInput(current => ({ ...current, [key]: value }));
  };
  return <Card className="audit-workspace-card">
    <h2>{kind === "history" ? "Permission change history" : "Security events"}</h2>
    <p>{kind === "history" ? "Global role changes apply across all facilities." : "Security activity for the selected facility."} Times are shown in Nepal time.</p>
    {kind === "history" && <p className="hint">Permission, module and change type searches default to the last 366 days. Select dates to search earlier history.</p>}
    <div className="audit-filters">
      {fields[kind].map(([key, label]) => <label key={key}>{label}
        {key === "change_type" || key === "result" ? <select value={input[key] ?? ""} onChange={e => update(key, e.target.value)}>
          <option value="">All</option>{(key === "change_type" ? ["added", "removed", "both"] : ["success", "failure"]).map(v => <option key={v}>{v}</option>)}
        </select> : <input value={input[key] ?? ""} onChange={e => update(key, e.target.value)} />}
      </label>)}
      {["date_from", "date_to"].map(key => <label key={key}>{key === "date_from" ? "From date" : "To date"}<input type="date" value={input[key] ?? ""} onChange={e => update(key, e.target.value)} /></label>)}
      <label>Sort<select value={input.sort} onChange={e => update("sort", e.target.value)}><option value="newest">Newest first</option><option value="oldest">Oldest first</option></select></label>
      <label>Page size<select value={input.page_size} onChange={e => update("page_size", e.target.value)}>{[25, 50, 100].map(n => <option key={n}>{n}</option>)}</select></label>
      <Button type="button" variant="secondary" onClick={() => { setSelected(null); setInput({ page_size: "25", sort: "newest" }); }}>Clear filters</Button>
    </div>
    {error ? <p role="alert">{error}</p> : !page && loading ? <p role="status">Loading audit records…</p> :
      !page?.results.length ? <p>No matching records.</p> : <div className="table-wrap"><table className="data-table">
        <thead><tr>{(kind === "history" ? ["Role", "Changed by", "Scope", "Added", "Removed", "Time", "Details"] : ["Actor", "Action", "Resource", "Result", "Details", "Time", "View"]).map(h => <th scope="col" key={h}>{h}</th>)}</tr></thead>
        <tbody>{page.results.map(row => <tr key={row.id}>{kind === "history" ? <>
          <td>{row.role}</td><td>{row.changed_by}</td><td>{row.scope}</td><td>{row.added?.length}</td><td>{row.removed?.length}</td><td>{time(row.changed_at)}</td>
        </> : <><td>{row.actor ?? "System"}</td><td>{row.action?.replace(/[._]/g, " ")}</td><td>{row.resource_type?.replaceAll("_", " ") || "—"}{row.target_reference ? " · " + row.target_reference : ""}</td><td>{row.result}</td><td>{safeEventMetadata(row.metadata ?? {}).join(" · ") || "—"}</td><td>{time(row.created_at)}</td></>}
          <td><Button type="button" variant="secondary" onClick={event => { detailTrigger.current = event.currentTarget; setSelected(row); }}>View details</Button></td></tr>)}</tbody>
      </table></div>}
    <div className="audit-pagination">
      <Button type="button" variant="secondary" disabled={loading || !page?.previous} onClick={() => { setSelected(null); setCursor(page?.previous ?? ""); }}>Previous</Button>
      <Button type="button" variant="secondary" disabled={loading || !page?.next} onClick={() => { setSelected(null); setCursor(page?.next ?? ""); }}>Next</Button>
    </div>
    <Dialog.Root open={selected !== null} onOpenChange={open => { if (!open) setSelected(null); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="lifecycle-dialog-overlay" />
        <Dialog.Content className="dialog lifecycle-dialog audit-detail-dialog"
          onCloseAutoFocus={event => { event.preventDefault(); detailTrigger.current?.focus(); }}>
          <div className="audit-detail-header">
            <div>
              <Dialog.Title>{kind === "history" ? "Permission change details" : "Security event details"}</Dialog.Title>
              <Dialog.Description>Read-only audit record · Nepal time</Dialog.Description>
            </div>
            <Dialog.Close asChild><Button type="button" variant="secondary" aria-label="Close details">Close</Button></Dialog.Close>
          </div>
          {selected && (kind === "history" ? <>
            <dl className="audit-detail-list">
              <dt>Role</dt><dd>{selected.role || "—"}</dd>
              <dt>Changed by</dt><dd>{selected.changed_by || "—"}</dd>
              <dt>Scope</dt><dd>{selected.scope || "—"}</dd>
              <dt>Time</dt><dd>{time(selected.changed_at)}</dd>
            </dl>
            <PermissionList title="Added permissions" values={selected.added} />
            <PermissionList title="Removed permissions" values={selected.removed} />
          </> : <>
            <dl className="audit-detail-list">
              <dt>Actor</dt><dd>{selected.actor ?? "System"}</dd>
              <dt>Action</dt><dd>{selected.action || "—"}</dd>
              <dt>Result</dt><dd>{selected.result || "—"}</dd>
              <dt>Resource</dt><dd>{selected.resource_type || "—"}{selected.target_reference ? " · " + selected.target_reference : ""}</dd>
              <dt>Time</dt><dd>{time(selected.created_at)}</dd>
            </dl>
            <h3>Additional details</h3>
            <dl className="audit-detail-list">
              {Object.entries(selected.metadata ?? {}).map(([key, value]) => <div className="audit-detail-pair" key={key}><dt>{key}</dt><dd>{String(value)}</dd></div>)}
            </dl>
            {!Object.keys(selected.metadata ?? {}).length && <p>No additional details.</p>}
          </>)}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  </Card>;
}

function PermissionList({ title, values }: { title: string; values?: string[] }) {
  return <section className="audit-permission-list">
    <h3>{title}</h3>
    {values?.length ? <ul>{values.map(value => <li key={value}>{value}</li>)}</ul> : <p>None</p>}
  </section>;
}
