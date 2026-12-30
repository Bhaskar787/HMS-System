/* eslint-disable react-refresh/only-export-components */
import * as Dialog from "@radix-ui/react-dialog";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, SessionChangedError } from "../../shared/api/session";
import { Badge, Button, Card, EmptyState, LoadingState, SelectInput, TextInput } from "../../shared/components/ui";
import { labPath, readLab, type LabPage, type LabRow } from "./api";

export const words = (value: string) => value.replaceAll("_", " ").replaceAll("-", " ");
export const dateTime = (value: string | null) => value ? new Date(value).toLocaleString() : "—";
export function labError(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 403 || error.status === 401) return "Access denied for the selected laboratory workspace.";
    if (error.status === 404) return "This record is unavailable in the selected scope.";
    if (error.status === 409) return "The record changed or the confirmation expired. Reload and review it before trying again.";
    if (error.status === 400) return "The laboratory rejected the submitted fields. Check the inputs and required references.";
    if (error.status === 429) return "Request limit reached. Try again shortly.";
  }
  if (error instanceof SessionChangedError) return "The session or department changed.";
  return "The laboratory service is unavailable. Try again.";
}

export function useLab<T>(path: string | null, facilityWide = false, externalRevision = 0) {
  const [revision, setRevision] = useState(0);
  const [loaded, setLoaded] = useState<{ key: string; data?: T; error?: string }>();
  const key = JSON.stringify([path, facilityWide, revision, externalRevision]);
  useEffect(() => {
    if (path === null) return;
    const controller = new AbortController();
    void readLab<T>(path, controller.signal, facilityWide).then(data => {
      if (!controller.signal.aborted) setLoaded({ key, data });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setLoaded({ key, error: labError(error) });
    });
    return () => controller.abort();
  }, [path, facilityWide, key]);
  return { ...(loaded?.key === key ? loaded : {}), loading: path !== null && loaded?.key !== key, refresh: () => setRevision(value => value + 1) };
}

export function useCommand() {
  const controller = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => () => controller.current?.abort(), []);
  async function run<T>(execute: (signal: AbortSignal, key: string) => Promise<T>, success: (value: T) => void, failure?: (error: unknown) => void) {
    if (controller.current) return;
    const active = new AbortController();
    controller.current = active;
    setBusy(true);
    setMessage("");
    try {
      const value = await execute(active.signal, crypto.randomUUID());
      if (!active.signal.aborted) success(value);
    } catch (error) {
      if (!active.signal.aborted) {
        setMessage(labError(error));
        failure?.(error);
      }
    } finally {
      if (controller.current === active) controller.current = null;
      if (!active.signal.aborted) setBusy(false);
    }
  }
  return { busy, message, run };
}

type Filter = { name: string; label: string; choices?: readonly string[]; type?: string; maxLength?: number };
export function LabList<T extends LabRow>({ path, title, filters = [], base = {}, refresh = 0, wide = false, children }: {
  path: string; title: string; filters?: Filter[]; base?: Record<string, string>; refresh?: number; wide?: boolean;
  children: (row: T) => ReactNode;
}) {
  const [query, setQuery] = useState<Record<string, string>>({});
  const [page, setPage] = useState(1);
  const requestPath = labPath(path, { ...base, ...query, page }).replace("/api/v1/laboratory/", "");
  const state = useLab<LabPage<T>>(requestPath, wide, refresh);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setQuery(Object.fromEntries(Array.from(new FormData(event.currentTarget), ([name, value]) => [name, String(value).trim()])));
    setPage(1);
  }
  return <Card className="lab-list">
    <h2>{title}</h2>
    {!!filters.length && <form onSubmit={submit} className="lab-filters">
      {filters.map(filter => <label key={filter.name}>{filter.label}{filter.choices
        ? <SelectInput aria-label={filter.label} name={filter.name}><option value="">All</option>{filter.choices.map(value => <option key={value} value={value}>{words(value)}</option>)}</SelectInput>
        : <TextInput aria-label={filter.label} name={filter.name} type={filter.type ?? "search"} maxLength={filter.maxLength ?? 64} />}</label>)}
      <Button type="submit" variant="secondary">Apply filters</Button>
    </form>}
    <LoadState state={state}>
      {data => <>
        <p className="lab-muted">{data.count} {data.count === 1 ? "record" : "records"}</p>
        {!data.results.length && <EmptyState title="No records" description="There are no records matching this scope and filters." />}
        <div className="lab-rows">{data.results.map(row => <div className="lab-row" key={row.id}>{children(row)}</div>)}</div>
        {(data.next || data.previous) && <nav className="lab-actions" aria-label={title + " pages"}>
          <Button variant="secondary" disabled={!data.previous} onClick={() => setPage(value => value - 1)}>Previous</Button>
          <span>Page {page}</span>
          <Button variant="secondary" disabled={!data.next} onClick={() => setPage(value => value + 1)}>Next</Button>
        </nav>}
      </>}
    </LoadState>
  </Card>;
}

