import { useState, type ReactNode } from "react";
import { Button, Card, SelectInput, TextInput } from "../../shared/components/ui";
import { analyzerGrant } from "../auth/access";
import { useAuth } from "../auth/AuthProvider";
import { type CatalogueVersion, type LabPage, type LabRow, type Parameter, writeLab } from "./api";
import { ConfirmCommand, LabList, LoadState, ReviewDialog, Status, dateTime, useCommand, useLab } from "./components";

const devices = "instruments/";
type Credential = LabRow & { created_at: string; revoked_at: string | null };
type Device = LabRow & {
  code: string; name: string; facility: string; department: string; status: string; active_profile_id: string | null;
};
type DeviceDetail = Device & { latest_credential: Credential | null };
type Mapping = { instrument_test_code: string; instrument_unit: string; test_version_id: string; parameter_id: string; unit_id: string | null };
type Profile = LabRow & { number: number; interface: string; message_version: number; max_payload_bytes: number; mappings: Mapping[]; approved: boolean };
type CatalogueDetail = CatalogueVersion & { parameters: Parameter[] };

export default function AnalyzerDevices() {
  const { user } = useAuth();
  const configure = analyzerGrant(user, "configure");
  const approve = analyzerGrant(user, "approve_profile");
  const [id, setId] = useState("");
  const [register, setRegister] = useState(false);
  const [revision, setRevision] = useState(0);
  const refresh = () => setRevision(value => value + 1);

  return <div className="lab-stack">
    {configure && <div><Button onClick={() => setRegister(true)}>Register analyzer</Button></div>}
    {register && <Registration close={() => setRegister(false)} registered={row => {
      setRegister(false); setId(row.id); refresh();
    }} />}
    {id && <DeviceWorkspace key={id} id={id} configure={configure} approve={approve}
      close={() => setId("")} refreshed={refresh} />}
    <LabList<Device> title="Registered analyzers" path={devices} refresh={revision}
      filters={[{ name: "q", label: "Device code or name" },
        { name: "status", label: "Device status", choices: ["disabled", "active", "suspended"] }]}>
      {row => <><div><strong>{row.code} · {row.name}</strong><div className="lab-muted">{row.facility} · {row.department}</div></div>
        <Status value={row.status} /><Button variant="secondary" onClick={() => setId(row.id)}>Open device</Button></>}
    </LabList>
  </div>;
}

function Registration({ close, registered }: { close: () => void; registered: (row: Device) => void }) {
  const cmd = useCommand();
  return <ReviewDialog title="Register synthetic analyzer" busy={cmd.busy} close={close}>
    <form className="lab-stack" onSubmit={event => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      void cmd.run(signal => writeLab<Device>(devices, { code: form.get("code"), name: form.get("name") }, signal), registered);
    }}>
      <div className="lab-fields">
        <label>Device code<TextInput name="code" maxLength={32} required /></label>
        <label>Device name<TextInput name="name" maxLength={120} required /></label>
      </div>
      {cmd.message && <p className="lab-error" role="alert">{cmd.message}</p>}
      <div className="lab-actions"><Button type="button" variant="secondary" onClick={close} disabled={cmd.busy}>Close</Button>
        <Button type="submit" disabled={cmd.busy}>Register device</Button></div>
    </form>
  </ReviewDialog>;
}

