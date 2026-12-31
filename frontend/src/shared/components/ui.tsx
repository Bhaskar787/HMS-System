import * as Dialog from "@radix-ui/react-dialog";
import { Inbox } from "lucide-react";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

export function Icon({ name, size = 18 }: { name: "home" | "patients" | "search" | "calendar" | "shield" | "settings" | "menu" | "chevron" | "logout" | "user"; size?: number }) {
  const icons = {
    home: <><path d="m3 10 9-7 9 7"/><path d="M5 9v11h14V9M9 20v-6h6v6"/></>,
    patients: <><circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0M16 5a3 3 0 0 1 0 6M18 14a5 5 0 0 1 3 5"/></>,
    search: <><circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 5 5"/></>,
    calendar: <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18M8 14h3M8 17h7"/></>,
    shield: <><path d="M12 3 20 6v5c0 5-3.3 8.3-8 10-4.7-1.7-8-5-8-10V6l8-3Z"/><path d="m9 12 2 2 4-4"/></>,
    settings: <><circle cx="12" cy="12" r="3"/><path d="m19.4 15 .1.1 1.4 1.1-1.4 2.4-1.7-.6a8 8 0 0 1-1.6.9l-.3 1.8h-2.8l-.3-1.8a8 8 0 0 1-1.6-.9l-1.7.6-1.4-2.4 1.4-1.1a7 7 0 0 1 0-1.9l-1.4-1.1 1.4-2.4 1.7.6a8 8 0 0 1 1.6-.9l.3-1.8h2.8l.3 1.8a8 8 0 0 1 1.6.9l1.7-.6 1.4 2.4-1.4 1.1a7 7 0 0 1-.1 1.8Z"/></>,
    menu: <><path d="M4 6h16M4 12h16M4 18h16"/></>,
    chevron: <path d="m9 18 6-6-6-6"/>,
    logout: <><path d="M10 17 15 12 10 7M15 12H3"/><path d="M12 3h6a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-6"/></>,
    user: <><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></>,
  };
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{icons[name]}</svg>;
}

export function PageHeader({ title, description, eyebrow, actions }: { title: string; description?: string; eyebrow?: string; actions?: ReactNode }) {
  return <header className="page-heading"><div>{eyebrow && <p className="page-eyebrow">{eyebrow}</p>}<h1>{title}</h1>{description && <p>{description}</p>}</div>{actions && <div className="page-actions">{actions}</div>}</header>;
}

export function Card({ children, className = "", ...props }: { children: ReactNode; className?: string } & React.HTMLAttributes<HTMLElement>) {
  return <section className={`card ${className}`.trim()} {...props}>{children}</section>;
}

export function Button({ variant = "primary", className = "", ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "quiet" | "danger" }) {
  return <button className={`button button-${variant} ${className}`.trim()} {...props} />;
}

export function TextInput({ className = "", ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={`text-input ${className}`.trim()} {...props} />;
}

export function SelectInput({ className = "", ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={`select-input ${className}`.trim()} {...props} />;
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "success" | "warning" | "info" | "danger" }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function EmptyState({ title, description, action }: { title: string; description: string; action?: ReactNode }) {
  return <div className="empty-state"><span className="empty-state-icon"><Inbox size={22} aria-hidden="true"/></span><h3>{title}</h3><p>{description}</p>{action}</div>;
}

export function LoadingState({ label = "Loading…" }: { label?: string }) {
  return <div className="skeleton-state" role="status"><span className="sr-only">{label}</span>
    {[0, 1, 2, 3].map((row) => <span className="skeleton-row" aria-hidden="true" key={row}><span className="skeleton"/><span className="skeleton"/><span className="skeleton"/></span>)}</div>;
}

export function SearchField({ label, className = "", ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  return <label className={`search-field ${className}`}><span className="sr-only">{label}</span><Icon name="search"/><input {...props} aria-label={label}/></label>;
}

export function ConfirmDialog({ open, title, description, confirmLabel = "Confirm", cancelLabel = "Cancel", confirmDisabled = false, onConfirm, onCancel, children }: { open: boolean; title: string; description?: string; confirmLabel?: string; cancelLabel?: string; confirmDisabled?: boolean; onConfirm: () => void; onCancel: () => void; children?: ReactNode }) {
  return <Dialog.Root open={open} onOpenChange={(next) => { if (!next) onCancel(); }}>
    <Dialog.Portal>
      <Dialog.Overlay className="dialog-backdrop">{/* centres its child */}
      <Dialog.Content className="dialog" aria-describedby={description ? "dialog-description" : undefined}>
        <Dialog.Title asChild><h2 id="dialog-title">{title}</h2></Dialog.Title>
        {description && <Dialog.Description asChild><p id="dialog-description">{description}</p></Dialog.Description>}
        {children}
        <div className="dialog-actions">
          <Button variant="secondary" type="button" onClick={onCancel}>{cancelLabel}</Button>
          <Button variant="danger" type="button" disabled={confirmDisabled} onClick={onConfirm}>{confirmLabel}</Button>
        </div>
      </Dialog.Content></Dialog.Overlay>
    </Dialog.Portal>
  </Dialog.Root>;
}

export function DataTable({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`table-wrap data-table-wrap ${className}`.trim()}><table className="data-table">{children}</table></div>;
}

export { BikramSambatDatePicker } from "./BikramSambatDatePicker";
