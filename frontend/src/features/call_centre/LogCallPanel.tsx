import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { useLoad, useSave } from "../ipd/hooks";
import { fetchCallTakers, logCall, type LinkedPatient, type NextStep } from "./api";
import { hospitalDay, PURPOSES, RELATIONS } from "./presentation";
import { CallerPatient, NextStepFields } from "./shared";

const EMPTY = { caller_name: "", caller_phone: "", relation: "self", purpose: "", notes: "", assigned_to: "" };

export default function LogCallPanel({ open }: { open: (id: string) => void }) {
  const { user } = useAuth();
  const [form, setForm] = useState(EMPTY);
  const [step, setStep] = useState<NextStep>(() => ({ outcome: "", follow_up_on: hospitalDay() }));
  const [patient, setPatient] = useState<LinkedPatient | null>(null);
  const { data: staff } = useLoad(fetchCallTakers, "Could not load the staff list.");
  const { busy, save, error } = useSave();
  const set = (change: Partial<typeof EMPTY>) => setForm({ ...form, ...change });

  async function submit(event: FormEvent) {
    event.preventDefault();
    const { assigned_to, ...details } = form;
    await save(async () => {
      const row = await logCall({ ...details, ...step, patient_id: patient?.id ?? null, assigned_to_id: assigned_to ? Number(assigned_to) : null });
      toast.success(`Call ${row.number} is logged.`);
      open(row.id);
    });
  }

  return <Card className="er-stack">
    <h2>Log a call</h2>
    <form className="er-stack call-form" onSubmit={(event) => void submit(event)}>
      <div className="form-grid">
        <label>Caller's name<TextInput required maxLength={120} value={form.caller_name} onChange={(event) => set({ caller_name: event.target.value })} /></label>
        <label>Phone{step.outcome && " (optional)"}<TextInput type="tel" required={!step.outcome} maxLength={20} value={form.caller_phone} onChange={(event) => set({ caller_phone: event.target.value })} /></label>
        <label>Who is calling?<SelectInput value={form.relation} onChange={(event) => set({ relation: event.target.value })}>
          {Object.entries(RELATIONS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
        <label>Reason for the call<SelectInput required value={form.purpose} onChange={(event) => set({ purpose: event.target.value })}>
          <option value="">Choose</option>{Object.entries(PURPOSES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</SelectInput></label>
        <NextStepFields value={step} onChange={setStep} />
        {!step.outcome && <label>Who rings back?<SelectInput value={form.assigned_to} onChange={(event) => set({ assigned_to: event.target.value })}>
          <option value="">Anyone at the desk</option>{staff?.map((person) => <option key={person.id} value={person.id}>{person.name}</option>)}</SelectInput></label>}
      </div>
      <label>What they asked (optional)<textarea className="text-input" rows={2} maxLength={500} value={form.notes} onChange={(event) => set({ notes: event.target.value })} />
        <span className="field-help">Do not write symptoms or results here.</span></label>
      {hasPermission(user, "registration.read") && <fieldset><legend>Patient (optional, needed to book)</legend>
        <CallerPatient chosen={patient} onChoose={setPatient} /></fieldset>}
      {error}
      <div><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save call"}</Button></div>
    </form>
  </Card>;
}
