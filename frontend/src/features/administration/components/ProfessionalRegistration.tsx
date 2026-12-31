/* eslint-disable react-refresh/only-export-components */
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { api } from "../../../shared/api/client";
import { Button, Card, TextInput } from "../../../shared/components/ui";

type Registration = { council: string; registration_no: string; specialty: string; valid_until: string | null };

export const professions = {
  "Nurse": { council: "NNC", name: "Nepal Nursing Council", resource: "nurses" },
  "Pathologist": { council: "NMC", name: "Nepal Medical Council", resource: "pathologists" },
  "Doctor": { council: "NMC", name: "Nepal Medical Council", resource: "doctors" },
  "Radiologist": { council: "NMC", name: "Nepal Medical Council", resource: "radiologists" },
  "Lab technologist": { council: "NHPC", name: "Nepal Health Professional Council", resource: "lab-technologists" },
  "Pharmacist": { council: "NPC", name: "Nepal Pharmacy Council", resource: "pharmacists" },
} as const;
export type ClinicalRole = keyof typeof professions;

export function ProfessionalRegistration({ staffCode, role }: { staffCode: string; role: ClinicalRole }) {
  const { council, name, resource } = professions[role];
  const [record, setRecord] = useState<Registration | null>(null);
  const [busy, setBusy] = useState(false);
  const endpoint = `/api/v1/clinical-setup/professions/${resource}/${encodeURIComponent(staffCode)}/registration/`;
  async function open() {
    setBusy(true);
    try { setRecord(await api<Registration>(endpoint)); }
    catch (error) { toast.error(error instanceof Error ? error.message : "Could not load registration"); }
    finally { setBusy(false); }
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!record) return;
    setBusy(true);
    try {
      await api<Registration>(endpoint, { method: "POST", body: JSON.stringify({ ...record, council, valid_until: record.valid_until || null }) });
      setRecord(null);
      toast.success(`${role} registration saved`);
    } catch (error) { toast.error(error instanceof Error ? error.message : "Could not save registration"); }
    finally { setBusy(false); }
  }
  return <Card><h2>{role} registration</h2>
    <p>Record the verified {name} registration for this staff member.</p>
    {record && record.council !== council ? <div role="alert" className="space-y-3">
      <p>This staff member already has a {record.council} registration. The existing council record cannot be replaced here.</p>
      <Button type="button" variant="secondary" onClick={() => setRecord(null)}>Close</Button>
    </div> : !record ? <Button type="button" disabled={busy} onClick={() => void open()}>Open registration</Button> :
      <form className="clinical-setup-form" onSubmit={event => void save(event)}>
        <label>Professional council<TextInput value={`${name} (${council})`} disabled /></label>
        <label>Registration number<TextInput required maxLength={50} value={record.registration_no} onChange={e => setRecord({ ...record, registration_no: e.target.value })} /></label>
        <label>Specialty<TextInput maxLength={100} value={record.specialty} onChange={e => setRecord({ ...record, specialty: e.target.value })} /></label>
        <label>Valid until (optional)<TextInput type="date" value={record.valid_until ?? ""} onChange={e => setRecord({ ...record, valid_until: e.target.value || null })} /></label>
        <Button type="submit" disabled={busy}>Save registration</Button>
        <Button type="button" variant="secondary" onClick={() => setRecord(null)}>Cancel</Button>
      </form>}
  </Card>;
}
