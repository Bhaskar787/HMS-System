import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Copy, ExternalLink, MoreHorizontal, Pencil, Power, RefreshCw } from "lucide-react";
import { fetchDepartments, type DepartmentChoice } from "../administration/api";
import { Button, ConfirmDialog, DataTable, EmptyState, PageHeader, TextInput } from "../../shared/components/ui";
import { boardScreenUrl, createBoard, fetchBoards, renewBoardCode, updateBoard, type DisplayBoard } from "./api";
import "./queue.css";

/**
 * Waiting-hall boards for this facility (backend step 5, admin.write): create a board
 * for a department, copy the link the TV opens, switch it off, or give it a new
 * secret link when the old one has been shared too widely.
 */
export default function BoardsAdminPage() {
  const [boards, setBoards] = useState<DisplayBoard[]>([]);
  const [departments, setDepartments] = useState<DepartmentChoice[]>([]);
  const [name, setName] = useState("");
  const [departmentCode, setDepartmentCode] = useState("");
  const [renameTarget, setRenameTarget] = useState<DisplayBoard | null>(null);
  const [newName, setNewName] = useState("");
  const [renewTarget, setRenewTarget] = useState<DisplayBoard | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadState, setLoadState] = useState<"loading" | "ready" | "error">("loading");

  async function reload() { setBoards(await fetchBoards()); }

  useEffect(() => {
    void Promise.all([fetchBoards(), fetchDepartments()])
      .then(([boardRows, departmentRows]) => { setBoards(boardRows); setDepartments(departmentRows); setLoadState("ready"); })
      .catch((reason: Error) => { setLoadState("error"); toast.error(reason.message || "Could not load boards"); });
  }, []);

  async function create(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const board = await createBoard({ name: name.trim(), department_code: departmentCode });
      toast.success(`Board "${board.name}" created for ${board.department_name}. Open its link on the TV.`);
      setName(""); setDepartmentCode("");
      await reload();
    } catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not create the board"); }
    finally { setBusy(false); }
  }

  async function change(action: () => Promise<DisplayBoard>, success: string) {
    setBusy(true);
    try { await action(); toast.success(success); await reload(); }
    catch (reason) { toast.error(reason instanceof Error ? reason.message : "Could not update the board"); }
    finally { setBusy(false); }
  }

  async function copyLink(board: DisplayBoard) {
    try { await navigator.clipboard.writeText(boardScreenUrl(board.code)); toast.success("Board link copied. Paste it into the TV's browser."); }
    catch { toast.info(boardScreenUrl(board.code)); }
  }

  return <div className="page-stack">
    <PageHeader eyebrow="Administration · Queue" title="Waiting-hall boards"
      description="A board is a TV screen in a department's waiting hall. It opens a link with a secret code and shows tokens and rooms only, never patient names." />

    <form className="card boards-create" onSubmit={(event) => void create(event)}>
      <h2>Add a board</h2>
      <div className="boards-create-grid">
        <label>Board name<TextInput required maxLength={80} value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. OPD hall, ground floor" /></label>
        <label>Department<select required value={departmentCode} onChange={(event) => setDepartmentCode(event.target.value)}>
          <option value="">Choose a department</option>
          {departments.map((item) => <option key={item.code} value={item.code}>{item.name} · {item.code}</option>)}
        </select></label>
        <Button disabled={busy || !name.trim() || !departmentCode}>{busy ? "Saving…" : "Add board"}</Button>
      </div>
    </form>

    <section className="card appointment-list boards-admin-list">
      <div className="list-heading"><div><p className="page-eyebrow">This facility</p><h2>Boards</h2></div></div>
      {loadState === "loading" ? <p role="status">Loading boards…</p> : loadState === "error" ? <p role="alert">Could not load boards. Refresh the page to try again.</p> : boards.length === 0
        ? <EmptyState title="No boards yet" description="Add a board above, then open its link on the waiting-hall TV." />
        : <DataTable><thead><tr><th>Board</th><th>Department</th><th>Status</th><th>TV link</th><th>Actions</th></tr></thead>
          <tbody>{boards.map((board) => <tr key={board.id}>
            <td data-label="Board"><strong>{board.name}</strong></td>
            <td data-label="Department">{board.department_name}</td>
            <td data-label="Status"><span className={`walkin-status ${board.is_active ? "walkin-status-completed" : "walkin-status-cancelled"}`}><span aria-hidden="true"/>{board.is_active ? "Active" : "Inactive"}</span></td>
            <td data-label="TV link"><code className="boards-link">/board/{board.code.slice(0, 6)}…</code></td>
            <td data-label="Actions"><DropdownMenu.Root>
              <DropdownMenu.Trigger asChild><button type="button" className="walkin-menu-trigger" aria-label={`Actions for ${board.name}`}><MoreHorizontal size={20}/></button></DropdownMenu.Trigger>
              <DropdownMenu.Portal><DropdownMenu.Content className="walkin-action-menu" align="end" sideOffset={5}>
                <DropdownMenu.Label>Board actions</DropdownMenu.Label>
                <DropdownMenu.Item onSelect={() => void copyLink(board)}><Copy size={16}/> Copy link</DropdownMenu.Item>
                <DropdownMenu.Item asChild><a href={boardScreenUrl(board.code)} target="_blank" rel="noreferrer"><ExternalLink size={16}/> Open board</a></DropdownMenu.Item>
                <DropdownMenu.Item disabled={busy} onSelect={() => { setRenameTarget(board); setNewName(board.name); }}><Pencil size={16}/> Rename</DropdownMenu.Item>
                <DropdownMenu.Item disabled={busy} onSelect={() => void change(() => updateBoard(board.id, { is_active: !board.is_active }), board.is_active ? `${board.name} switched off.` : `${board.name} switched on.`)}><Power size={16}/> {board.is_active ? "Switch off" : "Switch on"}</DropdownMenu.Item>
                <DropdownMenu.Separator className="boards-menu-separator"/>
                <DropdownMenu.Item disabled={busy} onSelect={() => setRenewTarget(board)}><RefreshCw size={16}/> Generate new link</DropdownMenu.Item>
              </DropdownMenu.Content></DropdownMenu.Portal>
            </DropdownMenu.Root></td>
          </tr>)}</tbody></DataTable>}
    </section>

    <ConfirmDialog open={Boolean(renameTarget)} title="Rename board" confirmLabel={busy ? "Saving…" : "Save name"}
      onCancel={() => setRenameTarget(null)}
      onConfirm={() => { const target = renameTarget; if (!target || !newName.trim()) return; setRenameTarget(null); void change(() => updateBoard(target.id, { name: newName.trim() }), "Board renamed."); }}>
      <label className="dialog-field">Board name<TextInput maxLength={80} value={newName} onChange={(event) => setNewName(event.target.value)} /></label>
    </ConfirmDialog>

    <ConfirmDialog open={Boolean(renewTarget)} title={`New link for ${renewTarget?.name ?? "board"}`}
      description="The old link stops working at once. Open the new link on the TV afterwards."
      confirmLabel={busy ? "Working…" : "Make new link"} onCancel={() => setRenewTarget(null)}
      onConfirm={() => { const target = renewTarget; if (!target) return; setRenewTarget(null); void change(() => renewBoardCode(target.id), "New link made. Copy it to the TV."); }} />
  </div>;
}