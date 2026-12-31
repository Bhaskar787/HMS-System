import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../auth/access";
import { searchPatients, type PatientSearchResult } from "../patients/api";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, EmptyState, PageHeader } from "../../shared/components/ui";
import {
  addReportAddendum, authoriseReport, cancelImagingOrder, createModality, createProcedure,
  createTemplate, fetchImagingOrders, fetchModalities, fetchMwl, fetchPacsConfig,
  fetchProcedures, fetchTemplates, linkPacsStudy, logRadiationDose, placeImagingOrder,
  savePacsConfig, saveReportDraft, updateMpps,
  type ImagingOrderRecord, type ImagingProcedureRecord, type ModalityRecord,
  type MwlItem, type PacsConfigRecord, type ReportTemplateRecord,
} from "./api";
import {
  canAddAddendum, canCancelOrder, canDraftReport, canPerformMpps,
  formatDoseSummary, orderStatusTone, pacsViewerHref,
} from "./presentation";

type Tab = "orders" | "mwl" | "setup";

export default function RadiologyPage() {
  const { user, facility } = useAuth();
  const canOrder = hasPermission(user, "radiology.order") || hasPermission(user, "radiology.write");
  const canPerform = hasPermission(user, "radiology.perform") || hasPermission(user, "radiology.write");
  const canApprove = hasPermission(user, "radiology.approve");
  const canConfigure = hasPermission(user, "radiology.configure") || hasPermission(user, "radiology.write");
  const pacsEnabled = isModuleEnabled(user, "pacs");
  const canReadPacs = pacsEnabled && hasPermission(user, "pacs.read");
  const canWritePacs = pacsEnabled && hasPermission(user, "pacs.write");
  const canConfigPacs = pacsEnabled && hasPermission(user, "pacs.configure");

  const [tab, setTab] = useState<Tab>("orders");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [modalities, setModalities] = useState<ModalityRecord[]>([]);
  const [procedures, setProcedures] = useState<ImagingProcedureRecord[]>([]);
  const [templates, setTemplates] = useState<ReportTemplateRecord[]>([]);
  const [orders, setOrders] = useState<ImagingOrderRecord[]>([]);
  const [mwl, setMwl] = useState<MwlItem[]>([]);
  const [selectedOrderId, setSelectedOrderId] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");

  const [patientQuery, setPatientQuery] = useState("");
  const [patientResults, setPatientResults] = useState<PatientSearchResult[]>([]);
  const [orderForm, setOrderForm] = useState({
    patient_id: "", procedure_id: "", priority: "routine",
    clinical_indication: "", pregnancy_status: "unknown",
    contrast_allergy_screen: "not_required", contrast_notes: "",
  });

  const [cancelReason, setCancelReason] = useState("");
  const [doseForm, setDoseForm] = useState({ kvp: "", mas: "", ctdi_vol: "", dlp: "", dap: "", notes: "" });
  const [reportForm, setReportForm] = useState({ template_id: "", findings: "", impression: "", is_critical_finding: false, critical_communicated_to: "" });
  const [addendumForm, setAddendumForm] = useState({ reason: "", text: "" });
  const [pacsUid, setPacsUid] = useState("");

  const [modalityForm, setModalityForm] = useState({ code: "", name: "", modality_type: "CR", ae_title: "", room: "" });
  const [procForm, setProcForm] = useState({ code: "", name: "", modality_id: "", requires_contrast: false, prep_notes: "", default_template_id: "" });
  const [tplForm, setTplForm] = useState({ code: "", name: "", modality_type: "CR", sections: "Technique, Findings, Impression", body_template: "" });
  const [pacsCfg, setPacsCfg] = useState<PacsConfigRecord>({ viewer_url_template: "", ae_title: "", dicomweb_base_url: "", is_active: true });

  const loadAll = useCallback(async () => {
    try {
      const [mods, procs, tpls, ords, worklist] = await Promise.all([
        fetchModalities(), fetchProcedures(), fetchTemplates(), fetchImagingOrders(statusFilter), fetchMwl(),
      ]);
      setModalities(mods); setProcedures(procs); setTemplates(tpls); setOrders(ords); setMwl(worklist);
      if (canReadPacs || canConfigPacs) {
        await fetchPacsConfig().then(setPacsCfg).catch(() => undefined);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load radiology workspace.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, canReadPacs, canConfigPacs]);

  useEffect(() => {
    let active = true;
    void Promise.all([
      fetchModalities(), fetchProcedures(), fetchTemplates(), fetchImagingOrders(statusFilter), fetchMwl(),
      canReadPacs || canConfigPacs ? fetchPacsConfig().catch(() => null) : Promise.resolve(null),
    ])
      .then(([mods, procs, tpls, ords, worklist, cfg]) => {
        if (!active) return;
        setModalities(mods); setProcedures(procs); setTemplates(tpls); setOrders(ords); setMwl(worklist);
        if (cfg) setPacsCfg(cfg);
        setError(null);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Could not load radiology workspace.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [facility, statusFilter, canReadPacs, canConfigPacs]);

  const selectedOrder = orders.find((o) => o.id === selectedOrderId) ?? orders[0] ?? null;
  const viewerHref = selectedOrder ? pacsViewerHref(selectedOrder, pacsEnabled) : null;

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

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="DIAGNOSTICS · RIS & PACS"
        title="Radiology & imaging"
        description="Place imaging orders, run modality worklist & MPPS, log radiation dose, and authorise versioned reports."
      />
      <div className="rbac-tabs" role="tablist" aria-label="Radiology sections">
        {([
          ["orders", "Orders & reporting"],
          ["mwl", "Modality worklist (MWL)"],
          ...(canConfigure || canConfigPacs ? [["setup", "Modalities, catalog & PACS"] as const] : []),
        ] as const).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key}
            className={`rbac-tab ${tab === key ? "active" : ""}`} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>

      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
      {loading && <Card><p className="loading-state" role="status">Loading radiology workspace…</p></Card>}

      {!loading && tab === "orders" && (
        <>
          {canOrder && (
            <Card>
              <h2>Place imaging order</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(async () => {
                  const created = await placeImagingOrder(orderForm);
                  setSelectedOrderId(created.id);
                  setOrderForm((f) => ({ ...f, clinical_indication: "", contrast_notes: "" }));
                }, "Imaging order placed and charge captured.");
              }}>
                <label>
                  Find patient (UHID / name / phone)
                  <div style={{ display: "flex", gap: 8 }}>
                    <input value={patientQuery} onChange={(e) => setPatientQuery(e.target.value)} placeholder="e.g. A01-000001" />
                    <Button type="button" variant="secondary" onClick={() => {
                      if (!patientQuery.trim()) return;
                      void searchPatients(patientQuery).then((res) => {
                        setPatientResults(res.results);
                        if (res.results[0]) setOrderForm((f) => ({ ...f, patient_id: res.results[0].id }));
                      }).catch((err) => setError(err instanceof Error ? err.message : "Search failed."));
                    }}>Search</Button>
                  </div>
                </label>
                <label>
                  Patient
                  <select required value={orderForm.patient_id} onChange={(e) => setOrderForm({ ...orderForm, patient_id: e.target.value })}>
                    <option value="">Select patient</option>
                    {patientResults.map((p) => <option key={p.id} value={p.id}>{p.uhid} · {p.name}</option>)}
                  </select>
                </label>
                <label>
                  Procedure
                  <select required value={orderForm.procedure_id} onChange={(e) => {
                    const proc = procedures.find((p) => p.id === e.target.value);
                    setOrderForm({
                      ...orderForm,
                      procedure_id: e.target.value,
                      contrast_allergy_screen: proc?.requires_contrast ? "cleared" : "not_required",
                    });
                  }}>
                    <option value="">Select procedure</option>
                    {procedures.filter((p) => p.is_active).map((p) => (
                      <option key={p.id} value={p.id}>{p.code} · {p.name} ({p.modality_code})</option>
                    ))}
                  </select>
                </label>
                <label>
                  Priority
                  <select value={orderForm.priority} onChange={(e) => setOrderForm({ ...orderForm, priority: e.target.value })}>
                    <option value="routine">Routine</option>
                    <option value="urgent">Urgent</option>
                    <option value="stat">STAT</option>
                  </select>
                </label>
                <label>
                  Pregnancy screen
                  <select value={orderForm.pregnancy_status} onChange={(e) => setOrderForm({ ...orderForm, pregnancy_status: e.target.value })}>
                    <option value="unknown">Unknown</option>
                    <option value="not_pregnant">Not pregnant</option>
                    <option value="pregnant">Pregnant</option>
                    <option value="not_applicable">Not applicable</option>
                  </select>
                </label>
                <label>
                  Contrast screen
                  <select value={orderForm.contrast_allergy_screen} onChange={(e) => setOrderForm({ ...orderForm, contrast_allergy_screen: e.target.value })}>
                    <option value="not_required">Not required</option>
                    <option value="cleared">Cleared</option>
                    <option value="allergy_flagged">Allergy / renal flag</option>
                  </select>
                </label>
                <label>
                  Clinical indication
                  <input required value={orderForm.clinical_indication} onChange={(e) => setOrderForm({ ...orderForm, clinical_indication: e.target.value })} />
                </label>
                <label>
                  Contrast safety notes
                  <input value={orderForm.contrast_notes} onChange={(e) => setOrderForm({ ...orderForm, contrast_notes: e.target.value })} />
                </label>
                <div className="form-actions"><Button type="submit">Place imaging order</Button></div>
              </form>
            </Card>
          )}

          <Card>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
              <h2>Imaging orders</h2>
              <select aria-label="Filter order status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                <option value="">All statuses</option>
                <option value="ordered">Ordered</option>
                <option value="scheduled">Scheduled</option>
                <option value="in_progress">In progress</option>
                <option value="completed">Completed</option>
                <option value="reported">Reported</option>
                <option value="authorised">Authorised</option>
                <option value="cancelled">Cancelled</option>
              </select>
            </div>
            <div className="table-wrap" style={{ marginTop: 12 }}>
              <table className="data-table">
                <thead><tr><th>Accession</th><th>Patient</th><th>Procedure</th><th>Modality</th><th>Priority</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {orders.length ? orders.map((o) => (
                    <tr key={o.id}>
                      <td><strong>{o.accession_number}</strong></td>
                      <td>{o.patient_uhid} · {o.patient_name}</td>
                      <td>{o.procedure_code} · {o.procedure_name}</td>
                      <td>{o.modality_code}</td>
                      <td>{o.priority.toUpperCase()}</td>
                      <td><Badge tone={orderStatusTone(o.status)}>{o.status.replaceAll("_", " ")}</Badge></td>
                      <td><Button type="button" variant="secondary" onClick={() => setSelectedOrderId(o.id)}>Open</Button></td>
                    </tr>
                  )) : <tr><td colSpan={7} className="empty">No imaging orders found.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>

          {selectedOrder && (
            <Card>
              <h2>{selectedOrder.accession_number} — {selectedOrder.procedure_name}</h2>
              <p className="hint">
                Patient: {selectedOrder.patient_uhid} · {selectedOrder.patient_name} · Indication: {selectedOrder.clinical_indication}
              </p>

              <div className="form-actions" style={{ marginTop: 12, flexWrap: "wrap" }}>
                {canPerform && canPerformMpps(selectedOrder.status) && (
                  <>
                    <Button type="button" variant="secondary" onClick={() => void runAction(() => updateMpps(selectedOrder.id, { mpps_status: "IN PROGRESS" }).then(() => undefined), "MPPS marked IN PROGRESS.")}>Start scan (MPPS)</Button>
                    <Button type="button" onClick={() => void runAction(() => updateMpps(selectedOrder.id, { mpps_status: "COMPLETED" }).then(() => undefined), "MPPS marked COMPLETED.")}>Complete scan (MPPS)</Button>
                    <Button type="button" variant="quiet" onClick={() => void runAction(() => updateMpps(selectedOrder.id, { mpps_status: "DISCONTINUED" }).then(() => undefined), "MPPS discontinued.")}>Discontinue</Button>
                  </>
                )}
                {viewerHref && (
                  <a className="button button-secondary" href={viewerHref} target="_blank" rel="noreferrer">Open in PACS viewer</a>
                )}
              </div>

              {canOrder && canCancelOrder(selectedOrder.status) && (
                <form className="form-grid" style={{ marginTop: 14 }} onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => cancelImagingOrder(selectedOrder.id, cancelReason).then(() => setCancelReason("")), "Order cancelled and charge released.");
                }}>
                  <label>Cancel reason<input required value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} placeholder="Ordered in error" /></label>
                  <div className="form-actions"><Button type="submit" variant="danger">Cancel order</Button></div>
                </form>
              )}

              {canPerform && selectedOrder.status !== "cancelled" && (
                <form className="form-grid" style={{ marginTop: 16 }} onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => logRadiationDose(selectedOrder.id, {
                    kvp: doseForm.kvp || null, mas: doseForm.mas || null,
                    ctdi_vol: doseForm.ctdi_vol || null, dlp: doseForm.dlp || null, dap: doseForm.dap || null, notes: doseForm.notes,
                  }).then(() => setDoseForm({ kvp: "", mas: "", ctdi_vol: "", dlp: "", dap: "", notes: "" })), "Radiation dose logged.");
                }}>
                  <label>kVp<input value={doseForm.kvp} onChange={(e) => setDoseForm({ ...doseForm, kvp: e.target.value })} /></label>
                  <label>mAs<input value={doseForm.mas} onChange={(e) => setDoseForm({ ...doseForm, mas: e.target.value })} /></label>
                  <label>CTDIvol<input value={doseForm.ctdi_vol} onChange={(e) => setDoseForm({ ...doseForm, ctdi_vol: e.target.value })} /></label>
                  <label>DLP<input value={doseForm.dlp} onChange={(e) => setDoseForm({ ...doseForm, dlp: e.target.value })} /></label>
                  <label>DAP<input value={doseForm.dap} onChange={(e) => setDoseForm({ ...doseForm, dap: e.target.value })} /></label>
                  <div className="form-actions"><Button type="submit" variant="secondary">Log dose</Button></div>
                </form>
              )}

              {!!selectedOrder.dose_logs.length && (
                <ul className="perms" style={{ marginTop: 10 }}>
                  {selectedOrder.dose_logs.map((d) => <li key={d.id}>{d.modality_code}: {formatDoseSummary(d)}</li>)}
                </ul>
              )}

              {canWritePacs && (
                <form className="form-grid" style={{ marginTop: 14 }} onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => linkPacsStudy({ order_id: selectedOrder.id, study_instance_uid: pacsUid }).then(() => setPacsUid("")), "PACS StudyInstanceUID linked.");
                }}>
                  <label>Link PACS StudyInstanceUID<input required value={pacsUid} onChange={(e) => setPacsUid(e.target.value)} placeholder="1.2.840.10008..." /></label>
                  <div className="form-actions"><Button type="submit" variant="secondary">Attach PACS study</Button></div>
                </form>
              )}

              {(canPerform || canApprove) && canDraftReport(selectedOrder.status) && (
                <form className="form-grid" style={{ marginTop: 16 }} onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => saveReportDraft(selectedOrder.id, {
                    template_id: reportForm.template_id || null,
                    findings: reportForm.findings,
                    impression: reportForm.impression,
                    is_critical_finding: reportForm.is_critical_finding,
                    critical_communicated_to: reportForm.critical_communicated_to,
                  }).then(() => undefined), "Report draft version saved.");
                }}>
                  <label>
                    Template
                    <select value={reportForm.template_id} onChange={(e) => setReportForm({ ...reportForm, template_id: e.target.value })}>
                      <option value="">Free text</option>
                      {templates.filter((t) => t.is_active).map((t) => <option key={t.id} value={t.id}>{t.code} · {t.name}</option>)}
                    </select>
                  </label>
                  <label>Findings<textarea required rows={3} value={reportForm.findings} onChange={(e) => setReportForm({ ...reportForm, findings: e.target.value })} /></label>
                  <label>Impression<textarea required rows={2} value={reportForm.impression} onChange={(e) => setReportForm({ ...reportForm, impression: e.target.value })} /></label>
                  <div className="form-actions">
                    <Button type="submit" variant="secondary">Save draft version</Button>
                    {canApprove && selectedOrder.report && (
                      <Button type="button" onClick={() => void runAction(() => authoriseReport(selectedOrder.id).then(() => undefined), "Report authorised.")}>Authorise report</Button>
                    )}
                  </div>
                </form>
              )}

              {selectedOrder.report && (
                <div style={{ marginTop: 14 }}>
                  <h3>Report ({selectedOrder.report.status}, v{selectedOrder.report.current_version})</h3>
                  {selectedOrder.report.versions.map((v) => (
                    <div key={v.id} className="card" style={{ marginTop: 8 }}>
                      <strong>Version {v.version_number}</strong>
                      <p><strong>Findings:</strong> {v.findings}</p>
                      <p><strong>Impression:</strong> {v.impression}</p>
                    </div>
                  ))}
                  {selectedOrder.report.addenda.map((a) => (
                    <div key={a.id} className="card" style={{ marginTop: 8 }}>
                      <strong>Addendum #{a.addendum_number} ({a.reason})</strong>
                      <p>{a.text}</p>
                    </div>
                  ))}
                </div>
              )}

              {canApprove && canAddAddendum(selectedOrder) && (
                <form className="form-grid" style={{ marginTop: 14 }} onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => addReportAddendum(selectedOrder.id, addendumForm).then(() => setAddendumForm({ reason: "", text: "" })), "Addendum signed.");
                }}>
                  <label>Addendum reason<input required value={addendumForm.reason} onChange={(e) => setAddendumForm({ ...addendumForm, reason: e.target.value })} /></label>
                  <label>Addendum text<textarea required rows={2} value={addendumForm.text} onChange={(e) => setAddendumForm({ ...addendumForm, text: e.target.value })} /></label>
                  <div className="form-actions"><Button type="submit">Append signed addendum</Button></div>
                </form>
              )}
            </Card>
          )}
        </>
      )}

      {!loading && tab === "mwl" && (
        <Card>
          <h2>DICOM Modality Worklist (MWL)</h2>
          {mwl.length ? (
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Accession</th><th>Patient ID</th><th>Patient</th><th>Modality</th><th>AE Title</th><th>Procedure</th><th>Priority</th></tr></thead>
                <tbody>
                  {mwl.map((item) => (
                    <tr key={item.order_id}>
                      <td><strong>{item.AccessionNumber}</strong></td>
                      <td>{item.PatientID}</td>
                      <td>{item.PatientName}</td>
                      <td>{item.Modality}</td>
                      <td>{item.ScheduledStationAETitle || "—"}</td>
                      <td>{item.RequestedProcedureID} · {item.ScheduledProcedureStepDescription}</td>
                      <td>{item.Priority}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <EmptyState title="Worklist empty" description="No ordered or scheduled imaging studies are waiting." />}
        </Card>
      )}

      {!loading && tab === "setup" && (
        <div className="page-stack">
          {canConfigure && (
            <>
              <Card>
                <h2>Add modality</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => createModality(modalityForm).then(() => setModalityForm({ code: "", name: "", modality_type: "CR", ae_title: "", room: "" })), "Modality saved.");
                }}>
                  <label>Code<input required value={modalityForm.code} onChange={(e) => setModalityForm({ ...modalityForm, code: e.target.value.toUpperCase() })} placeholder="CT-1" /></label>
                  <label>Name<input required value={modalityForm.name} onChange={(e) => setModalityForm({ ...modalityForm, name: e.target.value })} placeholder="64-Slice CT" /></label>
                  <label>DICOM type<select value={modalityForm.modality_type} onChange={(e) => setModalityForm({ ...modalityForm, modality_type: e.target.value })}><option value="CR">X-Ray (CR)</option><option value="DX">Digital X-Ray (DX)</option><option value="US">Ultrasound (US)</option><option value="CT">CT</option><option value="MR">MRI</option><option value="MG">Mammography</option><option value="EC">Echo</option><option value="OT">Other</option></select></label>
                  <label>AE Title<input value={modalityForm.ae_title} onChange={(e) => setModalityForm({ ...modalityForm, ae_title: e.target.value })} /></label>
                  <label>Room<input value={modalityForm.room} onChange={(e) => setModalityForm({ ...modalityForm, room: e.target.value })} /></label>
                  <div className="form-actions"><Button type="submit">Add modality</Button></div>
                </form>
                <p className="hint" style={{ marginTop: 8 }}>Active modalities: {modalities.map((m) => `${m.code} (${m.modality_type})`).join(", ") || "None"}</p>
              </Card>
              <Card>
                <h2>Add report template</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => createTemplate({
                    ...tplForm,
                    sections: tplForm.sections.split(",").map((s) => s.trim()).filter(Boolean),
                  }).then(() => setTplForm({ code: "", name: "", modality_type: "CR", sections: "Technique, Findings, Impression", body_template: "" })), "Report template saved.");
                }}>
                  <label>Code<input required value={tplForm.code} onChange={(e) => setTplForm({ ...tplForm, code: e.target.value.toUpperCase() })} /></label>
                  <label>Name<input required value={tplForm.name} onChange={(e) => setTplForm({ ...tplForm, name: e.target.value })} /></label>
                  <label>Sections (comma-separated)<input value={tplForm.sections} onChange={(e) => setTplForm({ ...tplForm, sections: e.target.value })} /></label>
                  <div className="form-actions"><Button type="submit">Add template</Button></div>
                </form>
              </Card>
              <Card>
                <h2>Add imaging procedure</h2>
                <form className="form-grid" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction(() => createProcedure({
                    ...procForm, default_template_id: procForm.default_template_id || null,
                  }).then(() => setProcForm({ code: "", name: "", modality_id: "", requires_contrast: false, prep_notes: "", default_template_id: "" })), "Procedure saved.");
                }}>
                  <label>Code<input required value={procForm.code} onChange={(e) => setProcForm({ ...procForm, code: e.target.value.toUpperCase() })} /></label>
                  <label>Name<input required value={procForm.name} onChange={(e) => setProcForm({ ...procForm, name: e.target.value })} /></label>
                  <label>Modality<select required value={procForm.modality_id} onChange={(e) => setProcForm({ ...procForm, modality_id: e.target.value })}><option value="">Select modality</option>{modalities.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}</select></label>
                  <label className="check-option"><input type="checkbox" checked={procForm.requires_contrast} onChange={(e) => setProcForm({ ...procForm, requires_contrast: e.target.checked })} />Requires contrast</label>
                  <div className="form-actions"><Button type="submit">Add procedure</Button></div>
                </form>
              </Card>
            </>
          )}
          {canConfigPacs && (
            <Card>
              <h2>External PACS configuration</h2>
              <form className="form-grid" onSubmit={(e: FormEvent) => {
                e.preventDefault();
                void runAction(() => savePacsConfig(pacsCfg).then(() => undefined), "PACS settings saved.");
              }}>
                <label>Viewer URL template<input value={pacsCfg.viewer_url_template} onChange={(e) => setPacsCfg({ ...pacsCfg, viewer_url_template: e.target.value })} placeholder="https://pacs.hospital.local/viewer?StudyInstanceUID={study_instance_uid}" /></label>
                <label>PACS AE Title<input value={pacsCfg.ae_title} onChange={(e) => setPacsCfg({ ...pacsCfg, ae_title: e.target.value })} /></label>
                <label>DICOMweb base URL<input value={pacsCfg.dicomweb_base_url} onChange={(e) => setPacsCfg({ ...pacsCfg, dicomweb_base_url: e.target.value })} /></label>
                <div className="form-actions"><Button type="submit">Save PACS config</Button></div>
              </form>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