function DeviceWorkspace({ id, configure, approve, close, refreshed }: {
  id: string; configure: boolean; approve: boolean; close: () => void; refreshed: () => void;
}) {
  const [revision, setRevision] = useState(0);
  const [profile, setProfile] = useState<Profile>();
  const [action, setAction] = useState<"suspend" | "revoke" | "rotate" | "draft" | "approve">();
  const root = devices + id + "/";
  const device = useLab<DeviceDetail>(root, false, revision);
  const latest = useLab<LabPage<Profile>>(root + "profiles/?page_size=1", false, revision);
  const head = latest.data?.results[0];

  function update() {
    setAction(undefined); setProfile(undefined);
    setRevision(value => value + 1); refreshed();
  }

  return <div className="lab-stack">
    <Card>
      <div className="lab-actions"><h2>Analyzer configuration</h2>
        <Button variant="quiet" onClick={close}>Close device</Button></div>
      <LoadState state={device}>{row => <>
        <p><strong>{row.name}</strong> · {row.code} · <Status value={row.status} /></p>
        <p className="lab-muted">{row.facility} · {row.department} · Device ID {row.id}</p>
        <p>{row.latest_credential
          ? `Latest credential ${row.latest_credential.revoked_at ? "revoked" : "issued"} ${dateTime(row.latest_credential.revoked_at ?? row.latest_credential.created_at)}`
          : "No device credential has been issued."}</p>
        {configure && <div className="lab-actions">
          <Button variant="secondary" disabled={latest.loading || Boolean(latest.error)} onClick={() => setAction("draft")}>Create profile draft</Button>
          {row.status === "active" && <Button variant="secondary" onClick={() => setAction("rotate")}>Rotate device credential</Button>}
          {row.latest_credential && !row.latest_credential.revoked_at &&
            <Button variant="secondary" onClick={() => setAction("revoke")}>Revoke device credential</Button>}
          {row.status === "active" && <Button variant="secondary" onClick={() => setAction("suspend")}>Suspend device</Button>}
        </div>}
        {action === "rotate" && configure && <CredentialIssue
          close={() => setAction(undefined)} changed={update} path={root + "credentials/rotate/"}
          expected={row.latest_credential?.id ?? null} />}
        {action === "revoke" && configure && row.latest_credential && <ConfirmCommand
          title="Revoke device credential" description="This credential cannot authenticate again."
          close={() => setAction(undefined)} done={update} danger
          execute={(_reason, signal) => writeLab(root + `credentials/${row.latest_credential?.id}/revoke/`, {}, signal)} />}
        {action === "suspend" && configure && <ConfirmCommand title="Suspend device"
          description="Suspension revokes the active credential. Reactivation requires a newly approved profile."
          close={() => setAction(undefined)} done={update} danger
          execute={(_reason, signal) => writeLab(root + "suspend/", {}, signal)} />}
        {action === "draft" && configure && !latest.loading && <ProfileDraft
          path={root + "profiles/"} previous={head} close={() => setAction(undefined)} saved={update} />}
        {profile && <ProfileSummary profile={profile} activeId={row.active_profile_id}>
          {approve && head?.id === profile.id && !profile.approved && <Button onClick={() => setAction("approve")}>
            Approve and activate profile
          </Button>}
        </ProfileSummary>}
        {action === "approve" && approve && profile && <ConfirmCommand
          title="Approve and activate profile" description={`Approve profile v${profile.number} and its exact mappings independently.`}
          close={() => setAction(undefined)} done={update}
          execute={(_reason, signal) => writeLab(root + `profiles/${profile.id}/activate/`, {}, signal)} />}
      </>}</LoadState>
    </Card>
    <LabList<Profile> title="Analyzer profile history" path={root + "profiles/"} refresh={revision}>
      {row => <><div><strong>Profile v{row.number}</strong><div>{row.mappings.length} mappings · {row.max_payload_bytes} byte limit</div></div>
        <Status value={row.id === device.data?.active_profile_id ? "active" : row.approved ? "approved" : "draft"} />
        <Button variant="secondary" onClick={() => setProfile(row)}>Review profile v{row.number}</Button></>}
    </LabList>
  </div>;
}

function CredentialIssue({ path, expected, close, changed }: {
  path: string; expected: string | null; close: () => void; changed: () => void;
}) {
  const cmd = useCommand();
  const [authorization, setAuthorization] = useState("");
  return <ReviewDialog title="Rotate device credential" busy={cmd.busy} close={authorization ? changed : close}>
    {authorization ? <div className="lab-stack">
      <p>This machine authorization value is shown once. Transfer it to the approved private credential store before closing.</p>
      <label>One-time device authorization<textarea className="text-input" rows={4} value={authorization} readOnly spellCheck={false} autoComplete="off" /></label>
      <Button onClick={changed}>Close one-time credential</Button>
    </div> : <div className="lab-stack">
      <p>Issuing a credential revokes any existing active credential for this device.</p>
      {cmd.message && <p className="lab-error" role="alert">{cmd.message}</p>}
      <div className="lab-actions"><Button variant="secondary" onClick={close} disabled={cmd.busy}>Close</Button>
        <Button disabled={cmd.busy || Boolean(cmd.message)} onClick={() => void cmd.run(
          signal => writeLab<{ authorization: string }>(path, { expected_latest_credential: expected }, signal),
          result => setAuthorization(result.authorization),
        )}>Issue one-time credential</Button></div>
    </div>}
  </ReviewDialog>;
}

function ProfileSummary({ profile, activeId, children }: { profile: Profile; activeId: string | null; children?: ReactNode }) {
  return <section className="lab-stack">
    <h3>Profile v{profile.number}</h3>
    <p><Status value={profile.id === activeId ? "active" : profile.approved ? "approved" : "draft"} />
      {" "} · Synthetic JSON v{profile.message_version} · {profile.max_payload_bytes} bytes</p>
    {profile.mappings.length ? <div className="lab-rows">{profile.mappings.map(row => <div key={row.instrument_test_code} className="lab-row">
      <div><strong>{row.instrument_test_code}</strong><div>Wire unit: {row.instrument_unit || "None"}</div></div>
      <div className="lab-muted">Catalogue v. ID {row.test_version_id}<br />Parameter {row.parameter_id}<br />Unit {row.unit_id ?? "None"}</div>
    </div>)}</div> : <p>No mappings in this version.</p>}
    <div>{children}</div>
  </section>;
}

