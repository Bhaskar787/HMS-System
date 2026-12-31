import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { searchPatients, type PatientSearchResult } from "../patients/api";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, PageHeader, LoadingState  } from "../../shared/components/ui";
import {
  collectDonation, completeTransfusion, createBloodRequest, createDonor,
  discardComponent, fetchBbSettings, fetchBloodRequests, fetchComponents,
  fetchDonations, fetchDonors, fetchExpiryAlerts, issueBloodUnit,
  performCrossmatch, recordDonorScreening, recordTti, releaseComponent,
  reportReaction, saveBbSettings, startTransfusion, cancelBloodRequest,
  type BloodBankSettingsRecord, type BloodComponentRecord, type BloodDonationRecord,
  type BloodDonorRecord, type BloodRequestRecord, type ExpiryAlerts,
} from "./api";
import {
  bloodGroupLabel, canCrossmatchUnit, canReleaseUnit, componentTypeLabel,
  expiryAlertCounts, unitStatusTone,
} from "./presentation";

// A crossmatch result has no safe default: the technician must choose each one, for each unit.
const NO_RESULT = { major: "", minor: "" };
// The same holds for donor checks and infection tests: all-negative markers can release a unit for use.
const NO_SCREENING = { haemoglobin_g_dl: "", bp_systolic: "", bp_diastolic: "", weight_kg: "", questionnaire: "", outcome: "", deferred_reason: "" };
const NO_MARKERS = { hiv_status: "", hbv_status: "", hcv_status: "", syphilis_status: "", malaria_status: "" };

type Tab = "requests" | "inventory" | "donors" | "alerts" | "settings";

