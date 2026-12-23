import { useEffect, useRef, useState, type FormEvent } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Button } from "./ui";
import { canConfirmLifecycle } from "./lifecyclePresentation";
import { ApiError } from "../api/session";

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  resource: string;
  dependencies: string[];
  permanent?: boolean;
  confirmationText?: string;
  reasonOptions?: { value: string; label: string }[];
  initialReason?: string;
  requiresPassword?: boolean;
  blocked?: boolean;
  onRefresh?: () => void;
  onConfirm: (reason: string, confirmation: string, password: string) => Promise<void>;
};

/** Shared dialog for approved lifecycle actions. The server must validate all inputs. */
export function LifecycleConfirmationDialog({
  open, onOpenChange, title, resource, dependencies, permanent = false,
  confirmationText = "DELETE", onConfirm, reasonOptions, initialReason = "", requiresPassword = false, blocked = false, onRefresh,
}: Props) {
  const [reason, setReason] = useState(initialReason);
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [password, setPassword] = useState("");
  const [reviewExpired, setReviewExpired] = useState(false);
  const submitting = useRef(false);
  const validReason = reasonOptions ? reasonOptions.some(option => option.value === reason) : reason.trim().length >= 8;

  useEffect(() => {
    if (!open) return;
    // Server confirmations expire after five minutes. The server remains authoritative.
    const timer = window.setTimeout(() => { setReviewExpired(true); setPassword(""); }, 300_000);
    return () => window.clearTimeout(timer);
  }, [open]);

  const canConfirm = canConfirmLifecycle({ busy, blocked: blocked || reviewExpired, validReason, requiresPassword, password, permanent, confirmation, confirmationText });

  function close(next: boolean) {
    if (busy) return;
    if (!next) {
      setReason(initialReason);
      setConfirmation("");
      setError("");
      setPassword("");
      setReviewExpired(false);
    }
    onOpenChange(next);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting.current || !canConfirm) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      await onConfirm(reason.trim(), confirmation, password);
      setReason(initialReason);
      setConfirmation("");
      setPassword("");
      onOpenChange(false);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The action could not be completed.");
      if (failure instanceof ApiError && failure.status === 409) {
        setReviewExpired(true);
        setPassword("");
      }
    } finally {
      setBusy(false);
      submitting.current = false;
    }
  }

  return <Dialog.Root open={open} onOpenChange={close}>
    <Dialog.Portal>
      <Dialog.Overlay className="lifecycle-dialog-overlay" />
      <Dialog.Content className="dialog lifecycle-dialog">
        <Dialog.Title>{title}</Dialog.Title>
        <Dialog.Description>Record {resource}</Dialog.Description>
        {permanent && <p role="note">This permanently removes the record and cannot be undone.</p>}
        {dependencies.length > 0 && <ul>{dependencies.map(item => <li key={item}>{item}</li>)}</ul>}
        <form onSubmit={event => void submit(event)}>
          {reasonOptions ? <label className="dialog-field">Reason
            <select required value={reason} onChange={event => setReason(event.target.value)} disabled={busy}>
              <option value="">Select a reason</option>
              {reasonOptions.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
          </label> : permanent ? <label className="dialog-field">Reason
            <select required value={reason} onChange={event => setReason(event.target.value)} disabled={busy}>
              <option value="">Select a reason</option>
              <option value="erroneous_record">Erroneous record</option>
              <option value="duplicate_record">Duplicate record</option>
              <option value="retention_expired">Retention period ended</option>
            </select>
          </label> : <label className="dialog-field">Reason
            <textarea required minLength={8} maxLength={500} value={reason}
              onChange={event => setReason(event.target.value)} disabled={busy} />
          </label>}
          {permanent && <label className="dialog-field">Type {confirmationText} to confirm
            <input required value={confirmation} onChange={event => setConfirmation(event.target.value)}
              autoComplete="off" disabled={busy} />
          </label>}
          {requiresPassword && <label className="dialog-field">Your current password
            <input type="password" autoComplete="current-password" value={password}
              onChange={event => setPassword(event.target.value)} disabled={busy} required />
          </label>}
          {error && <p role="alert">{error}</p>}
          {reviewExpired && <p role="alert">This review is no longer valid. {onRefresh ? "Refresh the dependencies before continuing." : "Cancel and review the action again."}</p>}
          <div className="dialog-actions">
            <Button variant="secondary" type="button" disabled={busy} onClick={() => close(false)}>Cancel</Button>
          {onRefresh && <Button variant="secondary" type="button" disabled={busy} onClick={onRefresh}>Refresh</Button>}
            <Button variant="danger" type="submit"
              disabled={!canConfirm}>
              {busy ? "Working…" : "Confirm"}
            </Button>
          </div>
        </form>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}
