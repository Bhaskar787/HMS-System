import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, ContactRound, FileText, MapPin, Pencil, ShieldCheck, UserRound, UsersRound } from "lucide-react";
import { toast } from "sonner";
import { fetchPatient, fetchPatientRegistrationOptions, updatePatient, type PatientDetail, type RegistrationOptions } from "../api";
import { PatientStatus } from "../PatientStatus";
import { patientDate, patientSexLabel } from "../patientFormatting";
import { useAuth } from "../../auth/AuthProvider";
import { hasPermission } from "../../auth/access";
import { isModuleEnabled } from "../../auth/access";
import { PortalRecovery } from "../PortalRecovery";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { Button, Card, LoadingState, PageHeader, SelectInput, TextInput } from "../../../shared/components/ui";

type Draft = Pick<PatientDetail, "name" | "name_local" | "sex" | "dob" | "dob_is_estimated" | "category_id">;
const draftFrom = (patient: PatientDetail): Draft => ({
  name: patient.name, name_local: patient.name_local, sex: patient.sex, dob: patient.dob,
  dob_is_estimated: patient.dob_is_estimated, category_id: patient.category_id,
});

function DetailGrid({ rows }: { rows: [string, ReactNode][] }) {
  return <dl className="patient-detail-grid">{rows.map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{value || "Not recorded"}</dd></div>
  )}</dl>;
}

