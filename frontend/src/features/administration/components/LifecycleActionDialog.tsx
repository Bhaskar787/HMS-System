import * as Dialog from "@radix-ui/react-dialog";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { LifecycleConfirmationDialog } from "../../../shared/components/LifecycleConfirmationDialog";
import { Button } from "../../../shared/components/ui";
import { applyLifecycle, previewLifecycle, type LifecyclePreview, type LifecycleTarget } from "../api";

const reasons = [
  { value: "operational_change", label: "Operational change" },
  { value: "security_concern", label: "Security concern" },
  { value: "employment_change", label: "Employment change" },
  { value: "administrative_correction", label: "Administrative correction" },
  { value: "availability_change", label: "Availability change" },
];

export function LifecycleActionDialog({ target, onClose, onComplete, facilityWide = false }: {
  target: LifecycleTarget; facilityWide?: boolean; onClose: () => void; onComplete: () => Promise<void>;
}) {
  const [preview, setPreview] = useState<LifecyclePreview | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let current = true;
    void previewLifecycle(target, facilityWide).then(value => { if (current) setPreview(value); })
      .catch((failure: unknown) => { if (current) setError(failure instanceof Error ? failure.message : "Could not review dependencies."); });
    return () => { current = false; };
  }, [target, revision, facilityWide]);
  function refresh() {
    setPreview(null); setError(""); setRevision(n => n + 1);
  }
  const validReasons = target.kind === "schedule" || target.kind === "slot"
    ? reasons.filter(reason => reason.value !== "employment_change")
    : reasons.filter(reason => reason.value !== "availability_change");
  return <>
    {!preview && <Dialog.Root open onOpenChange={open => { if (!open) onClose(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-backdrop" />
        <Dialog.Content className="dialog" aria-label="Review lifecycle action">
          <Dialog.Title asChild><h2>Review action</h2></Dialog.Title>
          <p role={error ? "alert" : "status"}>{error || "Reviewing dependencies…"}</p>
          <div className="dialog-actions">
            <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
            {error && <Button type="button" onClick={refresh}>Retry</Button>}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>}
    {preview && <LifecycleConfirmationDialog key={revision} open onOpenChange={open => { if (!open) onClose(); }}
      title={`${target.action[0].toUpperCase()}${target.action.slice(1)} ${target.label}?`}
      resource={target.label} dependencies={[...(preview.practitioner ? [`${preview.practitioner} · ${preview.department} · ${preview.current_state} → ${preview.proposed_state}`] : []), ...preview.dependencies, ...preview.blockers]}
      reasonOptions={validReasons}
      blocked={!preview.confirmation || preview.blockers.length > 0}
      onRefresh={refresh}
      requiresPassword={target.kind === "facility" || target.action === "depart"}
      onConfirm={async (reason, _typed, password) => {
        if (!preview.confirmation) throw new Error("Review dependencies again.");
        await applyLifecycle(target, preview.confirmation, reason, password, facilityWide);
        onClose();
        try { await onComplete(); }
        catch { toast.warning("Action completed. Refresh the page to see the latest status."); }
      }} />}
  </>;
}