export function LoadState<T>({ state, children }: {
  state: { loading: boolean; error?: string; data?: T; refresh: () => void }; children: (data: T) => ReactNode;
}) {
  if (state.loading) return <LoadingState label="Loading laboratory records…" />;
  if (state.error) return <div role="alert" className="lab-error">{state.error} <Button variant="secondary" onClick={state.refresh}>Reload</Button></div>;
  return state.data === undefined ? null : children(state.data);
}

export function Status({ value }: { value: string }) {
  return <Badge tone={["accepted", "authorized", "issued", "ready", "acknowledged"].includes(value) ? "success" : "neutral"}>{words(value)}</Badge>;
}

export function Blockers({ reasons }: { reasons: string[] }) {
  return reasons.length ? <ul className="lab-blockers">{reasons.map(reason => <li key={reason}>{reason === "reporting_pathologist"
    ? "The pathologist who read the slides cannot authorize this report. A different pathologist must." : words(reason)}</li>)}</ul> : null;
}

export function ReviewDialog({ title, busy, close, children }: { title: string; busy: boolean; close: () => void; children: ReactNode }) {
  return <Dialog.Root open onOpenChange={open => { if (!open && !busy) close(); }}>
    <Dialog.Portal><Dialog.Overlay className="dialog-backdrop lab-dialog-overlay" />
      <Dialog.Content className="dialog lab-dialog">
        <Dialog.Title>{title}</Dialog.Title>
        <Dialog.Description>Review this synthetic operation before proceeding.</Dialog.Description>
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}

export function History({ path, title }: { path: string; title: string }) {
  return <LabList<LabRow & { sequence?: number; kind?: string; action?: string; reason?: string; actor?: number; actor_id?: number; reviewer_id?: number; occurred_at?: string; created_at?: string; decided_at?: string }>
    path={path} title={title}>{row => <>
      <div><strong>{words(row.kind ?? row.action ?? "event")}</strong>
        <div className="lab-muted">{row.reason && words(row.reason)} · {dateTime(row.occurred_at ?? row.created_at ?? row.decided_at ?? null)}</div>
      </div><span>#{row.sequence} · Actor {row.actor ?? row.actor_id ?? row.reviewer_id}</span>
    </>}</LabList>;
}

export function ConfirmCommand({ title, description, choices, close, execute, done, danger = false }: {
  title: string; description?: string; choices?: readonly string[]; close: () => void;
  execute: (reason: string, signal: AbortSignal, key: string) => Promise<unknown>; done: () => void; danger?: boolean;
}) {
  const cmd = useCommand();
  const [reason, setReason] = useState(choices?.[0] ?? "");
  return <ReviewDialog title={title} close={close} busy={cmd.busy}>
    {description && <p>{description}</p>}
    {choices && <label className="lab-stack">Reason<SelectInput value={reason} onChange={event => setReason(event.target.value)}>
      {choices.map(choice => <option value={choice} key={choice}>{words(choice)}</option>)}
    </SelectInput></label>}
    {cmd.message && <p className="lab-error" role="alert">{cmd.message}</p>}
    <div className="lab-actions">
      <Button variant="secondary" onClick={close} disabled={cmd.busy}>Close</Button>
      <Button variant={danger ? "danger" : "primary"} disabled={cmd.busy || Boolean(cmd.message)}
        onClick={() => void cmd.run((signal, key) => execute(reason, signal, key), done)}>Confirm</Button>
    </div>
  </ReviewDialog>;
}

export function TwoStepCommand({ title, choices, close, preview, commit, done }: {
  title: string; choices?: readonly string[]; close: () => void; done: () => void;
  preview: (reason: string, signal: AbortSignal) => Promise<{ confirmation: string }>;
  commit: (reason: string, confirmation: string, signal: AbortSignal, key: string) => Promise<unknown>;
}) {
  const command = useCommand();
  const [reason, setReason] = useState(choices?.[0] ?? "");
  const [token, setToken] = useState("");
  return <ReviewDialog title={title} close={close} busy={command.busy}>
    {choices && <label className="lab-stack">Reason<SelectInput value={reason} disabled={Boolean(token)}
      onChange={event => setReason(event.target.value)}>{choices.map(value => <option key={value} value={value}>{words(value)}</option>)}</SelectInput></label>}
    {token && <p>The server verified this exact revision. Confirm to record your decision.</p>}
    {command.message && <p role="alert" className="lab-error">{command.message}</p>}
    <div className="lab-actions">
      <Button variant="secondary" onClick={close} disabled={command.busy}>Close</Button>
      {token ? <Button disabled={command.busy || Boolean(command.message)}
        onClick={() => void command.run((signal, key) => commit(reason, token, signal, key), done, () => setToken(""))}>Confirm</Button>
        : <Button disabled={command.busy} onClick={() => void command.run(signal => preview(reason, signal), value => setToken(value.confirmation))}>Check eligibility</Button>}
    </div>
  </ReviewDialog>;
}