export default function BloodBankPage() {
  const { user, facility } = useAuth();
  const canWrite = hasPermission(user, "blood_bank.write");
  const canApprove = hasPermission(user, "blood_bank.approve");
  const canRequest = hasPermission(user, "blood_bank.request") || canWrite;
  const canTransfuse = hasPermission(user, "blood_bank.transfuse") || canWrite;
  const canConfig = hasPermission(user, "blood_bank.configure") || canApprove;

  const [tab, setTab] = useState<Tab>("requests");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [donors, setDonors] = useState<BloodDonorRecord[]>([]);
  const [donations, setDonations] = useState<BloodDonationRecord[]>([]);
  const [components, setComponents] = useState<BloodComponentRecord[]>([]);
  const [requests, setRequests] = useState<BloodRequestRecord[]>([]);
  const [alerts, setAlerts] = useState<ExpiryAlerts>({ expired: [], days_7: [], days_14: [], days_30: [] });
  const [settings, setSettings] = useState<BloodBankSettingsRecord>({
    min_haemoglobin_g_dl: null, min_weight_kg: null, min_donation_interval_days: null, crossmatch_validity_hours: null,
  });

  const [patientQuery, setPatientQuery] = useState("");
  const [patientResults, setPatientResults] = useState<PatientSearchResult[]>([]);
  const [reqForm, setReqForm] = useState({
    patient_id: "", component_type: "prbc", units_requested: "1", urgency: "routine",
    patient_abo: "O", patient_rh: "pos", indication: "",
  });
  const [cmForm, setCmForm] = useState({ request_id: "", component_id: "", ...NO_RESULT });
  const [issuedTo, setIssuedTo] = useState("Ward / OT");

  const [donorForm, setDonorForm] = useState({ full_name: "", phone: "", abo_group: "O", rh_factor: "pos", age_years: "28" });
  const [screenForm, setScreenForm] = useState({ donor_id: "", ...NO_SCREENING });
  const [donateForm, setDonateForm] = useState({
    donor_id: "", screening_id: "", volume_ml: "450", component_type: "prbc", comp_volume_ml: "280", expires_at: "",
  });
  const [ttiForm, setTtiForm] = useState({ donation_id: "", ...NO_MARKERS });
  const [reactionForm, setReactionForm] = useState({
    transfusion_id: "", severity: "mild", reaction_type: "", symptoms: "", action_taken: "", stop_transfusion: false,
  });

  const loadAll = useCallback(async () => {
    try {
      const [reqs, comps, exp, cfg] = await Promise.all([
        fetchBloodRequests(), fetchComponents(), fetchExpiryAlerts(), fetchBbSettings(),
      ]);
      setRequests(reqs); setComponents(comps); setAlerts(exp); setSettings(cfg);
      if (canWrite || canApprove || hasPermission(user, "blood_bank.read")) {
        const [dons, cols] = await Promise.all([fetchDonors(), fetchDonations()]);
        setDonors(dons); setDonations(cols);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load blood bank data.");
    } finally {
      setLoading(false);
    }
  }, [canWrite, canApprove, user]);

  useEffect(() => {
    let active = true;
    const loadDonorsAndCols = canWrite || canApprove || hasPermission(user, "blood_bank.read");
    void Promise.all([
      fetchBloodRequests(), fetchComponents(), fetchExpiryAlerts(), fetchBbSettings(),
      loadDonorsAndCols ? fetchDonors() : Promise.resolve([]),
      loadDonorsAndCols ? fetchDonations() : Promise.resolve([]),
    ])
      .then(([reqs, comps, exp, cfg, dons, cols]) => {
        if (!active) return;
        setRequests(reqs); setComponents(comps); setAlerts(exp); setSettings(cfg);
        if (loadDonorsAndCols) { setDonors(dons); setDonations(cols); }
        setError(null);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Could not load blood bank data.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [facility, canWrite, canApprove, user]);

  async function runAction(task: () => Promise<void>, okMsg: string) {
    setError(null); setNotice(null);
    try {
      await task();
      setNotice(okMsg);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Operation failed.");
    }
  }

  const alertSummary = expiryAlertCounts(alerts);

  return (
    <div className="page-stack">
      <PageHeader
        title="Blood bank & transfusion"
        description="Donor screening, TTI quarantine, component inventory, crossmatch reservation, issue billing, and haemovigilance."
      />
      <div className="tabs" role="tablist" aria-label="Blood bank sections">
        {([
          ["requests", "Requests & issue"],
          ["inventory", "Component inventory"],
          ...(canWrite || canApprove ? [["donors", "Donors & TTI"] as const] : []),
          ["alerts", `Expiry alerts (${alertSummary.total})`],
          ...(canConfig ? [["settings", "Settings"] as const] : []),
        ] as const).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key}
            className={`rbac-tab ${tab === key ? "active" : ""}`} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>

      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
      {loading && <Card><LoadingState label="Loading blood bank workspace…" /></Card>}

      {!loading && tab === "requests" && (
        <>
          {canRequest && (
            <Card>
              <h2>Request blood component</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => createBloodRequest({
                  ...reqForm, units_requested: Number(reqForm.units_requested),
                }).then(() => setReqForm((f) => ({ ...f, indication: "" }))), "Blood request created.");
              }}>
                <label>
                  Search patient
                  <div style={{ display: "flex", gap: 8 }}>
                    <input value={patientQuery} onChange={(e) => setPatientQuery(e.target.value)} placeholder="UHID / name" />
                    <Button type="button" variant="secondary" onClick={() => {
                      if (!patientQuery.trim()) return;
                      void searchPatients(patientQuery).then((res) => {
                        setPatientResults(res.results);
                        if (res.results[0]) setReqForm((f) => ({ ...f, patient_id: res.results[0].id }));
                      }).catch((err) => setError(err instanceof Error ? err.message : "Search failed."));
                    }}>Search</Button>
                  </div>
                </label>
                <label>
                  Patient
                  <select required value={reqForm.patient_id} onChange={(e) => setReqForm({ ...reqForm, patient_id: e.target.value })}>
                    <option value="">Select patient</option>
                    {patientResults.map((p) => <option key={p.id} value={p.id}>{p.uhid} · {p.name}</option>)}
                  </select>
                </label>
                <label>
                  Component
                  <select value={reqForm.component_type} onChange={(e) => setReqForm({ ...reqForm, component_type: e.target.value })}>
                    <option value="prbc">PRBC</option>
                    <option value="whole_blood">Whole blood</option>
                    <option value="ffp">FFP</option>
                    <option value="platelets">Platelets</option>
                    <option value="cryo">Cryoprecipitate</option>
                  </select>
                </label>
                <label>Units<input type="number" min="1" required value={reqForm.units_requested} onChange={(e) => setReqForm({ ...reqForm, units_requested: e.target.value })} /></label>
                <label>
                  Patient ABO
                  <select value={reqForm.patient_abo} onChange={(e) => setReqForm({ ...reqForm, patient_abo: e.target.value })}>
                    <option value="O">O</option><option value="A">A</option><option value="B">B</option><option value="AB">AB</option>
                  </select>
                </label>
                <label>
                  Patient Rh
                  <select value={reqForm.patient_rh} onChange={(e) => setReqForm({ ...reqForm, patient_rh: e.target.value })}>
                    <option value="pos">Rh+</option><option value="neg">Rh-</option>
                  </select>
                </label>
                <label>
                  Urgency
                  <select value={reqForm.urgency} onChange={(e) => setReqForm({ ...reqForm, urgency: e.target.value })}>
                    <option value="routine">Routine</option><option value="urgent">Urgent</option><option value="emergency">Emergency</option>
                  </select>
                </label>
                <label>Indication<input value={reqForm.indication} onChange={(e) => setReqForm({ ...reqForm, indication: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Create request</Button></div>
              </form>
            </Card>
          )}

          {canWrite && (
            <Card>
              <h2>Perform crossmatch & reserve unit</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => performCrossmatch(cmForm.request_id, {
                  component_id: cmForm.component_id,
                  major_compatible: cmForm.major === "yes",
                  minor_compatible: cmForm.minor === "yes",
                }).then(() => setCmForm((f) => ({ ...f, component_id: "", ...NO_RESULT }))),
                  cmForm.major === "yes" && cmForm.minor === "yes" ? "Crossmatch recorded as compatible. Unit reserved." : "Crossmatch recorded as incompatible. Unit not reserved.");
              }}>
                <label>
                  Open request
                  <select required value={cmForm.request_id} onChange={(e) => setCmForm({ ...cmForm, request_id: e.target.value, component_id: "", ...NO_RESULT })}>
                    <option value="">Select request</option>
                    {requests.filter((r) => r.status !== "issued" && r.status !== "cancelled").map((r) => (
                      <option key={r.id} value={r.id}>{r.request_number} · {r.patient_uhid} ({componentTypeLabel(r.component_type)}, {bloodGroupLabel(r.patient_abo, r.patient_rh)})</option>
                    ))}
                  </select>
                </label>
                <label>
                  Available TTI-cleared component
                  <select required value={cmForm.component_id} onChange={(e) => setCmForm({ ...cmForm, component_id: e.target.value, ...NO_RESULT })}>
                    <option value="">Select component</option>
                    {components
                      .filter((c) => {
                        const req = requests.find((r) => r.id === cmForm.request_id);
                        return req ? canCrossmatchUnit(c, req) : c.status === "available";
                      })
                      .map((c) => (
                        <option key={c.id} value={c.id}>{c.component_code} · {bloodGroupLabel(c.abo_group, c.rh_factor)} ({c.volume_ml} mL)</option>
                      ))}
                  </select>
                </label>
                <label>
                  Major crossmatch result
                  <select required value={cmForm.major} onChange={(e) => setCmForm({ ...cmForm, major: e.target.value })}>
                    <option value="">Select result</option>
                    <option value="yes">Compatible</option>
                    <option value="no">Incompatible</option>
                  </select>
                </label>
                <label>
                  Minor crossmatch result
                  <select required value={cmForm.minor} onChange={(e) => setCmForm({ ...cmForm, minor: e.target.value })}>
                    <option value="">Select result</option>
                    <option value="yes">Compatible</option>
                    <option value="no">Incompatible</option>
                  </select>
                </label>
                <div className="form-actions"><Button type="submit">Record crossmatch</Button></div>
              </form>
            </Card>
          )}

          <Card>
            <h2>Blood requests, active crossmatches & bedside transfusion</h2>
            <div className="form-grid" style={{ marginBottom: 12 }}>
              <label>Issued to (ward / OT / nurse)<input value={issuedTo} onChange={(e) => setIssuedTo(e.target.value)} /></label>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Request #</th><th>Patient</th><th>Component</th><th>Group</th><th>Issued</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>
                  {requests.length ? requests.map((r) => (
                    <tr key={r.id}>
                      <td><strong>{r.request_number}</strong></td>
                      <td>{r.patient_uhid} · {r.patient_name}</td>
                      <td>{componentTypeLabel(r.component_type)}</td>
                      <td>{bloodGroupLabel(r.patient_abo, r.patient_rh)}</td>
                      <td>{r.units_issued} / {r.units_requested}</td>
                      <td><Badge tone={r.status === "issued" ? "success" : r.status === "cancelled" ? "warning" : "info"}>{r.status.replaceAll("_", " ")}</Badge></td>
                      <td>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                          {canWrite && r.crossmatches.filter((cm) => cm.is_active).map((cm) => (
                            <Button key={cm.id} type="button" variant="secondary" onClick={() => void runAction(() => issueBloodUnit(r.id, { crossmatch_id: cm.id, issued_to: issuedTo }).then(() => undefined), `Issued ${cm.component_code}.`)}>
                              Issue {cm.component_code}
                            </Button>
                          ))}
                          {canRequest && (r.status === "pending" || r.status === "crossmatched" || r.status === "partially_issued") && (
                            <Button type="button" variant="danger" onClick={() => void runAction(() => cancelBloodRequest(r.id, "Cancelled from blood bank desk").then(() => undefined), `Cancelled ${r.request_number}.`)}>
                              Cancel
                            </Button>
                          )}
                          {canTransfuse && r.issues.map((iss) => !iss.transfusion ? (
                            <Button key={iss.id} type="button" variant="secondary" onClick={() => void runAction(() => startTransfusion(iss.id, { pre_vitals: {} }).then(() => undefined), `Started transfusion for ${iss.component_code}.`)}>
                              Start transfusion
                            </Button>
                          ) : iss.transfusion.status === "in_progress" ? (
                            <Button key={iss.id} type="button" onClick={() => void runAction(() => completeTransfusion(iss.transfusion!.id, {}).then(() => undefined), "Transfusion completed.")}>
                              Complete transfusion
                            </Button>
                          ) : null)}
                        </div>
                      </td>
                    </tr>
                  )) : <tr><td colSpan={7} className="empty">No blood requests yet.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>

          {canTransfuse && (
            <Card>
              <h2>Report transfusion reaction (haemovigilance)</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => reportReaction(reactionForm.transfusion_id, {
                  severity: reactionForm.severity,
                  reaction_type: reactionForm.reaction_type,
                  symptoms: reactionForm.symptoms,
                  action_taken: reactionForm.action_taken,
                  stop_transfusion: reactionForm.stop_transfusion,
                }).then(() => setReactionForm({ transfusion_id: "", severity: "mild", reaction_type: "", symptoms: "", action_taken: "", stop_transfusion: false })), "Transfusion reaction recorded.");
              }}>
                <label>
                  Transfusion
                  <select required value={reactionForm.transfusion_id} onChange={(e) => setReactionForm({ ...reactionForm, transfusion_id: e.target.value })}>
                    <option value="">Select transfusion</option>
                    {requests.flatMap((r) => r.issues).filter((i) => i.transfusion).map((i) => (
                      <option key={i.transfusion!.id} value={i.transfusion!.id}>{i.issue_number} · {i.component_code} ({i.transfusion!.status})</option>
                    ))}
                  </select>
                </label>
                <label>
                  Severity
                  <select value={reactionForm.severity} onChange={(e) => setReactionForm({ ...reactionForm, severity: e.target.value })}>
                    <option value="mild">Mild</option><option value="moderate">Moderate</option><option value="severe">Severe</option><option value="life_threatening">Life-threatening</option>
                  </select>
                </label>
                <label>Reaction type<input required value={reactionForm.reaction_type} onChange={(e) => setReactionForm({ ...reactionForm, reaction_type: e.target.value })} /></label>
                <label>Symptoms<input required value={reactionForm.symptoms} onChange={(e) => setReactionForm({ ...reactionForm, symptoms: e.target.value })} /></label>
                <label>Action taken<input required value={reactionForm.action_taken} onChange={(e) => setReactionForm({ ...reactionForm, action_taken: e.target.value })} /></label>
                <label className="check-option"><input type="checkbox" checked={reactionForm.stop_transfusion} onChange={(e) => setReactionForm({ ...reactionForm, stop_transfusion: e.target.checked })} />Stop transfusion immediately</label>
                <div className="form-actions"><Button type="submit" variant="danger">Log reaction</Button></div>
              </form>
            </Card>
          )}
        </>
      )}

      {!loading && tab === "inventory" && (
        <Card>
          <h2>Component inventory</h2>
          <div className="table-wrap">
            <table className="data-table">
              <thead><tr><th>Code</th><th>Type</th><th>Group</th><th>Volume</th><th>TTI</th><th>Expires</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {components.length ? components.map((c) => (
                  <tr key={c.id}>
                    <td><strong>{c.component_code}</strong></td>
                    <td>{componentTypeLabel(c.component_type)}</td>
                    <td>{bloodGroupLabel(c.abo_group, c.rh_factor)}</td>
                    <td>{c.volume_ml} mL</td>
                    <td><Badge tone={c.tti_status === "cleared" ? "success" : "warning"}>{c.tti_status}</Badge></td>
                    <td>{c.expires_at.slice(0, 10)}</td>
                    <td><Badge tone={unitStatusTone(c.status)}>{c.status}</Badge></td>
                    <td>
                      <div style={{ display: "flex", gap: 6 }}>
                        {canApprove && canReleaseUnit(c) && (
                          <Button type="button" variant="secondary" onClick={() => void runAction(() => releaseComponent(c.id).then(() => undefined), `Released ${c.component_code} to available.`)}>Release</Button>
                        )}
                        {(canWrite || canApprove) && c.status !== "transfused" && c.status !== "discarded" && (
                          <Button type="button" variant="danger" onClick={() => void runAction(() => discardComponent(c.id, "Expired / damaged / reactive").then(() => undefined), `Discarded ${c.component_code}.`)}>Discard</Button>
                        )}
                      </div>
                    </td>
                  </tr>
                )) : <tr><td colSpan={8} className="empty">No blood components in inventory.</td></tr>}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {!loading && tab === "donors" && (
        <div className="page-stack">
          {canWrite && (
            <>
              <Card>
                <h2>Register donor</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => createDonor({
                    ...donorForm, age_years: donorForm.age_years ? Number(donorForm.age_years) : null,
                  }).then(() => setDonorForm({ full_name: "", phone: "", abo_group: "O", rh_factor: "pos", age_years: "28" })), "Donor registered.");
                }}>
                  <label>Full name<input required value={donorForm.full_name} onChange={(e) => setDonorForm({ ...donorForm, full_name: e.target.value })} /></label>
                  <label>Phone<input required value={donorForm.phone} onChange={(e) => setDonorForm({ ...donorForm, phone: e.target.value })} /></label>
                  <label>ABO<select value={donorForm.abo_group} onChange={(e) => setDonorForm({ ...donorForm, abo_group: e.target.value })}><option value="O">O</option><option value="A">A</option><option value="B">B</option><option value="AB">AB</option></select></label>
                  <label>Rh<select value={donorForm.rh_factor} onChange={(e) => setDonorForm({ ...donorForm, rh_factor: e.target.value })}><option value="pos">Rh+</option><option value="neg">Rh-</option></select></label>
                  <label>Age<input type="number" min="18" max="70" value={donorForm.age_years} onChange={(e) => setDonorForm({ ...donorForm, age_years: e.target.value })} /></label>
                  <div className="form-actions"><Button type="submit">Register donor</Button></div>
                </form>
              </Card>
              <Card>
                <h2>Record donor screening (append-only)</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => recordDonorScreening(screenForm.donor_id, {
                    haemoglobin_g_dl: screenForm.haemoglobin_g_dl,
                    bp_systolic: Number(screenForm.bp_systolic),
                    bp_diastolic: Number(screenForm.bp_diastolic),
                    weight_kg: screenForm.weight_kg,
                    questionnaire_passed: screenForm.questionnaire === "yes",
                    passed: screenForm.outcome === "yes",
                    deferred_reason: screenForm.outcome === "no" ? screenForm.deferred_reason : "",
                  }).then(() => setScreenForm({ donor_id: "", ...NO_SCREENING })), "Donor screening recorded.");
                }}>
                  <label>Donor<select required value={screenForm.donor_id} onChange={(e) => setScreenForm({ donor_id: e.target.value, ...NO_SCREENING })}><option value="">Select donor</option>{donors.map((d) => <option key={d.id} value={d.id}>{d.donor_code} · {d.full_name} ({d.deferral_status})</option>)}</select></label>
                  <label>Haemoglobin (g/dL)<input required value={screenForm.haemoglobin_g_dl} onChange={(e) => setScreenForm({ ...screenForm, haemoglobin_g_dl: e.target.value })} /></label>
                  <label>BP systolic<input type="number" required value={screenForm.bp_systolic} onChange={(e) => setScreenForm({ ...screenForm, bp_systolic: e.target.value })} /></label>
                  <label>BP diastolic<input type="number" required value={screenForm.bp_diastolic} onChange={(e) => setScreenForm({ ...screenForm, bp_diastolic: e.target.value })} /></label>
                  <label>Weight (kg)<input required value={screenForm.weight_kg} onChange={(e) => setScreenForm({ ...screenForm, weight_kg: e.target.value })} /></label>
                  <label>Health questionnaire<select required value={screenForm.questionnaire} onChange={(e) => setScreenForm({ ...screenForm, questionnaire: e.target.value })}><option value="">Select result</option><option value="yes">Passed</option><option value="no">Failed</option></select></label>
                  <label>Overall screening result<select required value={screenForm.outcome} onChange={(e) => setScreenForm({ ...screenForm, outcome: e.target.value })}><option value="">Select result</option><option value="yes">Passed</option><option value="no">Failed</option></select></label>
                  {screenForm.outcome === "no" && <label>Deferral reason<input required value={screenForm.deferred_reason} onChange={(e) => setScreenForm({ ...screenForm, deferred_reason: e.target.value })} /></label>}
                  <div className="form-actions"><Button type="submit">Save screening</Button></div>
                </form>
              </Card>
              <Card>
                <h2>Collect blood unit & separate component</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  const donor = donors.find((d) => d.id === donateForm.donor_id);
                  const screeningId = donateForm.screening_id || donor?.latest_screening?.id || "";
                  void runAction(() => collectDonation({
                    donor_id: donateForm.donor_id,
                    screening_id: screeningId,
                    volume_ml: Number(donateForm.volume_ml),
                    components: [{
                      component_type: donateForm.component_type,
                      volume_ml: Number(donateForm.comp_volume_ml),
                      expires_at: new Date(donateForm.expires_at).toISOString(),
                    }],
                  }).then(() => undefined), "Blood donation collected (quarantined pending TTI).");
                }}>
                  <label>Eligible donor<select required value={donateForm.donor_id} onChange={(e) => setDonateForm({ ...donateForm, donor_id: e.target.value })}><option value="">Select donor</option>{donors.filter((d) => d.latest_screening?.passed).map((d) => <option key={d.id} value={d.id}>{d.donor_code} · {d.full_name}</option>)}</select></label>
                  <label>Bag volume (mL)<input type="number" required value={donateForm.volume_ml} onChange={(e) => setDonateForm({ ...donateForm, volume_ml: e.target.value })} /></label>
                  <label>Component<select value={donateForm.component_type} onChange={(e) => setDonateForm({ ...donateForm, component_type: e.target.value })}><option value="prbc">PRBC</option><option value="whole_blood">Whole blood</option><option value="ffp">FFP</option><option value="platelets">Platelets</option></select></label>
                  <label>Component volume (mL)<input type="number" required value={donateForm.comp_volume_ml} onChange={(e) => setDonateForm({ ...donateForm, comp_volume_ml: e.target.value })} /></label>
                  <label>Component expiry<input type="date" required value={donateForm.expires_at} onChange={(e) => setDonateForm({ ...donateForm, expires_at: e.target.value })} /></label>
                  <div className="form-actions"><Button type="submit">Collect donation</Button></div>
                </form>
              </Card>
              <Card>
                <h2>TTI screening (HIV / HBV / HCV / Syphilis / Malaria)</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => recordTti(ttiForm.donation_id, {
                    hiv_status: ttiForm.hiv_status, hbv_status: ttiForm.hbv_status, hcv_status: ttiForm.hcv_status,
                    syphilis_status: ttiForm.syphilis_status, malaria_status: ttiForm.malaria_status,
                  }).then(() => setTtiForm({ donation_id: "", ...NO_MARKERS })), "TTI screening recorded.");
                }}>
                  <label>Donation unit<select required value={ttiForm.donation_id} onChange={(e) => setTtiForm({ donation_id: e.target.value, ...NO_MARKERS })}><option value="">Select unit</option>{donations.map((d) => <option key={d.id} value={d.id}>{d.unit_number} · {d.donor_name} ({d.tti_status})</option>)}</select></label>
                  {(["hiv_status", "hbv_status", "hcv_status", "syphilis_status", "malaria_status"] as const).map((field) => (
                    <label key={field}>
                      {field.replace("_status", "").toUpperCase()}
                      <select required value={ttiForm[field]} onChange={(e) => setTtiForm({ ...ttiForm, [field]: e.target.value })}>
                        <option value="">Select result</option>
                        <option value="negative">Negative</option>
                        <option value="reactive">Reactive (Quarantine)</option>
                        <option value="pending">Pending</option>
                      </select>
                    </label>
                  ))}
                  <div className="form-actions"><Button type="submit">Submit TTI result</Button></div>
                </form>
              </Card>
            </>
          )}
        </div>
      )}

      {!loading && tab === "alerts" && (
        <div className="portal-form-grid">
          {([
            ["Expired", alerts.expired],
            ["Expiring ≤ 7 days", alerts.days_7],
            ["Expiring 8–14 days", alerts.days_14],
            ["Expiring 15–30 days", alerts.days_30],
          ] as const).map(([label, items]) => (
            <Card key={label}>
              <h2>{label} ({items.length})</h2>
              {items.length ? (
                <ul className="perms">
                  {items.map((u) => <li key={u.id}><strong>{u.component_code}</strong> · {componentTypeLabel(u.component_type)} ({bloodGroupLabel(u.abo_group, u.rh_factor)}) — {u.expires_at.slice(0, 10)} [{u.status}]</li>)}
                </ul>
              ) : <p className="hint">None.</p>}
            </Card>
          ))}
        </div>
      )}

      {!loading && tab === "settings" && canConfig && (
        <Card>
          <h2>Facility blood bank configuration</h2>
          <form className="form-grid" onSubmit={(e: FormEvent) => {
            e.preventDefault();
            void runAction(() => saveBbSettings(settings).then(() => undefined), "Blood bank settings saved.");
          }}>
            <label>Min haemoglobin (g/dL)<input value={settings.min_haemoglobin_g_dl ?? ""} onChange={(e) => setSettings({ ...settings, min_haemoglobin_g_dl: e.target.value || null })} /></label>
            <label>Min donor weight (kg)<input value={settings.min_weight_kg ?? ""} onChange={(e) => setSettings({ ...settings, min_weight_kg: e.target.value || null })} /></label>
            <label>Min donation interval (days)<input type="number" value={settings.min_donation_interval_days ?? ""} onChange={(e) => setSettings({ ...settings, min_donation_interval_days: e.target.value ? Number(e.target.value) : null })} /></label>
            <label>Crossmatch validity (hours)<input type="number" value={settings.crossmatch_validity_hours ?? ""} onChange={(e) => setSettings({ ...settings, crossmatch_validity_hours: e.target.value ? Number(e.target.value) : null })} /></label>
            <div className="form-actions"><Button type="submit">Save settings</Button></div>
          </form>
        </Card>
      )}
    </div>
  );
}
