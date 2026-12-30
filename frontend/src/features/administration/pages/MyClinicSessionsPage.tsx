import { matchesLifecycleFilter, scheduleLifecycleMenu } from "../../../shared/components/lifecyclePresentation";
import { useEffect, useRef, useState } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import * as Dialog from "@radix-ui/react-dialog";
import { CalendarDays, FileText, MoreHorizontal } from "lucide-react";
import { Link } from "react-router-dom";
import { routes } from "../../../app/routePaths";
import { useAuth } from "../../auth/AuthProvider";
import { canAccessOwnPractitionerSetup } from "../../auth/access";
import { Button, Card, PageHeader } from "../../../shared/components/ui";
import { fetchMyClinicalSessions, type ClinicalSchedule, type LifecycleTarget } from "../api";
import { LifecycleActionDialog } from "../components/LifecycleActionDialog";
import { ScheduleSlotDialog } from "../components/ScheduleSlotDialog";

function formatDate(value: string) {
  return new Intl.DateTimeFormat("en-NP", { timeZone: "Asia/Kathmandu", dateStyle: "medium" })
    .format(new Date(`${value}T12:00:00Z`));
}

export default function MyClinicSessionsPage() {
  const { user } = useAuth();
  const [sessions, setSessions] = useState<ClinicalSchedule[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [detail, setDetail] = useState<ClinicalSchedule | null>(null);
  const returnFocus = useRef<HTMLButtonElement | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [target, setTarget] = useState<LifecycleTarget | null>(null);
  const [slotSchedule, setSlotSchedule] = useState<number | null>(null);
  const [filter, setFilter] = useState("all");
  const visible = sessions.filter(session => matchesLifecycleFilter(session.is_active, filter));

  useEffect(() => {
    let active = true;
    void fetchMyClinicalSessions().then((rows) => {
      if (active) setSessions(rows);
    }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : "Could not load your sessions.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [attempt]);

  function retry() {
    setLoading(true);
    setError("");
    setAttempt((value) => value + 1);
  }

  return <div className="page-stack">
    <PageHeader eyebrow="My clinical schedule" title="My clinic sessions"
      description="Review your weekly clinic hours and upcoming bookable slots in Nepal time."
      actions={canAccessOwnPractitionerSetup(user) && <Link className="button button-secondary" to={routes.myClinicalSetup}><CalendarDays size={16}/> Manage practitioner setup</Link>} />
    <Card>
      <h2>Saved clinic sessions</h2>
      <label>Schedule status <select value={filter} onChange={event => setFilter(event.target.value)}>
        <option value="all">All</option><option value="active">Active</option><option value="inactive">Inactive</option>
      </select></label>
      {loading ? <p role="status">Loading your sessions…</p> : error ? <div role="alert"><p>{error}</p><Button variant="secondary" onClick={retry}>Try again</Button></div>
        : visible.length === 0 ? <p className="hint">{sessions.length ? "No clinic sessions match this status filter." : "No clinic sessions have been configured for your account at this facility. Contact your hospital administrator if you need a schedule."}</p>
        : <div className="table-wrap"><table className="data-table clinical-schedule-table">
          <thead><tr><th scope="col">Department</th><th scope="col">Weekly clinic hours</th><th scope="col">Effective dates</th><th scope="col">Next bookable slot</th><th scope="col">Free slots ahead</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{visible.map((session) => <tr key={session.id}>
            <td>{session.department_name}<small>{session.is_active ? "Active" : "Inactive"}</small></td>
            <td><strong>{session.weekday_name}</strong><small>{session.start_time}–{session.end_time} · {session.slot_minutes} minutes</small></td>
            <td>{formatDate(session.valid_from)}<small>{session.valid_to ? `Through ${formatDate(session.valid_to)}` : "No end date"}</small></td>
            <td>{session.next_slot_date ? <><strong>{formatDate(session.next_slot_date)}</strong><small>{session.next_slot_time} Nepal time</small></> : "No free future slot"}</td>
            <td>{session.upcoming_slot_count}</td>
            <td><DropdownMenu.Root>
              <DropdownMenu.Trigger asChild><button type="button" className="doctor-menu-trigger" aria-label={`Session actions for ${session.weekday_name} ${session.start_time}`} onClick={(event) => { returnFocus.current = event.currentTarget; }}><MoreHorizontal size={20}/></button></DropdownMenu.Trigger>
              <DropdownMenu.Portal><DropdownMenu.Content className="doctor-action-menu" align="end" sideOffset={5}>
                <DropdownMenu.Label>Actions</DropdownMenu.Label>
                <DropdownMenu.Item onSelect={() => window.setTimeout(() => setDetail(session), 0)}><FileText size={15}/> View session details</DropdownMenu.Item>
                <DropdownMenu.Item onSelect={() => window.setTimeout(() => setSlotSchedule(session.id), 0)}>View generated slots</DropdownMenu.Item>
                {scheduleLifecycleMenu("schedule", session.lifecycle_actions).map(action => <DropdownMenu.Item key={action} onSelect={() => window.setTimeout(() => setTarget({
                  kind: "schedule", id: session.id, action, label: `Your ${session.weekday_name} session`
                }), 0)}>{action === "deactivate" ? "Deactivate…" : "Restore…"}</DropdownMenu.Item>)}
              </DropdownMenu.Content></DropdownMenu.Portal>
            </DropdownMenu.Root></td>
          </tr>)}</tbody>
        </table></div>}
    </Card>
    {slotSchedule !== null && <ScheduleSlotDialog scheduleId={slotSchedule} onClose={() => { setSlotSchedule(null); retry(); }}/>}
    {target && <LifecycleActionDialog target={target} onClose={() => setTarget(null)} onComplete={async () => { retry(); }}/>}
    <Dialog.Root open={Boolean(detail)} onOpenChange={(open) => { if (!open) setDetail(null); }}>
      <Dialog.Portal><Dialog.Overlay className="doctor-dialog-overlay"/>
        <Dialog.Content className="doctor-session-dialog" onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus.current?.focus(); }}>
          <Dialog.Title>Clinic session details</Dialog.Title>
          <Dialog.Description>Weekly schedule information in Nepal time.</Dialog.Description>
          {detail && <dl>{[
            ["Department", detail.department_name],
            ["Weekly hours", `${detail.weekday_name} · ${detail.start_time}–${detail.end_time}`],
            ["Appointment length", `${detail.slot_minutes} minutes`],
            ["Effective from", formatDate(detail.valid_from)],
            ["Effective until", detail.valid_to ? formatDate(detail.valid_to) : "No end date"],
            ["Status", detail.is_active ? "Active" : "Inactive"],
            ["Free slots ahead", String(detail.upcoming_slot_count)],
          ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>}
          <Dialog.Close asChild><Button variant="secondary">Close</Button></Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  </div>;
}
