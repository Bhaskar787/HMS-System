import { useState } from "react";
import { Button, ConfirmDialog } from "../../shared/components/ui";

/** Entries are never deleted: they are switched off with a reason and stay in the history. */
export default function RetireButton({ label, onRetire }: { label: string; onRetire: (reason: string) => Promise<unknown> }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const close = () => { setOpen(false); setReason(""); };
  return <>
    <Button type="button" variant="quiet" onClick={() => setOpen(true)}>{label}</Button>
    <ConfirmDialog open={open} title="Stop using this entry?" description="It stays in the history with your reason." confirmLabel={label}
      confirmDisabled={!reason.trim()} onCancel={close} onConfirm={() => { void onRetire(reason); close(); }}>
      <label className="dialog-field">Reason<input maxLength={250} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
    </ConfirmDialog>
  </>;
}
