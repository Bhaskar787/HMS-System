import { useEffect, useState, type FormEvent } from "react";
import { fetchPatientRegistrationOptions, registerPatient, type RegistrationOptions } from "./api";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button } from "../../shared/components/ui";
import { Link } from "react-router-dom";

function nepalToday() {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

type Props = { facility: string; onError: (message: string | null) => void; onNotice: (message: string | null) => void };
const emptyOptions: RegistrationOptions = { categories: [], provinces: [], districts: [], local_levels: [] };

export default function PatientRegistrationForm({ facility, onError, onNotice }: Props) {
  const [options, setOptions] = useState(emptyOptions);
  const [loadingOptions, setLoadingOptions] = useState(true);
  const [optionsFailed, setOptionsFailed] = useState(false);
  const [name, setName] = useState(""); const [nameLocal, setNameLocal] = useState("");
  const [sex, setSex] = useState<"M" | "F" | "O" | "U">("F"); const [dob, setDob] = useState("");
  const [estimated, setEstimated] = useState(false); const [category, setCategory] = useState("");
  const [phone, setPhone] = useState(""); const [email, setEmail] = useState("");
  const [province, setProvince] = useState(""); const [district, setDistrict] = useState(""); const [localLevel, setLocalLevel] = useState("");
  const [addressKind, setAddressKind] = useState<"permanent" | "temporary">("permanent"); const [ward, setWard] = useState(""); const [street, setStreet] = useState("");
  const [relationships, setRelationships] = useState([{ name: "", phone: "", relation: "", is_guardian: true, is_emergency_contact: false, related_uhid: "" }]);
  const [identifiers, setIdentifiers] = useState([{ kind: "", value: "", issuer: "" }]);
  const [consent, setConsent] = useState(false); const [registeredUhid, setRegisteredUhid] = useState(""); const [registeredPatientId, setRegisteredPatientId] = useState(""); const [busy, setBusy] = useState(false);
  const [optionsRetry, setOptionsRetry] = useState(0);
  useEffect(() => {
    let active = true;
    void fetchPatientRegistrationOptions().then((data) => { if (active) { setOptions(data); setOptionsFailed(false); } })
      .catch((e: Error) => { if (active) { setOptionsFailed(true); onError(e.message); } })
      .finally(() => { if (active) setLoadingOptions(false); });
    return () => { active = false; };
  }, [onError, optionsRetry]);
  const districts = options.districts.filter((item) => !province || item.province_id === Number(province));
  const localLevels = options.local_levels.filter((item) => district ? item.district_id === Number(district) : !province || options.districts.find((d) => d.id === item.district_id)?.province_id === Number(province));
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); onError(null); onNotice(null); setBusy(true); setRegisteredUhid(""); setRegisteredPatientId("");
    const hasAddress = Boolean(province || district || localLevel || ward.trim() || street.trim());
    try {
      const result = await registerPatient({ name, name_local: nameLocal, sex, dob, dob_is_estimated: estimated, category: category ? Number(category) : null,
        contacts: [...(phone ? [{ kind: "mobile" as const, value: phone, is_primary: true }] : []), ...(email ? [{ kind: "email" as const, value: email, is_primary: true }] : [])],
        addresses: hasAddress ? [{ kind: addressKind, province: province ? Number(province) : null, district: district ? Number(district) : null, local_level: localLevel ? Number(localLevel) : null, ward_no: ward ? Number(ward) : null, street, is_current: true }] : [],
        relationships: relationships.filter((item) => item.name.trim() && item.relation.trim()),
        identifiers: identifiers.filter((item) => item.kind && item.value.trim()),
        consents: consent ? [{ kind: "treatment_and_data", text_version: "1.0" }] : [],
      });
      setRegisteredUhid(result.uhid); setRegisteredPatientId(result.id); onNotice(`Patient registered at ${result.registered_facility}.`);
      setName(""); setNameLocal(""); setSex("F"); setDob(""); setEstimated(false); setCategory("");
      setPhone(""); setEmail(""); setAddressKind("permanent"); setProvince(""); setDistrict(""); setLocalLevel(""); setWard(""); setStreet("");
      setRelationships([{ name: "", phone: "", relation: "", is_guardian: true, is_emergency_contact: false, related_uhid: "" }]);
      setIdentifiers([{ kind: "", value: "", issuer: "" }]); setConsent(false);
    } catch (reason) { onError(reason instanceof Error ? reason.message : "Could not register patient"); }
    finally { setBusy(false); }
  }
  return <section><form className="card registration-form" onSubmit={(event) => void submit(event)}>
    <h2>Patient identity</h2><p className="lead">Register a patient at facility {facility}. Fields marked with * are required.</p>
    {optionsFailed && <div className="patient-profile-actions"><Button type="button" variant="secondary" onClick={() => { setLoadingOptions(true); setOptionsFailed(false); onError(null); setOptionsRetry((n) => n + 1); }}>Retry loading options</Button></div>}
    <div className="form-grid"><label>Full name *<input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" /></label><label>Full name in local language<input maxLength={200} value={nameLocal} onChange={(e) => setNameLocal(e.target.value)} /></label>
      <label>Sex *<select value={sex} onChange={(e) => setSex(e.target.value as "M" | "F" | "O" | "U")}><option value="F">Female</option><option value="M">Male</option><option value="O">Other</option><option value="U">Unknown</option></select></label><label>Date of birth *<input required type="date" value={dob} max={nepalToday()} onChange={(e) => setDob(e.target.value)} /></label>
      <label className="check-option"><input type="checkbox" checked={estimated} onChange={(e) => setEstimated(e.target.checked)} />Date of birth is estimated</label><label>Patient category<select value={category} onChange={(e) => setCategory(e.target.value)}><option value="">Select category</option>{options.categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label></div>
    <h3>Contact details</h3><div className="form-grid"><label>Mobile phone<input type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} autoComplete="tel" /></label><label>Email address<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" /></label></div>
    <h3>Address (optional)</h3><div className="form-grid"><label>Address type<select value={addressKind} onChange={(e) => setAddressKind(e.target.value as "permanent" | "temporary")}><option value="permanent">Permanent</option><option value="temporary">Temporary</option></select></label><label>Province<select value={province} onChange={(e) => { setProvince(e.target.value); setDistrict(""); setLocalLevel(""); }}><option value="">Select province</option>{options.provinces.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></label><label>District<select value={district} onChange={(e) => { setDistrict(e.target.value); setLocalLevel(""); }}><option value="">Select district</option>{districts.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></label><label>Local level<select value={localLevel} onChange={(e) => setLocalLevel(e.target.value)}><option value="">Select local level</option>{localLevels.map((v) => <option key={v.id} value={v.id}>{v.name} · {v.kind}</option>)}</select></label><label>Ward number<input type="number" min="1" max="99" value={ward} onChange={(e) => setWard(e.target.value)} /></label><label>Street / locality<input maxLength={200} value={street} onChange={(e) => setStreet(e.target.value)} autoComplete="street-address" /></label></div>
    <h3>Guardian or relationship (optional)</h3>{relationships.map((item, i) => <fieldset className="form-grid" key={i}><legend>Relationship {i + 1}</legend><label>Name<input value={item.name} onChange={(e) => setRelationships((rows) => rows.map((r, n) => n === i ? { ...r, name: e.target.value } : r))} /></label><label>Relationship<input value={item.relation} onChange={(e) => setRelationships((rows) => rows.map((r, n) => n === i ? { ...r, relation: e.target.value } : r))} placeholder="Parent, spouse, guardian" /></label><label>Phone<input type="tel" value={item.phone} onChange={(e) => setRelationships((rows) => rows.map((r, n) => n === i ? { ...r, phone: e.target.value } : r))} /></label><label>Related patient UHID (optional)<input value={item.related_uhid} onChange={(e) => setRelationships((rows) => rows.map((r, n) => n === i ? { ...r, related_uhid: e.target.value } : r))} /></label><label className="check-option"><input type="checkbox" checked={item.is_guardian} onChange={(e) => setRelationships((rows) => rows.map((r, n) => n === i ? { ...r, is_guardian: e.target.checked } : r))} />Guardian</label><label className="check-option"><input type="checkbox" checked={item.is_emergency_contact} onChange={(e) => setRelationships((rows) => rows.map((r, n) => n === i ? { ...r, is_emergency_contact: e.target.checked } : r))} />Emergency contact</label>{relationships.length > 1 && <Button type="button" variant="secondary" onClick={() => setRelationships((rows) => rows.filter((_, n) => n !== i))}>Remove</Button>}</fieldset>)}<Button type="button" variant="secondary" onClick={() => setRelationships((rows) => [...rows, { name: "", phone: "", relation: "", is_guardian: false, is_emergency_contact: false, related_uhid: "" }])}>Add relationship</Button>
    <h3>Additional identifiers (optional)</h3>{identifiers.map((item, i) => <fieldset className="form-grid" key={i}><legend>Identifier {i + 1}</legend><label>Identifier type<select value={item.kind} onChange={(e) => setIdentifiers((rows) => rows.map((r, n) => n === i ? { ...r, kind: e.target.value } : r))}><option value="">Select type</option><option value="citizenship">Citizenship certificate</option><option value="national_id">National ID</option><option value="passport">Passport</option><option value="hib">Health Insurance Board number</option><option value="ssf">Social Security Fund ID</option><option value="corporate">Corporate employee ID</option><option value="legacy">Legacy hospital ID</option></select></label><label>Identifier number<input value={item.value} onChange={(e) => setIdentifiers((rows) => rows.map((r, n) => n === i ? { ...r, value: e.target.value } : r))} /></label><label>Issuer<input value={item.issuer} onChange={(e) => setIdentifiers((rows) => rows.map((r, n) => n === i ? { ...r, issuer: e.target.value } : r))} /></label>{identifiers.length > 1 && <Button type="button" variant="secondary" onClick={() => setIdentifiers((rows) => rows.filter((_, n) => n !== i))}>Remove</Button>}</fieldset>)}<Button type="button" variant="secondary" onClick={() => setIdentifiers((rows) => [...rows, { kind: "", value: "", issuer: "" }])}>Add identifier</Button>
    <label className="check-option consent-choice"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />Treatment and data consent was granted and documented (version 1.0)</label>
    <Button type="submit" disabled={busy || loadingOptions}>{busy ? "Registering…" : loadingOptions ? "Loading registration options…" : "Register patient"}</Button>
    {registeredUhid && <FeedbackMessage kind="notice">UHID: <strong>{registeredUhid}</strong>{registeredPatientId && <> · <Link to={`/patients/${encodeURIComponent(registeredPatientId)}`}>View patient profile</Link> · <Link to="/patients">Open patient directory</Link></>}</FeedbackMessage>}
  </form></section>;
}
