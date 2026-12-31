import { useCallback, useEffect, useState, type FormEvent } from "react";
import { hasPermission } from "../auth/access";
import { useAuth } from "../auth/AuthProvider";
import { rupees } from "../billing/presentation";
import { searchPatients, type PatientSearchResult } from "../patients/api";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, DataTable, EmptyState, LoadingState, PageHeader, SelectInput, TextInput } from "../../shared/components/ui";
import {
  addClaimDocument, adjudicateClaim, appealClaim, createClaim, createScheme, decidePreAuth,
  enrollPolicy, fetchAgeing, fetchClaims, fetchEligibleInvoices, fetchPayerOptions, fetchPolicies,
  fetchPreAuths, fetchRemittances, fetchSchemes, recordRemittance, requestPreAuth, runEligibilityCheck,
  submitClaim, type ClaimsPayerOption, type EligibleInvoice, type InsuranceClaim, type InsuranceScheme,
  type PatientPolicy, type PayerAgeing, type PreAuthorisation, type RemittanceAdvice,
} from "./api";
import { claimStatusTone, missingRequiredDocs } from "./presentation";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import "../billing/billing.css";

type Tab = "claims" | "policies" | "preauths" | "remittances" | "schemes";

export default function ClaimsPage() {
  const { user, facility } = useAuth();
  const canWrite = hasPermission(user, "claims.write");
  const canConfigure = hasPermission(user, "claims.configure") || hasPermission(user, "claims.approve");

  const [tab, setTab] = useState<Tab>("claims");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [payers, setPayers] = useState<ClaimsPayerOption[]>([]);
  const [schemes, setSchemes] = useState<InsuranceScheme[]>([]);
  const [policies, setPolicies] = useState<PatientPolicy[]>([]);
  const [preauths, setPreauths] = useState<PreAuthorisation[]>([]);
  const [invoices, setInvoices] = useState<EligibleInvoice[]>([]);
  const [claims, setClaims] = useState<InsuranceClaim[]>([]);
  const [remittances, setRemittances] = useState<RemittanceAdvice[]>([]);
  const [ageing, setAgeing] = useState<PayerAgeing | null>(null);

  const [patientQuery, setPatientQuery] = useState("");
  const [patientMatches, setPatientMatches] = useState<PatientSearchResult[]>([]);

  const [schemeForm, setSchemeForm] = useState({
    payer_id: "", code: "", name: "", scheme_type: "hib", annual_cap: "", copay_percent: "0",
    waiting_period_days: "0", requires_preauth: false, required_documents: "claim_form",
  });
  const [policyForm, setPolicyForm] = useState({
    patient_id: "", scheme_id: "", policy_number: "", member_id: "", valid_from: "", valid_to: "", annual_limit_override: "",
  });
  const [paForm, setPaForm] = useState({
    patient_id: "", policy_id: "", requested_amount: "", diagnosis_summary: "", procedure_summary: "", justification: "",
  });
  const [claimForm, setClaimForm] = useState({ policy_id: "", invoice_id: "", pre_authorisation_id: "" });
  const [docForm, setDocForm] = useState<Record<string, { document_type: string; title: string; reference: string }>>({});
  const [adjForm, setAdjForm] = useState<Record<string, { decision: string; approved_amount: string; payer_reference: string; note: string }>>({});
  const [remitForm, setRemitForm] = useState({
    payer_id: "", reference_number: "", received_date: new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kathmandu" }),
    claim_id: "", settled_amount: "", disallowed_amount: "0", tds_withheld: "0",
  });

  const applyLoaded = useCallback(([p, s, pol, pa, inv, clm, rem, age]: [
    ClaimsPayerOption[], InsuranceScheme[], PatientPolicy[], PreAuthorisation[],
    EligibleInvoice[], InsuranceClaim[], RemittanceAdvice[], PayerAgeing,
  ]) => {
    setError(null);
    setPayers(p);
    setSchemes(s);
    setPolicies(pol);
    setPreauths(pa);
    setInvoices(inv);
    setClaims(clm);
    setRemittances(rem);
    setAgeing(age);
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      applyLoaded(await Promise.all([
        fetchPayerOptions(), fetchSchemes(), fetchPolicies(), fetchPreAuths(),
        fetchEligibleInvoices(), fetchClaims(), fetchRemittances(), fetchAgeing(),
      ]));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load claims data.");
    } finally {
      setLoading(false);
    }
  }, [applyLoaded]);

  useEffect(() => {
    let active = true;
    void Promise.all([
      fetchPayerOptions(), fetchSchemes(), fetchPolicies(), fetchPreAuths(),
      fetchEligibleInvoices(), fetchClaims(), fetchRemittances(), fetchAgeing(),
    ])
      .then((res) => { if (active) applyLoaded(res); })
      .catch((err) => { if (active) setError(err instanceof Error ? err.message : "Could not load claims data."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [applyLoaded, facility]);

  async function runAction(fn: () => Promise<void>, ok: string) {
    setError(null);
    setNotice(null);
    try {
      await fn();
      setNotice(ok);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
    }
  }

  async function findPatients() {
    if (!patientQuery.trim()) return;
    try {
      const res = await searchPatients(patientQuery.trim());
      setPatientMatches(res.results);
    } catch {
      setPatientMatches([]);
    }
  }

  function handleCreateScheme(e: FormEvent) {
    e.preventDefault();
    void runAction(async () => {
      await createScheme({
        payer_id: schemeForm.payer_id,
        code: schemeForm.code,
        name: schemeForm.name,
        scheme_type: schemeForm.scheme_type,
        annual_cap: schemeForm.annual_cap ? schemeForm.annual_cap : null,
        copay_percent: schemeForm.copay_percent || "0",
        waiting_period_days: Number(schemeForm.waiting_period_days || 0),
        requires_preauth: schemeForm.requires_preauth,
        required_documents: schemeForm.required_documents.split(",").map((x) => x.trim()).filter(Boolean),
      });
      setSchemeForm((prev) => ({ ...prev, code: "", name: "" }));
    }, "Insurance scheme saved.");
  }

  function handleEnrollPolicy(e: FormEvent) {
    e.preventDefault();
    void runAction(async () => {
      await enrollPolicy({
        ...policyForm,
        annual_limit_override: policyForm.annual_limit_override ? policyForm.annual_limit_override : null,
      });
      setPolicyForm((prev) => ({ ...prev, policy_number: "", member_id: "" }));
    }, "Patient policy enrolled.");
  }

  function handleRequestPreAuth(e: FormEvent) {
    e.preventDefault();
    void runAction(async () => {
      await requestPreAuth(paForm);
      setPaForm((prev) => ({ ...prev, requested_amount: "", diagnosis_summary: "", procedure_summary: "", justification: "" }));
    }, "Pre-authorisation request submitted.");
  }

  function handleCreateClaim(e: FormEvent) {
    e.preventDefault();
    const policy = policies.find((p) => p.id === claimForm.policy_id);
    if (!policy) {
      setError("Select a patient policy.");
      return;
    }
    void runAction(async () => {
      await createClaim({
        patient_id: policy.patient_id,
        policy_id: policy.id,
        invoice_ids: [claimForm.invoice_id],
        pre_authorisation_id: claimForm.pre_authorisation_id || null,
      });
      setClaimForm({ policy_id: "", invoice_id: "", pre_authorisation_id: "" });
    }, "Claim draft built.");
  }

  function handleRecordRemittance(e: FormEvent) {
    e.preventDefault();
    const clm = claims.find((c) => c.id === remitForm.claim_id);
    if (!clm) {
      setError("Select a claim.");
      return;
    }
    void runAction(async () => {
      await recordRemittance({
        payer_id: remitForm.payer_id || clm.payer_id,
        reference_number: remitForm.reference_number,
        received_date: remitForm.received_date,
        allocations: [{
          claim_id: clm.id,
          invoice_id: clm.lines[0]?.invoice_id ?? null,
          settled_amount: remitForm.settled_amount,
          disallowed_amount: remitForm.disallowed_amount || "0",
          tds_withheld: remitForm.tds_withheld || "0",
        }],
      });
      setRemitForm((prev) => ({ ...prev, reference_number: "", settled_amount: "" }));
    }, "Remittance advice recorded.");
  }

  const selectedClaimPolicy = policies.find((p) => p.id === claimForm.policy_id);
  const matchingInvoices = selectedClaimPolicy ? invoices.filter((i) => i.patient_id === selectedClaimPolicy.patient_id) : invoices;
  const matchingPreAuths = selectedClaimPolicy ? preauths.filter((pa) => pa.policy_id === selectedClaimPolicy.id && pa.status === "approved") : [];

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="REVENUE & INSURANCE"
        title="Insurance claims (HIB · SSF · Corporate)"
        description="Facility-configured schemes, policy enrollment, eligibility checks, pre-authorisations, claim packs, remittances and payer ageing."
      />

      <div className="tabs er-tabs" role="tablist" aria-label="Claims sections">
        {([
          ["claims", "Claims & builder"],
          ["policies", "Policies & eligibility"],
          ["preauths", "Pre-authorisations"],
          ["remittances", "Remittances & ageing"],
          ["schemes", "Schemes & contracts"],
        ] as [Tab, string][]).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>

      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
      {loading && <Card><LoadingState label="Loading claims workspace…" /></Card>}

      {!loading && tab === "claims" && (
        <div className="page-stack">
          {canWrite && (
            <Card>
              <h2>Build claim pack from finalised invoice</h2>
              <form className="bill-form" onSubmit={handleCreateClaim}>
                <label>
                  Patient policy
                  <SelectInput required value={claimForm.policy_id} onChange={(e) => setClaimForm({ ...claimForm, policy_id: e.target.value, invoice_id: "" })}>
                    <option value="">Select policy…</option>
                    {policies.filter((p) => p.is_active).map((p) => (
                      <option key={p.id} value={p.id}>{p.patient_name} ({p.patient_uhid}) — {p.scheme_name} [{p.policy_number}]</option>
                    ))}
                  </SelectInput>
                </label>
                <label>
                  Finalised invoice
                  <SelectInput required value={claimForm.invoice_id} onChange={(e) => setClaimForm({ ...claimForm, invoice_id: e.target.value })}>
                    <option value="">Select invoice…</option>
                    {matchingInvoices.map((inv) => (
                      <option key={inv.id} value={inv.id}>{inv.number} — {inv.patient_name} ({rupees(inv.total)})</option>
                    ))}
                  </SelectInput>
                </label>
                <label>
                  Approved pre-authorisation (optional)
                  <SelectInput value={claimForm.pre_authorisation_id} onChange={(e) => setClaimForm({ ...claimForm, pre_authorisation_id: e.target.value })}>
                    <option value="">None</option>
                    {matchingPreAuths.map((pa) => (
                      <option key={pa.id} value={pa.id}>{pa.number} ({rupees(pa.approved_amount ?? pa.requested_amount)})</option>
                    ))}
                  </SelectInput>
                </label>
                <Button type="submit">Build draft claim</Button>
              </form>
            </Card>
          )}

          <Card>
            <h2>Insurance claims</h2>
            {claims.length ? (
              <div className="page-stack">
                {claims.map((c) => {
                  const missingDocs = missingRequiredDocs(c.required_documents, c.documents.map((d) => d.document_type));
                  const docDraft = docForm[c.id] ?? { document_type: missingDocs[0] ?? "claim_form", title: "", reference: "" };
                  const adjDraft = adjForm[c.id] ?? { decision: "approved", approved_amount: c.claimed_amount, payer_reference: "", note: "" };
                  return (
                    <div key={c.id} className="bill-panel page-stack">
                      <div className="page-heading">
                        <div>
                          <h3>{c.number || "Draft claim"} — {c.patient_name} ({c.patient_uhid})</h3>
                          <p>{c.scheme_name} · {c.payer_name} · Policy {c.policy_number}</p>
                        </div>
                        <Badge tone={claimStatusTone(c.status)}>{c.status.replaceAll("_", " ")}</Badge>
                      </div>
                      <dl className="er-facts bill-figures">
                        <div><dt>Gross</dt><dd>{rupees(c.gross_amount)}</dd></div>
                        <div><dt>Co-pay</dt><dd>{rupees(c.copay_amount)}</dd></div>
                        <div><dt>Claimed</dt><dd>{rupees(c.claimed_amount)}</dd></div>
                        <div><dt>Approved</dt><dd>{rupees(c.approved_amount)}</dd></div>
                        <div><dt>Disallowed</dt><dd>{rupees(c.disallowed_amount)}</dd></div>
                        <div><dt>Remitted</dt><dd>{rupees(c.remitted_amount)}</dd></div>
                      </dl>
                      {missingDocs.length > 0 && (
                        <p className="hint">Required documents still missing before submit: {missingDocs.join(", ")}</p>
                      )}
                      {canWrite && (c.status === "draft" || c.status === "appealed") && (
                        <div className="bill-form">
                          <label>Document type<TextInput value={docDraft.document_type} onChange={(e) => setDocForm({ ...docForm, [c.id]: { ...docDraft, document_type: e.target.value } })} /></label>
                          <label>Title<TextInput value={docDraft.title} onChange={(e) => setDocForm({ ...docForm, [c.id]: { ...docDraft, title: e.target.value } })} /></label>
                          <label>Reference<TextInput value={docDraft.reference} onChange={(e) => setDocForm({ ...docForm, [c.id]: { ...docDraft, reference: e.target.value } })} /></label>
                          <Button type="button" variant="secondary" onClick={() => void runAction(() => addClaimDocument(c.id, docDraft).then(() => undefined), "Document attached.")}>Attach doc</Button>
                          <Button type="button" onClick={() => void runAction(() => submitClaim(c.id).then(() => undefined), "Claim submitted to payer.")}>Submit claim</Button>
                        </div>
                      )}
                      {canWrite && c.status === "submitted" && (
                        <div className="bill-form">
                          <label>
                            Adjudication
                            <SelectInput value={adjDraft.decision} onChange={(e) => setAdjForm({ ...adjForm, [c.id]: { ...adjDraft, decision: e.target.value } })}>
                              <option value="approved">Approved</option>
                              <option value="partially_approved">Partially approved</option>
                              <option value="rejected">Rejected</option>
                            </SelectInput>
                          </label>
                          <label>Approved amount<TextInput value={adjDraft.approved_amount} onChange={(e) => setAdjForm({ ...adjForm, [c.id]: { ...adjDraft, approved_amount: e.target.value } })} /></label>
                          <label>Payer ref<TextInput value={adjDraft.payer_reference} onChange={(e) => setAdjForm({ ...adjForm, [c.id]: { ...adjDraft, payer_reference: e.target.value } })} /></label>
                          <label>Note / disallowance reason<TextInput value={adjDraft.note} onChange={(e) => setAdjForm({ ...adjForm, [c.id]: { ...adjDraft, note: e.target.value } })} /></label>
                          <Button type="button" onClick={() => void runAction(() => adjudicateClaim(c.id, adjDraft).then(() => undefined), "Adjudication recorded.")}>Record adjudication</Button>
                        </div>
                      )}
                      {canWrite && (c.status === "rejected" || c.status === "partially_approved") && (
                        <div className="page-actions">
                          <Button type="button" variant="secondary" onClick={() => void runAction(() => appealClaim(c.id, "Appealing payer decision with supporting records.").then(() => undefined), "Claim appealed.")}>Appeal / resubmit</Button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ) : <EmptyState title="No claims yet" description="Build a claim pack from a finalised patient invoice." />}
          </Card>
        </div>
      )}

      {!loading && tab === "policies" && (
        <div className="page-stack">
          {canWrite && (
            <Card>
              <h2>Enroll patient insurance policy</h2>
              <div className="bill-form">
                <label>
                  Search patient (UHID / name)
                  <TextInput value={patientQuery} onChange={(e) => setPatientQuery(e.target.value)} placeholder="Type name or UHID" />
                </label>
                <Button type="button" variant="secondary" onClick={() => void findPatients()}>Find patient</Button>
              </div>
              <form className="bill-form" onSubmit={handleEnrollPolicy}>
                <label>
                  Patient
                  <SelectInput required value={policyForm.patient_id} onChange={(e) => setPolicyForm({ ...policyForm, patient_id: e.target.value })}>
                    <option value="">Select patient…</option>
                    {patientMatches.map((p) => (
                      <option key={p.id} value={p.id}>{p.name} ({p.uhid})</option>
                    ))}
                  </SelectInput>
                </label>
                <label>
                  Scheme
                  <SelectInput required value={policyForm.scheme_id} onChange={(e) => setPolicyForm({ ...policyForm, scheme_id: e.target.value })}>
                    <option value="">Select scheme…</option>
                    {schemes.filter((s) => s.is_active).map((s) => (
                      <option key={s.id} value={s.id}>{s.name} ({s.payer_name})</option>
                    ))}
                  </SelectInput>
                </label>
                <label>Policy #<TextInput required value={policyForm.policy_number} onChange={(e) => setPolicyForm({ ...policyForm, policy_number: e.target.value })} /></label>
                <label>Member ID<TextInput required value={policyForm.member_id} onChange={(e) => setPolicyForm({ ...policyForm, member_id: e.target.value })} /></label>
                <label>Valid from<TextInput type="date" required value={policyForm.valid_from} onChange={(e) => setPolicyForm({ ...policyForm, valid_from: e.target.value })} /></label>
                <label>Valid to<TextInput type="date" required value={policyForm.valid_to} onChange={(e) => setPolicyForm({ ...policyForm, valid_to: e.target.value })} /></label>
                <label>Annual limit override<TextInput value={policyForm.annual_limit_override} onChange={(e) => setPolicyForm({ ...policyForm, annual_limit_override: e.target.value })} placeholder="Optional" /></label>
                <Button type="submit">Enroll policy</Button>
              </form>
            </Card>
          )}
          <Card>
            <h3>Enrolled policies & cap tracking</h3>
            {policies.length ? (
              <DataTable>
                <thead><tr><th>Patient</th><th>Scheme</th><th>Policy / Member</th><th>Validity</th><th>Remaining cap</th><th>Eligibility</th><th>Actions</th></tr></thead>
                <tbody>
                  {policies.map((p) => (
                    <tr key={p.id}>
                      <td><strong>{p.patient_name}</strong><br /><small>{p.patient_uhid}</small></td>
                      <td>{p.scheme_name}<br /><small>{p.payer_name}</small></td>
                      <td>{p.policy_number}<br /><small>ID: {p.member_id}</small></td>
                      <td>{p.valid_from} → {p.valid_to}</td>
                      <td>{p.cap_summary.remaining_cap !== null ? rupees(p.cap_summary.remaining_cap) : "Unlimited"}</td>
                      <td>{p.latest_eligibility ? <Badge tone={p.latest_eligibility.status === "eligible" ? "success" : "warning"}>{p.latest_eligibility.status}</Badge> : "Not checked"}</td>
                      <td>
                        {canWrite && (
                          <Button type="button" variant="secondary" onClick={() => void runAction(() => runEligibilityCheck(p.id, { source: "simulated_check" }).then(() => undefined), "Eligibility check logged.")}>
                            Run check
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No policies enrolled" description="Enroll a patient policy to check eligibility and submit claims." />}
          </Card>
        </div>
      )}

      {!loading && tab === "preauths" && (
        <div className="page-stack">
          {canWrite && (
            <Card>
              <h2>Request pre-authorisation</h2>
              <form className="bill-form" onSubmit={handleRequestPreAuth}>
                <label>
                  Policy
                  <SelectInput required value={paForm.policy_id} onChange={(e) => {
                    const pol = policies.find((p) => p.id === e.target.value);
                    setPaForm({ ...paForm, policy_id: e.target.value, patient_id: pol?.patient_id ?? "" });
                  }}>
                    <option value="">Select policy…</option>
                    {policies.filter((p) => p.is_active).map((p) => (
                      <option key={p.id} value={p.id}>{p.patient_name} — {p.policy_number}</option>
                    ))}
                  </SelectInput>
                </label>
                <label>Requested amount<TextInput required value={paForm.requested_amount} onChange={(e) => setPaForm({ ...paForm, requested_amount: e.target.value })} /></label>
                <label>Diagnosis summary<TextInput required value={paForm.diagnosis_summary} onChange={(e) => setPaForm({ ...paForm, diagnosis_summary: e.target.value })} /></label>
                <label>Procedure summary<TextInput value={paForm.procedure_summary} onChange={(e) => setPaForm({ ...paForm, procedure_summary: e.target.value })} /></label>
                <label>Clinical justification<TextInput required value={paForm.justification} onChange={(e) => setPaForm({ ...paForm, justification: e.target.value })} /></label>
                <Button type="submit">Request pre-auth</Button>
              </form>
            </Card>
          )}
          <Card>
            <h3>Pre-authorisation requests</h3>
            {preauths.length ? (
              <DataTable>
                <thead><tr><th>Number</th><th>Patient</th><th>Policy</th><th className="bill-num">Requested</th><th className="bill-num">Approved</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {preauths.map((pa) => (
                    <tr key={pa.id}>
                      <td><strong>{pa.number}</strong><br /><small>{pa.diagnosis_summary}</small></td>
                      <td>{pa.patient_name} ({pa.patient_uhid})</td>
                      <td>{pa.policy_number}</td>
                      <td className="bill-num">{rupees(pa.requested_amount)}</td>
                      <td className="bill-num">{pa.approved_amount ? rupees(pa.approved_amount) : "—"}</td>
                      <td><Badge tone={pa.status === "approved" ? "success" : pa.status === "rejected" ? "warning" : "info"}>{pa.status}</Badge></td>
                      <td>
                        {canWrite && pa.status === "requested" && (
                          <div className="page-actions">
                            <Button type="button" variant="secondary" onClick={() => void runAction(() => decidePreAuth(pa.id, { decision: "approved", approved_amount: pa.requested_amount, reference_number: `PA-${pa.number}` }).then(() => undefined), "Pre-authorisation approved.")}>Approve</Button>
                            <Button type="button" variant="danger" onClick={() => void runAction(() => decidePreAuth(pa.id, { decision: "rejected", decision_note: "Declined by payer" }).then(() => undefined), "Pre-authorisation rejected.")}>Reject</Button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No pre-authorisations" description="Pre-authorisation requests will appear here." />}
          </Card>
        </div>
      )}

      {!loading && tab === "remittances" && (
        <div className="page-stack">
          {canWrite && (
            <Card>
              <h2>Record payer remittance advice</h2>
              <form className="bill-form" onSubmit={handleRecordRemittance}>
                <label>
                  Approved claim
                  <SelectInput required value={remitForm.claim_id} onChange={(e) => {
                    const clm = claims.find((c) => c.id === e.target.value);
                    setRemitForm({ ...remitForm, claim_id: e.target.value, payer_id: clm?.payer_id ?? "", settled_amount: clm?.approved_amount ?? "" });
                  }}>
                    <option value="">Select claim…</option>
                    {claims.filter((c) => c.status === "approved" || c.status === "partially_approved").map((c) => (
                      <option key={c.id} value={c.id}>{c.number} — {c.patient_name} (App: {rupees(c.approved_amount)})</option>
                    ))}
                  </SelectInput>
                </label>
                <label>Bank / EFT reference<TextInput required value={remitForm.reference_number} onChange={(e) => setRemitForm({ ...remitForm, reference_number: e.target.value })} /></label>
                <label>Received date<TextInput type="date" required value={remitForm.received_date} onChange={(e) => setRemitForm({ ...remitForm, received_date: e.target.value })} /></label>
                <label>Settled amount<TextInput required value={remitForm.settled_amount} onChange={(e) => setRemitForm({ ...remitForm, settled_amount: e.target.value })} /></label>
                <label>Disallowed<TextInput value={remitForm.disallowed_amount} onChange={(e) => setRemitForm({ ...remitForm, disallowed_amount: e.target.value })} /></label>
                <label>TDS withheld<TextInput value={remitForm.tds_withheld} onChange={(e) => setRemitForm({ ...remitForm, tds_withheld: e.target.value })} /></label>
                <Button type="submit">Record remittance</Button>
              </form>
            </Card>
          )}
          <Card>
            <h3>Payer AR ageing ({ageing?.as_of ?? "today"})</h3>
            {ageing?.payers.length ? (
              <DataTable>
                <thead><tr><th>Payer</th><th className="bill-num">0–30d</th><th className="bill-num">31–60d</th><th className="bill-num">61–90d</th><th className="bill-num">90+d</th><th className="bill-num">Total</th></tr></thead>
                <tbody>
                  {ageing.payers.map((row) => (
                    <tr key={row.payer_id}>
                      <td>{row.payer_name} ({row.payer_code})</td>
                      <td className="bill-num">{rupees(row["0_30"])}</td>
                      <td className="bill-num">{rupees(row["31_60"])}</td>
                      <td className="bill-num">{rupees(row["61_90"])}</td>
                      <td className="bill-num">{rupees(row["90_plus"])}</td>
                      <td className="bill-num"><strong>{rupees(row.total)}</strong></td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No outstanding payer receivables" description="All submitted/approved claims are settled." />}
          </Card>
          <Card>
            <h3>Remittance advices</h3>
            {remittances.length ? (
              <DataTable>
                <thead><tr><th>Advice #</th><th>Payer</th><th>Ref</th><th>Date</th><th className="bill-num">Settled</th><th className="bill-num">TDS</th><th className="bill-num">Net received</th></tr></thead>
                <tbody>
                  {remittances.map((r) => (
                    <tr key={r.id}>
                      <td><strong>{r.advice_number}</strong></td><td>{r.payer_name}</td><td>{r.reference_number}</td><td>{r.received_date}</td>
                      <td className="bill-num">{rupees(r.gross_settled)}</td><td className="bill-num">{rupees(r.tds_withheld)}</td><td className="bill-num"><strong>{rupees(r.net_received)}</strong></td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No remittances recorded" description="Recorded payer remittances appear here." />}
          </Card>
        </div>
      )}

      {!loading && tab === "schemes" && (
        <div className="page-stack">
          {canConfigure && (
            <Card>
              <h2>Configure insurance scheme / payer contract</h2>
              <form className="bill-form" onSubmit={handleCreateScheme}>
                <label>
                  Billing payer
                  <SelectInput required value={schemeForm.payer_id} onChange={(e) => setSchemeForm({ ...schemeForm, payer_id: e.target.value })}>
                    <option value="">Select payer…</option>
                    {payers.map((p) => (
                      <option key={p.id} value={p.id}>{p.name} ({p.code})</option>
                    ))}
                  </SelectInput>
                </label>
                <label>Scheme code<TextInput required value={schemeForm.code} onChange={(e) => setSchemeForm({ ...schemeForm, code: e.target.value })} /></label>
                <label>Scheme name<TextInput required value={schemeForm.name} onChange={(e) => setSchemeForm({ ...schemeForm, name: e.target.value })} /></label>
                <label>
                  Type
                  <SelectInput value={schemeForm.scheme_type} onChange={(e) => setSchemeForm({ ...schemeForm, scheme_type: e.target.value })}>
                    <option value="hib">HIB</option><option value="ssf">SSF</option><option value="corporate">Corporate</option><option value="other">Other</option>
                  </SelectInput>
                </label>
                <label>Annual cap (optional)<TextInput value={schemeForm.annual_cap} onChange={(e) => setSchemeForm({ ...schemeForm, annual_cap: e.target.value })} /></label>
                <label>Co-pay %<TextInput value={schemeForm.copay_percent} onChange={(e) => setSchemeForm({ ...schemeForm, copay_percent: e.target.value })} /></label>
                <label>Waiting days<TextInput type="number" min={0} value={schemeForm.waiting_period_days} onChange={(e) => setSchemeForm({ ...schemeForm, waiting_period_days: e.target.value })} /></label>
                <label>Required docs (comma-separated)<TextInput value={schemeForm.required_documents} onChange={(e) => setSchemeForm({ ...schemeForm, required_documents: e.target.value })} /></label>
                <label className="bill-check"><input type="checkbox" checked={schemeForm.requires_preauth} onChange={(e) => setSchemeForm({ ...schemeForm, requires_preauth: e.target.checked })} /> Requires pre-authorisation</label>
                <Button type="submit">Save scheme</Button>
              </form>
            </Card>
          )}
          <Card>
            <h3>Configured schemes</h3>
            {schemes.length ? (
              <DataTable>
                <thead><tr><th>Code</th><th>Name</th><th>Payer</th><th>Type</th><th className="bill-num">Cap</th><th className="bill-num">Co-pay %</th><th>Pre-auth</th><th>Required docs</th></tr></thead>
                <tbody>
                  {schemes.map((s) => (
                    <tr key={s.id}>
                      <td>{s.code}</td><td><strong>{s.name}</strong></td><td>{s.payer_name}</td><td>{s.scheme_type.toUpperCase()}</td>
                      <td className="bill-num">{s.annual_cap ? rupees(s.annual_cap) : "Unlimited"}</td>
                      <td className="bill-num">{s.copay_percent}%</td>
                      <td>{s.requires_preauth ? "Required" : "Optional"}</td>
                      <td>{s.required_documents.join(", ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            ) : <EmptyState title="No schemes configured" description="Configure facility HIB, SSF or corporate insurance contracts." />}
          </Card>
        </div>
      )}
    </div>
  );
}
