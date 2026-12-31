import { SelectInput, TextInput } from "../../shared/components/ui";
import type { Setup } from "./api";
import { ANAESTHESIA } from "./presentation";

export type SlotValue = { theatre: string; surgeon: string; anaesthetist: string; anaesthesia: string; starts: string; ends: string };

/** Theatre, team and time. The server refuses any overlap for the theatre, the doctors or the patient. */
export function Slot({ setup, value, onChange, required }: { setup: Setup; value: SlotValue; onChange: (value: SlotValue) => void; required: boolean }) {
  const set = (change: Partial<SlotValue>) => onChange({ ...value, ...change });
  const doctors = (without: string) => setup.doctors.filter((row) => String(row.id) !== without)
    .map((row) => <option key={row.id} value={row.id}>{row.name}{row.specialty && ` (${row.specialty})`}</option>);
  return <div className="form-grid">
    <label>Theatre<SelectInput required value={value.theatre} onChange={(event) => set({ theatre: event.target.value })}><option value="">Choose</option>
      {setup.theatres.filter((row) => row.is_active).map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</SelectInput></label>
    <label>Surgeon<SelectInput required value={value.surgeon} onChange={(event) => set({ surgeon: event.target.value })}><option value="">Choose</option>{doctors(value.anaesthetist)}</SelectInput></label>
    <label>Anaesthesia<SelectInput required value={value.anaesthesia} onChange={(event) => set({ anaesthesia: event.target.value })}><option value="">Choose</option>
      {Object.entries(ANAESTHESIA).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
    <label>Anaesthetist<SelectInput required={value.anaesthesia !== "local"} value={value.anaesthetist} onChange={(event) => set({ anaesthetist: event.target.value })}>
      <option value="">{value.anaesthesia === "local" ? "None" : "Choose"}</option>{doctors(value.surgeon)}</SelectInput></label>
    <label>Starts<TextInput type="datetime-local" required={required || Boolean(value.ends)} value={value.starts} onChange={(event) => set({ starts: event.target.value })} /></label>
    <label>Ends<TextInput type="datetime-local" required={required || Boolean(value.starts)} min={value.starts} value={value.ends} onChange={(event) => set({ ends: event.target.value })} /></label>
  </div>;
}
