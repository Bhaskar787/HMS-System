import { useEffect, useState } from "react";
import { toast } from "sonner";
import { LifecycleConfirmationDialog } from "../../../shared/components/LifecycleConfirmationDialog";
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
  return <>
    {!preview && <div className="dialog-backdrop"><section className="dialog" role="dialog" aria-modal="true" aria-label="Review lifecycle action">
      <p role={error ? "alert" : "status"}>{error || "Reviewing dependencies…"}</p>
      <button type="button" onClick={onClose}>Cancel</button>
      {error && <button type="button" onClick={refresh}>Retry</button>}
    </section></div>}
    {preview && <LifecycleConfirmationDialog key={revision} open onOpenChange={open => { if (!open) onClose(); }}
      title={`${target.action[0].toUpperCase()}${target.action.slice(1)} ${target.label}?`}
      resource={target.label} dependencies={[...(preview.practitioner ? [`${preview.practitioner} · ${preview.department} · ${preview.current_state} → ${preview.proposed_state}`] : []), ...preview.dependencies, ...preview.blockers]}
      reasonOptions={target.kind === "schedule" || target.kind === "slot" ?
        reasons.filter(reason => reason.value !== "employment_change") : reasons}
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
