import { scheduleLifecycleMenu } from "../../../shared/components/lifecyclePresentation";
import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { useAuth } from "../../auth/AuthProvider";
import { canManageFacilityScheduleLifecycle } from "../../auth/access";
import * as Dialog from "@radix-ui/react-dialog";
import { Button } from "../../../shared/components/ui";
import { fetchManagedSlots, type ManagedSlot, type LifecycleTarget } from "../api";
import { LifecycleActionDialog } from "./LifecycleActionDialog";

function formatTime(value: string) {
  return new Intl.DateTimeFormat("en-NP", { timeZone: "Asia/Kathmandu", dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

export function ScheduleSlotDialog({ scheduleId, onClose }: { scheduleId: number; onClose: () => void }) {
  const { user } = useAuth();
  const facilityWide = canManageFacilityScheduleLifecycle(user);
  const [rows, setRows] = useState<ManagedSlot[]>([]);
  const [count, setCount] = useState(0);
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [target, setTarget] = useState<LifecycleTarget | null>(null);
  useEffect(() => {
    let current = true;
    void fetchManagedSlots(scheduleId, offset, facilityWide).then(result => {
      if (current) { setRows(result.results); setCount(result.count); setError(""); }
    }).catch((failure: unknown) => { if (current) setError(failure instanceof Error ? failure.message : "Could not load slots."); })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [scheduleId, offset, revision, facilityWide]);
  function reload(next = offset) { setLoading(true); setOffset(next); setRevision(n => n + 1); }
  return <>
    {!target && <Dialog.Root open onOpenChange={open => { if (!open) onClose(); }}>
      <Dialog.Portal><Dialog.Overlay className="doctor-dialog-overlay"/>
        <Dialog.Content className="doctor-session-dialog slot-dialog">
          <header className="slot-dialog-header">
            <div><Dialog.Title>Generated appointment slots</Dialog.Title>
              <Dialog.Description>Times are shown in Nepal time. Manual blocks remain in place when a schedule is restored.</Dialog.Description></div>
            <Dialog.Close asChild><Button variant="secondary" aria-label="Close slots"><X size={18}/></Button></Dialog.Close>
          </header>
          {loading ? <p role="status">Loading slots…</p> : error ? <p role="alert">{error} <Button onClick={() => reload()}>Retry</Button></p>
            : rows.length ? <div className="table-wrap slot-dialog-table" tabIndex={0} role="region" aria-label="Appointment slots"><table className="data-table"><thead><tr><th>Time</th><th>Practitioner</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>{rows.map(row => <tr key={row.id}><td>{formatTime(row.start_at)}<small>Until {formatTime(row.end_at)}</small></td>
                <td>{row.practitioner_name}</td><td>{row.is_blocked ? "Manually blocked" : row.available ? "Available" : "Unavailable"}</td>
                <td>{scheduleLifecycleMenu("slot", row.lifecycle_actions).map(action => <Button key={action} variant="secondary" onClick={() => setTarget({
                  kind: "slot", id: row.id, action, label: formatTime(row.start_at)
                })}>{action === "block" ? "Block…" : "Unblock…"}</Button>)}
                  {!row.lifecycle_actions?.length && <span className="slot-action-help">No action available for this slot or your permissions.</span>}</td></tr>)}</tbody></table></div> : <p>No generated slots.</p>}
          <div className="dialog-actions"><Button variant="secondary" disabled={loading || offset === 0} onClick={() => reload(Math.max(0, offset - 50))}>Previous</Button>
            <span>{count ? offset + 1 : 0}–{Math.min(offset + 50, count)} of {count}</span>
            <Button variant="secondary" disabled={loading || offset + 50 >= count} onClick={() => reload(offset + 50)}>Next</Button>
            <Dialog.Close asChild><Button variant="secondary">Close</Button></Dialog.Close></div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>}
    {target && <LifecycleActionDialog facilityWide={facilityWide} target={target} onClose={() => setTarget(null)} onComplete={async () => { reload(); }}/>}
  </>;
}