function ProfileDraft({ path, previous, close, saved }: { path: string; previous?: Profile; close: () => void; saved: () => void }) {
  const [mappings, setMappings] = useState<Mapping[]>(previous?.mappings ?? []);
  const [versionId, setVersionId] = useState("");
  const [code, setCode] = useState("");
  const [parameterId, setParameterId] = useState("");
  const [wireCode, setWireCode] = useState("");
  const [wireUnit, setWireUnit] = useState("");
  const [maximum, setMaximum] = useState(previous?.max_payload_bytes ?? 8192);
  const detail = useLab<CatalogueDetail>(versionId ? `catalogue/versions/${versionId}/` : null);
  const cmd = useCommand();
  const parameter = detail.data?.parameters.find(row => row.id === parameterId);
  const duplicate = mappings.some(entry => entry.instrument_test_code === wireCode);
  const allowed = parameter && /^[A-Z][A-Z0-9_-]{0,31}$/.test(wireCode) &&
    (!parameter.unit_id || (/^[ -~]{1,24}$/.test(wireUnit) && wireUnit.trim().length > 0)) && !duplicate;
  const pendingMapping = Boolean(versionId || wireCode || wireUnit);

  function add() {
    if (!parameter || !allowed) return;
    setMappings(rows => [...rows, {
      instrument_test_code: wireCode, instrument_unit: parameter.unit_id ? wireUnit : "",
      test_version_id: versionId, parameter_id: parameter.id, unit_id: parameter.unit_id,
    }]);
    setWireCode(""); setWireUnit(""); setParameterId(""); setVersionId("");
  }

  return <ReviewDialog title="Create profile draft" close={close} busy={cmd.busy}>
    <div className="lab-stack">
      <label>Payload limit in bytes<TextInput type="number" min={512} max={16384} value={maximum} onChange={event => setMaximum(Number(event.target.value))} /></label>
      {mappings.map(row => <div className="lab-row" key={row.instrument_test_code}>
        <div><strong>{row.instrument_test_code}</strong> · {row.instrument_unit || "No unit"}<div className="lab-muted">Parameter {row.parameter_id}</div></div>
        <Button variant="quiet" onClick={() => setMappings(rows => rows.filter(other => other !== row))}>Remove mapping</Button>
      </div>)}
      <form className="lab-filters" onSubmit={event => {
        event.preventDefault(); setCode(String(new FormData(event.currentTarget).get("code")).trim().toUpperCase());
      }}>
        <label>Published test code<TextInput name="code" required maxLength={32} /></label>
        <Button type="submit" variant="secondary">Find published test</Button>
      </form>
      {code && !versionId && <LabList<CatalogueVersion> key={code} path="catalogue/" title="Published catalogue versions" base={{ scope: "history", code }}>
        {row => row.kind === "single" ? <><strong>{row.name} · v{row.number}</strong>
          <Button variant="secondary" onClick={() => setVersionId(row.id)}>Select test version</Button></> : <span>{row.name} · Panel</span>}
      </LabList>}
      {versionId && <LoadState state={detail}>{row => <>
        <p>{row.name} · v{row.number}</p>
        <div className="lab-fields">
          <label>Mapped parameter<SelectInput value={parameterId} onChange={event => { setParameterId(event.target.value); setWireUnit(""); }}>
            <option value="">Select parameter</option>{row.parameters.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </SelectInput></label>
          <label>Instrument test code<TextInput maxLength={32} value={wireCode} onChange={event => setWireCode(event.target.value.toUpperCase())} /></label>
          {parameter?.unit_id && <label>Exact wire unit label<TextInput value={wireUnit} maxLength={24} onChange={event => setWireUnit(event.target.value)} /></label>}
        </div>
        {duplicate && <p className="lab-error" role="alert">This instrument test code already has a mapping.</p>}
        <div className="lab-actions">
          <Button variant="secondary" disabled={!allowed || mappings.length >= 100} onClick={add}>Add mapping</Button>
          <Button variant="quiet" onClick={() => { setVersionId(""); setParameterId(""); setWireCode(""); setWireUnit(""); }}>Cancel mapping</Button>
        </div>
      </>}</LoadState>}
      {cmd.message && <p className="lab-error" role="alert">{cmd.message}</p>}
      <div className="lab-actions">
        <Button variant="secondary" onClick={close} disabled={cmd.busy}>Close draft</Button>
        <Button disabled={cmd.busy || pendingMapping || !Number.isInteger(maximum) || maximum < 512 || maximum > 16384 || cmd.message.startsWith("The record changed")}
          onClick={() => void cmd.run(signal => writeLab(path, {
            expected_latest: previous?.number ?? 0, interface: "synthetic_json", message_version: 1,
            max_payload_bytes: maximum, mappings,
          }, signal), saved)}>Save profile draft</Button>
      </div>
    </div>
  </ReviewDialog>;
}