function ProfileSection({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return <Card className="patient-profile-section"><div className="patient-section-heading">
    <span className="patient-section-icon" aria-hidden="true">{icon}</span><h2>{title}</h2>
  </div>{children}</Card>;
}

export default function PatientProfilePage() {
  const { patientId = "" } = useParams();
  return <PatientProfile key={patientId} patientId={patientId}/>;
}

function PatientProfile({ patientId }: { patientId: string }) {
  const { user } = useAuth();
  const canEdit = hasPermission(user, "registration.write");
  const [params, setParams] = useSearchParams();
  const editing = canEdit && params.get("edit") === "1";
  const [patient, setPatient] = useState<PatientDetail | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [options, setOptions] = useState<RegistrationOptions | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    void fetchPatient(patientId).then((item) => {
      if (active) { setPatient(item); setDraft(draftFrom(item)); }
    }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : "Could not load patient profile.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [patientId, retry]);

  useEffect(() => {
    let active = true;
    void fetchPatientRegistrationOptions().then((data) => { if (active) setOptions(data); })
      .catch(() => { /* The profile remains readable if location labels are unavailable. */ });
    return () => { active = false; };
  }, []);

  function setEditing(value: boolean) {
    const next = new URLSearchParams(params);
    if (value) next.set("edit", "1"); else next.delete("edit");
    setParams(next, { replace: true });
  }

  function cancelEdit() {
    if (patient) setDraft(draftFrom(patient));
    setEditing(false);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!draft || !draft.name.trim() || saving) return;
    setSaving(true); setError("");
    try {
      const updated = await updatePatient(patientId, {
        name: draft.name.trim(), name_local: draft.name_local.trim(), sex: draft.sex,
        dob: draft.dob, dob_is_estimated: draft.dob_is_estimated, category: draft.category_id,
      });
      setPatient(updated); setDraft(draftFrom(updated)); setEditing(false);
      toast.success("Patient profile updated.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not update patient profile.");
    } finally { setSaving(false); }
  }

  if (loading) return <LoadingState label="Loading patient profile…"/>;
  if (!patient || !draft) return <div className="page-stack">
    <PageHeader title="Patient profile unavailable"/>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    <div className="patient-profile-actions"><Button variant="secondary" onClick={() => { setError(""); setLoading(true); setRetry((value) => value + 1); }}>Retry</Button>
      <Link className="button button-secondary" to="/patients">Back to patients</Link></div>
  </div>;

  const primary = patient.contacts.find((contact) => contact.is_primary);
  const locationName = (rows: { id: number; name: string }[] | undefined, id: number | null, fallback: string) =>
    id == null ? "" : rows?.find((row) => row.id === id)?.name ?? `${fallback} ${id}`;

  return <div className="page-stack patient-profile-page">
    <Link className="patient-profile-back" to="/patients"><ArrowLeft size={16}/> Patient directory</Link>
    <PageHeader eyebrow="Patient record" title={editing ? "Edit patient profile" : "Patient profile"}
      description={editing ? "Update demographic details for this record." : "Review the patient’s registered information."}
      actions={canEdit && !editing ? <Button onClick={() => { setDraft(draftFrom(patient)); setError(""); setEditing(true); }}><Pencil size={16}/> Edit profile</Button> : undefined}/>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    <Card className="patient-profile-identity">
      <span className="patient-profile-avatar" aria-hidden="true"><UserRound size={25}/></span>
      <div className="patient-profile-identity-copy"><h2>{patient.name}</h2>
        {patient.name_local && <p>{patient.name_local}</p>}
        <div className="patient-profile-meta"><span>{patient.uhid}</span><span>Facility {patient.registered_facility}</span></div>
      </div>
      <PatientStatus status={patient.status}/>
    </Card>

    {editing ? <Card className="patient-profile-section">
      <div className="patient-section-heading"><span className="patient-section-icon"><Pencil size={18}/></span><h2>Demographic details</h2></div>
      <p className="patient-section-help">The UHID and clinical record status are managed separately.</p>
      <form className="patient-profile-form" onSubmit={(event) => void save(event)}>
        <label>Full name<TextInput required maxLength={200} value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })}/></label>
        <label>Local-language name<TextInput maxLength={200} value={draft.name_local} onChange={(event) => setDraft({ ...draft, name_local: event.target.value })}/></label>
        <label>Gender<SelectInput value={draft.sex} onChange={(event) => setDraft({ ...draft, sex: event.target.value as Draft["sex"] })}>
          {(["M", "F", "O", "U"] as const).map((sex) => <option key={sex} value={sex}>{patientSexLabel(sex)}</option>)}
        </SelectInput></label>
        <label>Date of birth<TextInput type="date" value={draft.dob ?? ""} onChange={(event) => setDraft({ ...draft, dob: event.target.value || null })}/></label>
        <label>Category<SelectInput value={draft.category_id ?? ""} disabled={!options} onChange={(event) => setDraft({ ...draft, category_id: event.target.value ? Number(event.target.value) : null })}>
          <option value="">No category</option>
          {draft.category_id && !options?.categories.some((item) => item.id === draft.category_id) && <option value={draft.category_id}>{patient.category ?? "Current category"}</option>}
          {options?.categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </SelectInput></label>
        <label className="patient-check"><input type="checkbox" checked={draft.dob_is_estimated} onChange={(event) => setDraft({ ...draft, dob_is_estimated: event.target.checked })}/> Estimated date of birth</label>
        <div className="patient-profile-actions"><Button disabled={saving || !draft.name.trim()}>{saving ? "Saving…" : "Save changes"}</Button>
          <Button type="button" variant="secondary" disabled={saving} onClick={cancelEdit}>Cancel</Button></div>
      </form>
    </Card> : <ProfileSection icon={<UserRound size={18}/>} title="Demographic details">
      <DetailGrid rows={[["Full name", patient.name], ["Local-language name", patient.name_local], ["Gender", patientSexLabel(patient.sex)],
        ["Date of birth", `${patientDate(patient.dob)}${patient.dob && patient.dob_is_estimated ? " (estimated)" : ""}`],
        ["Category", patient.category], ["Registered facility", patient.registered_facility]]}/>
    </ProfileSection>}

    <div className="patient-profile-sections">
      <ProfileSection icon={<ContactRound size={18}/>} title="Contact details">
        {patient.contacts.length ? <DetailGrid rows={patient.contacts.map((contact, index) => [
          `${contact.kind} ${index + 1}`, `${contact.value}${contact.is_primary ? " · Primary" : ""}${contact.is_verified ? " · Verified" : ""}`,
        ])}/> : <p className="patient-section-empty">No contact details recorded.</p>}
        {primary && <p className="patient-section-help">Primary contact is marked above.</p>}
      </ProfileSection>
      <ProfileSection icon={<MapPin size={18}/>} title="Addresses">
        {patient.addresses.length ? patient.addresses.map((address, index) => <div className="patient-record-entry" key={index}>
          <strong>{address.kind}{address.is_current ? " · Current" : ""}</strong>
          <p>{[address.street, address.ward_no != null ? `Ward ${address.ward_no}` : "",
            locationName(options?.local_levels, address.local_level_id, "Local level"),
            locationName(options?.districts, address.district_id, "District"),
            locationName(options?.provinces, address.province_id, "Province")].filter(Boolean).join(", ") || "Address details not recorded"}</p>
        </div>) : <p className="patient-section-empty">No addresses recorded.</p>}
      </ProfileSection>
      <ProfileSection icon={<ShieldCheck size={18}/>} title="Identifiers">
        {patient.identifiers.length ? patient.identifiers.map((item, index) => <div className="patient-record-entry" key={index}>
          <strong>{item.kind}</strong><p>{item.value_last4 ? `Ending in ${item.value_last4}` : "Number unavailable"}{item.issuer ? ` · ${item.issuer}` : ""}{!item.is_active ? " · Inactive" : ""}</p>
        </div>) : <p className="patient-section-empty">No additional identifiers recorded.</p>}
      </ProfileSection>
      <ProfileSection icon={<UsersRound size={18}/>} title="Relationships">
        {patient.relationships.length ? patient.relationships.map((item, index) => <div className="patient-record-entry" key={index}>
          <strong>{item.name}</strong><p>{[item.relation, item.phone, item.is_guardian ? "Guardian" : "", item.is_emergency_contact ? "Emergency contact" : ""].filter(Boolean).join(" · ")}</p>
        </div>) : <p className="patient-section-empty">No relationships recorded.</p>}
      </ProfileSection>
    </div>
    {!editing && canEdit && hasPermission(user, "portal.recover_account") && isModuleEnabled(user, "portal") &&
      <PortalRecovery patientId={patientId} />}
    <div className="patient-profile-footnote"><FileText size={15}/> Patient record · {patient.uhid}</div>
  </div>;
}
