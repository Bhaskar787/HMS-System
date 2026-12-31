import { useEffect, useMemo, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import * as Dialog from "@radix-ui/react-dialog";
import { ArrowDown, ArrowUp, Search, X } from "lucide-react";
import type { WorkspaceShortcut } from "../../app/workspaceAccess";
import { cn } from "../lib/utils";

type CommandItem = Pick<WorkspaceShortcut, "title" | "description" | "to" | "label">;

export default function HmsCommandDialog({ items }: { items: CommandItem[] }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const matches = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    // The address keeps English words findable when the menu is in Nepali.
    return items.filter((item) => !normalized || `${item.title} ${item.description} ${item.label} ${item.to}`.toLocaleLowerCase().includes(normalized));
  }, [items, query]);

  useEffect(() => {
    const handleShortcut = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault(); setOpen(true);
      }
    };
    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  }, []);

  function onKeyDown(event: ReactKeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") { event.preventDefault(); setActiveIndex((value) => Math.min(value + 1, Math.max(matches.length - 1, 0))); }
    if (event.key === "ArrowUp") { event.preventDefault(); setActiveIndex((value) => Math.max(value - 1, 0)); }
    if (event.key === "Enter" && matches[activeIndex]) { setOpen(false); navigate(matches[activeIndex].to); }
  }

  return <Dialog.Root open={open} onOpenChange={(value) => { setOpen(value); if (!value) { setQuery(""); setActiveIndex(0); } }}>
    <Dialog.Trigger asChild><button type="button" className="dashboard-search-trigger" aria-label="Search pages and actions"><Search size={17}/><span>Go to a page</span><kbd>Ctrl K</kbd></button></Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Overlay className="hms-command-overlay" />
      <Dialog.Content className="hms-command-dialog" aria-describedby="hms-command-description">
        <Dialog.Title className="sr-only">Search pages and actions</Dialog.Title>
        <Dialog.Description id="hms-command-description" className="sr-only">Navigate to a workspace you are allowed to access.</Dialog.Description>
        <div className="hms-command-input-wrap"><Search size={18}/><input autoFocus role="combobox" aria-label="Search pages and actions" aria-expanded="true" aria-controls="hms-command-results" aria-activedescendant={matches[activeIndex] ? `hms-command-${activeIndex}` : undefined} placeholder="Type a page or task" value={query} onChange={(event) => { setQuery(event.target.value); setActiveIndex(0); }} onKeyDown={onKeyDown}/><Dialog.Close asChild><button type="button" className="hms-command-close" aria-label="Close search"><X size={17}/></button></Dialog.Close></div>
        <div className="hms-command-label">Go to</div>
        <div className="hms-command-results" id="hms-command-results" role="listbox" aria-label="Available pages">
          {matches.map((item, index) => <Dialog.Close asChild key={item.to}><Link id={`hms-command-${index}`} role="option" aria-selected={index === activeIndex} className={cn("hms-command-option", index === activeIndex && "is-active")} to={item.to} onMouseEnter={() => setActiveIndex(index)}><span className="hms-command-option-icon"><Search size={15}/></span><span><strong>{item.title}</strong>{item.description && <small>{item.description}</small>}</span><kbd>{item.label}</kbd></Link></Dialog.Close>)}
          {matches.length === 0 && <p className="hms-command-empty">No pages match “{query}”.</p>}
        </div>
        <div className="hms-command-footer"><span><kbd><ArrowUp size={10}/></kbd><kbd><ArrowDown size={10}/></kbd> to navigate</span><span>Enter to open</span></div>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}
