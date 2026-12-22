import { useEffect, useState } from "react";
import { Card } from "../../../shared/components/ui";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { fetchRolePermissionChanges, fetchSecurityEvents, type RolePermissionChange, type SecurityEvent } from "../api";
import { safeEventMetadata } from "../rbacPresentation";

function formatTimestamp(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" }).format(date);
}

function permissionDelta(change: RolePermissionChange) {
  const before = new Set(change.permissions_before);
  const after = new Set(change.permissions_after);
  const added = [...after].filter((code) => !before.has(code));
  const removed = [...before].filter((code) => !after.has(code));
  return { added, removed };
}

export function AccessAuditHistory({ facilityCode, globalHistory, facilityHistory }: { facilityCode: string; globalHistory: boolean; facilityHistory: boolean }) {
  const [changes, setChanges] = useState<RolePermissionChange[]>([]);
  const [events, setEvents] = useState<SecurityEvent[]>([]);
  const [changesLoading, setChangesLoading] = useState(true);
  const [eventsLoading, setEventsLoading] = useState(true);
  const [changesError, setChangesError] = useState("");
  const [eventsError, setEventsError] = useState("");

  useEffect(() => {
    let active = true;
    if (globalHistory) void fetchRolePermissionChanges().then((rows) => {
      if (active) setChanges(rows);
    }).catch((reason: unknown) => {
      if (active) {
        setChanges([]);
        setChangesError(reason instanceof Error ? reason.message : "Could not load permission history.");
      }
    }).finally(() => { if (active) setChangesLoading(false); });
    if (facilityHistory) void fetchSecurityEvents().then((rows) => {
      if (active) setEvents(rows);
    }).catch((reason: unknown) => {
      if (active) {
        setEvents([]);
        setEventsError(reason instanceof Error ? reason.message : "Could not load security events.");
      }
    }).finally(() => { if (active) setEventsLoading(false); });
    return () => { active = false; };
  }, [globalHistory, facilityHistory]);

  return <AccessAuditHistoryView facilityHistory={facilityHistory} globalHistory={globalHistory} facilityCode={facilityCode} changesLoading={changesLoading} eventsLoading={eventsLoading} changesError={changesError} eventsError={eventsError} changes={changes} events={events} />;
}

export function AccessAuditHistoryView({ globalHistory = true, facilityHistory = true, facilityCode, changesLoading, eventsLoading, changesError, eventsError, changes, events }: { globalHistory?: boolean; facilityHistory?: boolean; facilityCode: string; changesLoading: boolean; eventsLoading: boolean; changesError: string; eventsError: string; changes: RolePermissionChange[]; events: SecurityEvent[] }) {
  return <section className="access-audit-grid">
    {globalHistory && <Card>
      <div className="rbac-section-heading"><div><h2>Permission change history</h2><p>Recent changes to global role grants. These changes apply across facilities.</p></div></div>
      {changesLoading ? <p role="status">Loading permission history…</p> : changesError ? <FeedbackMessage kind="error">Could not load permission history: {changesError}</FeedbackMessage> : changes.length === 0 ? <p className="hint">No permission changes have been recorded.</p> : <div className="table-wrap"><table className="data-table"><thead><tr><th>Role</th><th>Changed by</th><th>Scope</th><th>Change</th><th>When (Nepal time)</th></tr></thead><tbody>{changes.map((change, index) => {
        const delta = permissionDelta(change);
        return <tr key={`${change.role}-${change.changed_at}-${index}`}><td>{change.role}</td><td>{change.changed_by}</td><td>{change.scope}</td><td><span className="audit-added">+ {delta.added.length} grants</span><br /><span className="audit-removed">− {delta.removed.length} grants</span></td><td>{formatTimestamp(change.changed_at)}</td></tr>;
      })}</tbody></table></div>}
    </Card>}
    {facilityHistory && <Card>
      <div className="rbac-section-heading"><div><h2>Security events</h2><p>Recent security actions for facility {facilityCode || "selected in your session"}. Network addresses and unapproved metadata are withheld.</p></div></div>
      {eventsLoading ? <p role="status">Loading security events…</p> : eventsError ? <FeedbackMessage kind="error">Could not load security events: {eventsError}</FeedbackMessage> : events.length === 0 ? <p className="hint">No security events are available for this facility.</p> : <div className="table-wrap"><table className="data-table"><thead><tr><th>Actor</th><th>Action</th><th>Target</th><th>Result</th><th>Details</th><th>When (Nepal time)</th></tr></thead><tbody>{events.map((event) => <tr key={event.id}><td>{event.actor ?? "System"}</td><td>{event.action}</td><td>{event.resource_type}{event.resource_id ? ` · ${event.resource_id}` : ""}</td><td><span className={`audit-result ${event.result === "success" ? "success" : "failure"}`}>{event.result}</span></td><td>{safeEventMetadata(event.metadata).join(" · ") || "—"}</td><td>{formatTimestamp(event.created_at)}</td></tr>)}</tbody></table></div>}
    </Card>}
  </section>;
}
