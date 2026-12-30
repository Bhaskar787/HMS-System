import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, ContactRound, FileText, MapPin, Pencil, ShieldCheck, UserRound, UsersRound } from "lucide-react";
import { toast } from "sonner";
import { fetchPatient, fetchPatientRegistrationOptions, type PatientDetail, type RegistrationOptions } from "../api";
import { PatientStatus } from "../PatientStatus";
import { patientDate, patientSexLabel } from "../patientFormatting";
import { useAuth } from "../../auth/AuthProvider";
import { canManagePatientAccess, hasPermission, isModuleEnabled } from "../../auth/access";
import { PatientCorrectionPanel, PatientCorrectionHistory } from "../PatientCorrectionPanel";
import { PatientLifecyclePanel } from "../PatientLifecyclePanel";
import { PortalRecovery } from "../PortalRecovery";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { Button, Card, LoadingState, PageHeader } from "../../../shared/components/ui";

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
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    let sequence = 0;
    const load = () => {
      if (document.visibilityState === "hidden") return;
      const id = ++sequence;
      void fetchPatient(patientId).then((item) => {
        if (active && id === sequence) {
          setPatient(item);
          // Preserve a draft while the user is editing.
          setDraft(previous => previous ?? draftFrom(item));
          setError("");
        }
      }).catch((reason: unknown) => {
        if (active && id === sequence) {
          setError(reason instanceof Error ? reason.message : "Could not load patient profile.");
        }
      }).finally(() => { if (active && id === sequence) setLoading(false); });
    };
    load();
    const timer = window.setInterval(load, 60_000);
    window.addEventListener("focus", load);
    document.addEventListener("visibilitychange", load);
    return () => {
      active = false; window.clearInterval(timer);
      window.removeEventListener("focus", load); document.removeEventListener("visibilitychange", load);
    };
  }, [patientId, retry, revision]);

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
    {!editing && canManagePatientAccess(user) && <Link className="button button-secondary" to={`/patients/department-access?patient=${encodeURIComponent(patientId)}`}>Request department access</Link>}
    {!editing && (hasPermission(user, "registration.review_duplicates") || hasPermission(user, "registration.merge_patient") || hasPermission(user, "registration.read_merge_history")) &&
      <Link className="button button-secondary" to={`/patients/duplicates?source=${encodeURIComponent(patientId)}`}>Review duplicates and merge history</Link>}
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
    <Card className="patient-profile-identity">
      <span className="patient-profile-avatar" aria-hidden="true"><UserRound size={25}/></span>
      <div className="patient-profile-identity-copy"><h2>{patient.name}</h2>
        {patient.name_local && <p>{patient.name_local}</p>}
        <div className="patient-profile-meta"><span>{patient.uhid}</span><span>Facility {patient.registered_facility}</span></div>
      </div>
      <PatientStatus status={patient.status}/>
    </Card>

    {editing ? <PatientCorrectionPanel patient={patient} options={options}
      permissions={user?.permissions ?? []}
      onCancel={cancelEdit} onSaved={updated => { setPatient(updated); setRevision(value => value + 1); setDraft(draftFrom(updated)); setEditing(false); toast.success("Correction saved."); }}/ > : <ProfileSection icon={<UserRound size={18}/>} title="Demographic details">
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
    {!editing && hasPermission(user, "registration.read") && hasPermission(user, "registration.read_correction_history") && <PatientCorrectionHistory key={patientId + revision} patientId={patientId}/>}
    {!editing && <PatientLifecyclePanel patientId={patientId}/> }
    {!editing && canEdit && hasPermission(user, "portal.recover_account") && isModuleEnabled(user, "portal") &&
      <PortalRecovery patientId={patientId} />}
    <div className="patient-profile-footnote"><FileText size={15}/> Patient record · {patient.uhid}</div>
  </div>;
}
