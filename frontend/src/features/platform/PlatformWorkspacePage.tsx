import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import {
  Badge,
  Button,
  Card,
  DataTable,
  EmptyState,
  LoadingState,
  PageHeader,
  SelectInput,
  TextInput,
} from "../../shared/components/ui";
import {
  createWebhookSubscription,
  createZplTemplate,
  exportDowntimeSnapshot,
  fetchAiAuditLogs,
  fetchAiConfig,
  fetchAiConsents,
  fetchAiSuggestions,
  fetchDowntimeBackEntries,
  fetchDowntimeSnapshots,
  fetchEdgeNodes,
  fetchEdgeQueue,
  fetchFhirMetadata,
  fetchOutboxEvents,
  fetchWebhookSubscriptions,
  fetchZplTemplates,
  generateAiDraft,
  registerEdgeNode,
  relayOutboxNow,
  renderZplTemplate,
  replayOutboxEvent,
  reviewAiSuggestion,
  reviewDowntimeBackEntry,
  searchFhirResource,
  sendEdgeHeartbeat,
  setPatientAiConsent,
  updateAiConfig,
  type AiAuditLogRecord,
  type AiConsentRecord,
  type AiFacilityConfigRecord,
  type AiPilotType,
  type AiSuggestionRecord,
  type DowntimeBackEntryRecord,
  type DowntimeSnapshotRecord,
  type EdgeNodeRecord,
  type EdgeQueueItemRecord,
  type FhirBundleResponse,
  type OutboxEventRecord,
  type WebhookSubscriptionRecord,
  type ZplTemplateRecord,
} from "./api";
import {
  AI_PILOT_LABELS,
  aiStatusTone,
  bundleEntries,
  FHIR_RESOURCE_TYPES,
  missingReviewNote,
  outboxStatusTone,
  resolveActivePlatformTab,
  visiblePlatformTabs,
  type PlatformTabKey,
} from "./presentation";
import "./platform.css";

export default function PlatformWorkspacePage() {
  const { user, facility } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const tabs = visiblePlatformTabs(user);
  const activeTab = resolveActivePlatformTab(searchParams.get("tab"), tabs);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Outbox state
  const [events, setEvents] = useState<OutboxEventRecord[]>([]);
  const [subscriptions, setSubscriptions] = useState<WebhookSubscriptionRecord[]>([]);
  const [eventStatusFilter, setEventStatusFilter] = useState("");
  const [subForm, setSubForm] = useState({
    name: "",
    target_url: "https://",
    event_types: "order.placed,result.authorised",
    signing_secret: "",
    delivery_mode: "dry_run" as "dry_run" | "webhook",
  });

  // Edge state
  const [nodes, setNodes] = useState<EdgeNodeRecord[]>([]);
  const [zplTemplates, setZplTemplates] = useState<ZplTemplateRecord[]>([]);
  const [edgeQueue, setEdgeQueue] = useState<EdgeQueueItemRecord[]>([]);
  const [snapshots, setSnapshots] = useState<DowntimeSnapshotRecord[]>([]);
  const [backEntries, setBackEntries] = useState<DowntimeBackEntryRecord[]>([]);
  const [nodeForm, setNodeForm] = useState({ code: "", name: "", key_material: "", software_version: "1.0.0" });
  const [tplForm, setTplForm] = useState({
    code: "",
    name: "",
    kind: "wristband" as "wristband" | "specimen_barcode" | "pharmacy_label",
    template_body: "^XA^FO20,20^FD{{patient_name}} ({{uhid}})^FS^XZ",
  });
  const [zplPreview, setZplPreview] = useState<string>("");
  const [zplPatientName, setZplPatientName] = useState("Asha Gurung");
  const [zplUhid, setZplUhid] = useState("A01-0000001");
  const [entryNotes, setEntryNotes] = useState<Record<string, string>>({});

  // FHIR state
  const [fhirResource, setFhirResource] = useState<string>("Patient");
  const [fhirQuery, setFhirQuery] = useState<string>("");
  const [fhirResult, setFhirResult] = useState<FhirBundleResponse | null>(null);

  // AI Pilots state
  const [aiConfig, setAiConfig] = useState<AiFacilityConfigRecord | null>(null);
  const [aiConsents, setAiConsents] = useState<AiConsentRecord[]>([]);
  const [aiSuggestions, setAiSuggestions] = useState<AiSuggestionRecord[]>([]);
  const [aiAuditLogs, setAiAuditLogs] = useState<AiAuditLogRecord[]>([]);
  const [consentForm, setConsentForm] = useState({ patient_id: "", is_granted: true, note: "" });
  const [draftForm, setDraftForm] = useState<{
    pilot_type: AiPilotType;
    encounter_id: string;
    invoice_id: string;
    complaint: string;
    query_text: string;
  }>({
    pilot_type: "demand_forecast",
    encounter_id: "",
    invoice_id: "",
    complaint: "",
    query_text: "",
  });
  const [aiReviewNotes, setAiReviewNotes] = useState<Record<string, string>>({});

  async function loadTabData(tab: PlatformTabKey | null) {
    if (!tab) {
      setLoading(false);
      return;
    }
    try {
      if (tab === "outbox") {
        const [ev, subs] = await Promise.all([
          fetchOutboxEvents(eventStatusFilter),
          fetchWebhookSubscriptions(),
        ]);
        setEvents(ev);
        setSubscriptions(subs);
      } else if (tab === "edge") {
        const [n, t, q, s, b] = await Promise.all([
          fetchEdgeNodes(),
          fetchZplTemplates(),
          fetchEdgeQueue(),
          fetchDowntimeSnapshots(),
          fetchDowntimeBackEntries(),
        ]);
        setNodes(n);
        setZplTemplates(t);
        setEdgeQueue(q);
        setSnapshots(s);
        setBackEntries(b);
      } else if (tab === "fhir") {
        const cap = await fetchFhirMetadata();
        setFhirResult(cap);
      } else if (tab === "ai_pilots") {
        const [cfg, cons, sug, logs] = await Promise.all([
          fetchAiConfig(),
          fetchAiConsents(),
          fetchAiSuggestions(),
          fetchAiAuditLogs(),
        ]);
        setAiConfig(cfg);
        setAiConsents(cons);
        setAiSuggestions(sug);
        setAiAuditLogs(logs);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load platform workspace data.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    let active = true;
    if (!activeTab) return () => { active = false; };
    const fetchCurrent = async () => {
      if (activeTab === "outbox") {
        const [ev, subs] = await Promise.all([
          fetchOutboxEvents(eventStatusFilter),
          fetchWebhookSubscriptions(),
        ]);
        if (active) { setEvents(ev); setSubscriptions(subs); }
      } else if (activeTab === "edge") {
        const [n, t, q, s, b] = await Promise.all([
          fetchEdgeNodes(),
          fetchZplTemplates(),
          fetchEdgeQueue(),
          fetchDowntimeSnapshots(),
          fetchDowntimeBackEntries(),
        ]);
        if (active) { setNodes(n); setZplTemplates(t); setEdgeQueue(q); setSnapshots(s); setBackEntries(b); }
      } else if (activeTab === "fhir") {
        const cap = await fetchFhirMetadata();
        if (active) setFhirResult(cap);
      } else if (activeTab === "ai_pilots") {
        const [cfg, cons, sug, logs] = await Promise.all([
          fetchAiConfig(),
          fetchAiConsents(),
          fetchAiSuggestions(),
          fetchAiAuditLogs(),
        ]);
        if (active) { setAiConfig(cfg); setAiConsents(cons); setAiSuggestions(sug); setAiAuditLogs(logs); }
      }
    };
    void fetchCurrent()
      .then(() => { if (active) setError(null); })
      .catch((err) => { if (active) setError(err instanceof Error ? err.message : "Could not load platform workspace data."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [activeTab, facility, eventStatusFilter]);

  async function runAction(task: () => Promise<void>, okMessage: string) {
    setError(null);
    setNotice(null);
    try {
      await task();
      setNotice(okMessage);
      await loadTabData(activeTab);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
    }
  }

  function selectTab(next: PlatformTabKey) {
    setNotice(null);
    setError(null);
    setSearchParams({ tab: next });
  }

  if (!tabs.length || !activeTab) {
    return (
      <EmptyState
        title="No Phase 4 platform modules enabled"
        description="Enable Outbox, Edge, FHIR R4, or Governed AI Pilots in Feature modules with the matching role permissions."
      />
    );
  }

  const canOutboxConfigure = hasPermission(user, "outbox.configure");
  const canOutboxWrite = hasPermission(user, "outbox.write");
  const canOutboxReplay = hasPermission(user, "outbox.replay");
  const canEdgeConfigure = hasPermission(user, "edge.configure");
  const canEdgeWrite = hasPermission(user, "edge.write");
  const canEdgeReconcile = hasPermission(user, "edge.reconcile");
  const canAiConfigure = hasPermission(user, "ai_pilots.configure");
  const canAiConsent = hasPermission(user, "ai_pilots.manage_consent");
  const canAiWrite = hasPermission(user, "ai_pilots.write");
  const canAiReview = hasPermission(user, "ai_pilots.review");

  const bundleItems = bundleEntries(fhirResult);

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="PHASE 4 PLATFORM"
        title="Platform, interoperability & AI governance"
        description="Transactional outbox relay, on-site edge & downtime reconciliation, FHIR R4 facade, and human-in-the-loop AI pilots."
      />

      <div className="rbac-tabs" role="tablist" aria-label="Platform sections">
        {tabs.map((tab) => (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.key}
            className={`rbac-tab ${activeTab === tab.key ? "active" : ""}`}
            onClick={() => selectTab(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
      {loading && <LoadingState label="Loading platform workspace…" />}

      {!loading && activeTab === "outbox" && (
        <div className="page-stack">
          <div className="platform-grid">
            <Card>
              <h2>Outbox relay & filtering</h2>
              <div className="platform-form">
                <label>
                  Status filter
                  <SelectInput value={eventStatusFilter} onChange={(e) => setEventStatusFilter(e.target.value)}>
                    <option value="">All statuses</option>
                    <option value="pending">Pending</option>
                    <option value="delivered">Delivered</option>
                    <option value="failed">Failed</option>
                    <option value="dead_letter">Dead letter</option>
                  </SelectInput>
                </label>
                <div className="platform-inline-actions">
                  <Button type="button" variant="secondary" onClick={() => void loadTabData("outbox")}>
                    Refresh events
                  </Button>
                  {canOutboxWrite && (
                    <Button
                      type="button"
                      onClick={() =>
                        void runAction(async () => {
                          const res = await relayOutboxNow(50);
                          setNotice(`Relayed ${res.processed} events (${res.delivered} delivered, ${res.failed} failed).`);
                        }, "Outbox relay completed.")
                      }
                    >
                      Run relay batch
                    </Button>
                  )}
                </div>
              </div>
            </Card>

            {canOutboxConfigure && (
              <Card>
                <h2>Add webhook subscription</h2>
                <form
                  className="platform-form"
                  onSubmit={(e: FormEvent) => {
                    e.preventDefault();
                    void runAction(
                      () =>
                        createWebhookSubscription({
                          name: subForm.name,
                          target_url: subForm.target_url,
                          event_types: subForm.event_types.split(",").map((s) => s.trim()).filter(Boolean),
                          signing_secret: subForm.signing_secret,
                          delivery_mode: subForm.delivery_mode,
                        }).then(() => {
                          setSubForm((prev) => ({ ...prev, name: "", signing_secret: "" }));
                        }),
                      "Webhook subscription saved (signing secret hashed)."
                    );
                  }}
                >
                  <label>
                    Name
                    <TextInput value={subForm.name} onChange={(e) => setSubForm({ ...subForm, name: e.target.value })} required />
                  </label>
                  <label>
                    Target URL
                    <TextInput value={subForm.target_url} onChange={(e) => setSubForm({ ...subForm, target_url: e.target.value })} required />
                  </label>
                  <label>
                    Event types (comma-separated or *)
                    <TextInput value={subForm.event_types} onChange={(e) => setSubForm({ ...subForm, event_types: e.target.value })} required />
                  </label>
                  <label>
                    Signing secret (hashed on save)
                    <TextInput type="password" value={subForm.signing_secret} onChange={(e) => setSubForm({ ...subForm, signing_secret: e.target.value })} required />
                  </label>
                  <label>
                    Delivery mode
                    <SelectInput
                      value={subForm.delivery_mode}
                      onChange={(e) => setSubForm({ ...subForm, delivery_mode: e.target.value as "dry_run" | "webhook" })}
                    >
                      <option value="dry_run">Dry-run adapter</option>
                      <option value="webhook">Signed HTTP webhook</option>
                    </SelectInput>
                  </label>
                  <Button type="submit">Save subscription</Button>
                </form>
              </Card>
            )}
          </div>

          <Card>
            <h2>Webhook subscriptions</h2>
            {subscriptions.length === 0 ? (
              <EmptyState title="No webhook subscriptions" description="Add a facility subscription to sign and deliver outbox events." />
            ) : (
              <DataTable>
                <thead>
                  <tr><th>Name</th><th>Mode</th><th>Events</th><th>Target URL</th><th>Status</th></tr>
                </thead>
                <tbody>
                  {subscriptions.map((sub) => (
                    <tr key={sub.id}>
                      <td>{sub.name}</td>
                      <td>{sub.delivery_mode}</td>
                      <td>{sub.event_types.join(", ")}</td>
                      <td>{sub.target_url}</td>
                      <td><Badge tone={sub.is_active ? "success" : "neutral"}>{sub.is_active ? "Active" : "Inactive"}</Badge></td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            )}
          </Card>

          <Card>
            <h2>Outbox events</h2>
            {events.length === 0 ? (
              <EmptyState title="No outbox events" description="Clinical and revenue transitions emit outbox events automatically when enabled." />
            ) : (
              <DataTable>
                <thead>
                  <tr><th>Event</th><th>Aggregate</th><th>Status</th><th>Attempts</th><th>Last error</th><th>Actions</th></tr>
                </thead>
                <tbody>
                  {events.map((ev) => (
                    <tr key={ev.id}>
                      <td><strong>{ev.event_type}</strong><br /><small>{ev.event_id}</small></td>
                      <td>{ev.aggregate_type} / {ev.aggregate_id}</td>
                      <td><Badge tone={outboxStatusTone(ev.status)}>{ev.status}</Badge></td>
                      <td>{ev.attempts}</td>
                      <td>{ev.last_error || "—"}</td>
                      <td>
                        {canOutboxReplay && (ev.status === "failed" || ev.status === "dead_letter") ? (
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() => void runAction(() => replayOutboxEvent(ev.id).then(() => undefined), "Event re-queued for relay.")}
                          >
                            Replay
                          </Button>
                        ) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            )}
          </Card>
        </div>
      )}

      {!loading && activeTab === "edge" && (
        <div className="page-stack">
          <div className="platform-grid">
            {canEdgeConfigure && (
              <Card>
                <h2>Register edge node</h2>
                <form
                  className="platform-form"
                  onSubmit={(e: FormEvent) => {
                    e.preventDefault();
                    void runAction(
                      () =>
                        registerEdgeNode({
                          code: nodeForm.code,
                          name: nodeForm.name,
                          key_material: nodeForm.key_material,
                          software_version: nodeForm.software_version,
                          capabilities: ["zpl_print", "analyzer_queue", "downtime_sync"],
                        }).then(() => setNodeForm({ code: "", name: "", key_material: "", software_version: "1.0.0" })),
                      "Edge node registered."
                    );
                  }}
                >
                  <label>Node code<TextInput value={nodeForm.code} onChange={(e) => setNodeForm({ ...nodeForm, code: e.target.value })} required /></label>
                  <label>Name<TextInput value={nodeForm.name} onChange={(e) => setNodeForm({ ...nodeForm, name: e.target.value })} required /></label>
                  <label>Key material (hashed)<TextInput type="password" value={nodeForm.key_material} onChange={(e) => setNodeForm({ ...nodeForm, key_material: e.target.value })} required /></label>
                  <label>Software version<TextInput value={nodeForm.software_version} onChange={(e) => setNodeForm({ ...nodeForm, software_version: e.target.value })} /></label>
                  <Button type="submit">Register node</Button>
                </form>
              </Card>
            )}

            {canEdgeConfigure && (
              <Card>
                <h2>Create ZPL label template</h2>
                <form
                  className="platform-form"
                  onSubmit={(e: FormEvent) => {
                    e.preventDefault();
                    void runAction(
                      () => createZplTemplate(tplForm).then(() => setTplForm((p) => ({ ...p, code: "", name: "" }))),
                      "ZPL template saved."
                    );
                  }}
                >
                  <label>Template code<TextInput value={tplForm.code} onChange={(e) => setTplForm({ ...tplForm, code: e.target.value })} required /></label>
                  <label>Name<TextInput value={tplForm.name} onChange={(e) => setTplForm({ ...tplForm, name: e.target.value })} required /></label>
                  <label>
                    Kind
                    <SelectInput value={tplForm.kind} onChange={(e) => setTplForm({ ...tplForm, kind: e.target.value as ZplTemplateRecord["kind"] })}>
                      <option value="wristband">Patient wristband</option>
                      <option value="specimen_barcode">Specimen barcode</option>
                      <option value="pharmacy_label">Pharmacy label</option>
                    </SelectInput>
                  </label>
                  <label>
                    Template body
                    <textarea className="platform-textarea" value={tplForm.template_body} onChange={(e) => setTplForm({ ...tplForm, template_body: e.target.value })} required />
                  </label>
                  <Button type="submit">Save ZPL template</Button>
                </form>
              </Card>
            )}
          </div>

          <Card>
            <h2>Registered edge nodes</h2>
            {nodes.length === 0 ? (
              <EmptyState title="No edge nodes registered" description="Register an on-site edge appliance to receive heartbeats and downtime packs." />
            ) : (
              <DataTable>
                <thead>
                  <tr><th>Code</th><th>Name</th><th>Status</th><th>Version</th><th>Last heartbeat</th><th>Actions</th></tr>
                </thead>
                <tbody>
                  {nodes.map((node) => (
                    <tr key={node.id}>
                      <td><strong>{node.code}</strong></td>
                      <td>{node.name}</td>
                      <td><Badge tone={node.status === "active" ? "success" : "warning"}>{node.status}</Badge></td>
                      <td>{node.software_version || "—"}</td>
                      <td>{node.last_heartbeat_at ? new Date(node.last_heartbeat_at).toLocaleString() : "Never"}</td>
                      <td>
                        {canEdgeWrite && node.status === "active" ? (
                          <Button type="button" variant="secondary" onClick={() => void runAction(() => sendEdgeHeartbeat({ node_code: node.code }).then(() => undefined), `Heartbeat recorded for ${node.code}.`)}>
                            Heartbeat
                          </Button>
                        ) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            )}
          </Card>

          <Card>
            <h2>ZPL label templates & safe render</h2>
            <div className="platform-inline-actions" style={{ marginBottom: 12 }}>
              <TextInput aria-label="Preview patient name" placeholder="Patient name" value={zplPatientName} onChange={(e) => setZplPatientName(e.target.value)} />
              <TextInput aria-label="Preview UHID" placeholder="UHID" value={zplUhid} onChange={(e) => setZplUhid(e.target.value)} />
            </div>
            {zplTemplates.length === 0 ? (
              <EmptyState title="No ZPL templates" description="Create a ZPL label template for wristbands, specimen barcodes, or pharmacy labels." />
            ) : (
              <DataTable>
                <thead><tr><th>Code</th><th>Name</th><th>Kind</th><th>Actions</th></tr></thead>
                <tbody>
                  {zplTemplates.map((tpl) => (
                    <tr key={tpl.id}>
                      <td><strong>{tpl.code}</strong></td>
                      <td>{tpl.name}</td>
                      <td>{tpl.kind}</td>
                      <td>
                        {canEdgeWrite ? (
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() =>
                              void renderZplTemplate(tpl.id, { patient_name: zplPatientName, uhid: zplUhid })
                                .then((res) => { setZplPreview(res.zpl); setNotice("ZPL rendered safely."); })
                                .catch((err) => setError(err instanceof Error ? err.message : "Render failed."))
                            }
                          >
                            Render ZPL
                          </Button>
                        ) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            )}
            {zplPreview && <pre className="platform-pre" style={{ marginTop: 12 }}>{zplPreview}</pre>}
          </Card>

          <div className="platform-grid">
            <Card>
              <div className="platform-inline-actions" style={{ justifyContent: "space-between", marginBottom: 12 }}>
                <h2 style={{ margin: 0 }}>Downtime snapshots</h2>
                {canEdgeWrite && (
                  <Button type="button" onClick={() => void runAction(() => exportDowntimeSnapshot().then(() => undefined), "Signed downtime snapshot exported.")}>
                    Export downtime pack
                  </Button>
                )}
              </div>
              {snapshots.length === 0 ? (
                <EmptyState title="No snapshots exported" description="Export an encrypted/signed downtime pack with active IPD census, allergies, and MAR orders." />
              ) : (
                <DataTable>
                  <thead><tr><th>Generated</th><th>IPD census</th><th>Allergies</th><th>MAR orders</th></tr></thead>
                  <tbody>
                    {snapshots.map((snap) => (
                      <tr key={snap.id}>
                        <td>{new Date(snap.created_at).toLocaleString()}</td>
                        <td>{snap.summary.active_admissions}</td>
                        <td>{snap.summary.allergies}</td>
                        <td>{snap.summary.active_mar_orders}</td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              )}
            </Card>

            <Card>
              <h2>Analyzer store-and-forward queue</h2>
              {edgeQueue.length === 0 ? (
                <EmptyState title="Queue is empty" description="Analyzer batches forwarded by edge nodes appear here." />
              ) : (
                <DataTable>
                  <thead><tr><th>Node</th><th>Batch ID</th><th>Source</th><th>Status</th></tr></thead>
                  <tbody>
                    {edgeQueue.map((item) => (
                      <tr key={item.id}>
                        <td>{item.node_code}</td>
                        <td>{item.client_batch_id}</td>
                        <td>{item.source_type}</td>
                        <td><Badge tone={item.status === "ingested" ? "success" : "warning"}>{item.status}</Badge></td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              )}
            </Card>
          </div>

          <Card>
            <h2>Downtime back-entry reconciliation</h2>
            {backEntries.length === 0 ? (
              <EmptyState title="No downtime back-entries" description="Offline vitals, clinical notes, or triage entries uploaded on reconnect wait here for review." />
            ) : (
              <DataTable>
                <thead>
                  <tr><th>Patient</th><th>Kind</th><th>Recorded</th><th>Conflict</th><th>Status</th><th>Review</th></tr>
                </thead>
                <tbody>
                  {backEntries.map((entry) => (
                    <tr key={entry.id}>
                      <td><strong>{entry.patient_name}</strong><br /><small>{entry.patient_uhid}</small></td>
                      <td>{entry.entry_kind}</td>
                      <td>{new Date(entry.recorded_at).toLocaleString()}</td>
                      <td>{entry.conflict_detected ? <Badge tone="warning">{entry.conflict_detail || "Conflict"}</Badge> : "None"}</td>
                      <td><Badge tone={entry.status === "committed" ? "success" : entry.status === "rejected" ? "warning" : "info"}>{entry.status}</Badge></td>
                      <td>
                        {canEdgeReconcile && entry.status === "pending_review" ? (
                          <div className="platform-inline-actions">
                            <TextInput
                              aria-label={`Review note for ${entry.client_entry_id}`}
                              placeholder="Review note"
                              value={entryNotes[entry.id] ?? ""}
                              onChange={(e) => setEntryNotes({ ...entryNotes, [entry.id]: e.target.value })}
                            />
                            <Button
                              type="button"
                              onClick={() => {
                                const msg = missingReviewNote("commit", entry.conflict_detected, entryNotes[entry.id] ?? "");
                                if (msg) { setError(msg); return; }
                                void runAction(
                                  () => reviewDowntimeBackEntry(entry.id, { decision: "commit", review_note: entryNotes[entry.id] ?? "" }).then(() => undefined),
                                  "Downtime back-entry committed."
                                );
                              }}
                            >
                              Commit
                            </Button>
                            <Button
                              type="button"
                              variant="danger"
                              onClick={() => {
                                const msg = missingReviewNote("reject", entry.conflict_detected, entryNotes[entry.id] ?? "");
                                if (msg) { setError(msg); return; }
                                void runAction(
                                  () => reviewDowntimeBackEntry(entry.id, { decision: "reject", review_note: entryNotes[entry.id] ?? "" }).then(() => undefined),
                                  "Downtime back-entry rejected."
                                );
                              }}
                            >
                              Reject
                            </Button>
                          </div>
                        ) : (entry.committed_record_ref || entry.review_note || "—")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            )}
          </Card>
        </div>
      )}

      {!loading && activeTab === "fhir" && (
        <div className="page-stack">
          <Card>
            <h2>FHIR R4 endpoint explorer</h2>
            <div className="platform-inline-actions">
              <SelectInput aria-label="FHIR resource type" value={fhirResource} onChange={(e) => setFhirResource(e.target.value)}>
                {FHIR_RESOURCE_TYPES.map((rt) => (
                  <option key={rt} value={rt}>{rt}</option>
                ))}
              </SelectInput>
              <TextInput
                aria-label="FHIR search query"
                placeholder="Optional query e.g. patient=<uuid>"
                value={fhirQuery}
                onChange={(e) => setFhirQuery(e.target.value)}
              />
              <Button
                type="button"
                onClick={() =>
                  void searchFhirResource(fhirResource, fhirQuery)
                    .then((res) => { setFhirResult(res); setError(null); })
                    .catch((err) => setError(err instanceof Error ? err.message : "FHIR search failed."))
                }
              >
                Search {fhirResource}
              </Button>
              <Button
                type="button"
                variant="secondary"
                onClick={() =>
                  void fetchFhirMetadata()
                    .then((res) => { setFhirResult(res); setError(null); })
                    .catch((err) => setError(err instanceof Error ? err.message : "Metadata failed."))
                }
              >
                CapabilityStatement
              </Button>
            </div>
          </Card>

          <Card>
            <h2>FHIR R4 payload {fhirResult?.resourceType === "Bundle" ? `(total: ${fhirResult.total ?? bundleItems.length})` : ""}</h2>
            {!fhirResult ? (
              <EmptyState title="No FHIR response loaded" description="Select a resource type or view the CapabilityStatement." />
            ) : (
              <pre className="platform-pre">{JSON.stringify(fhirResult, null, 2)}</pre>
            )}
          </Card>
        </div>
      )}

      {!loading && activeTab === "ai_pilots" && (
        <div className="page-stack">
          <div className="platform-grid">
            <Card>
              <h2>Facility AI governance</h2>
              {aiConfig && (
                <div className="platform-form">
                  <p>
                    Status: <Badge tone={aiConfig.pilots_enabled ? "success" : "neutral"}>{aiConfig.pilots_enabled ? "Opted in" : "Disabled"}</Badge>{" "}
                    <small>Adapter: {aiConfig.adapter_version}</small>
                  </p>
                  <p>Enabled pilots: {aiConfig.enabled_pilots.length ? aiConfig.enabled_pilots.map((p) => AI_PILOT_LABELS[p]).join(", ") : "None"}</p>
                  {canAiConfigure && (
                    <div className="platform-inline-actions">
                      <Button
                        type="button"
                        onClick={() =>
                          void runAction(
                            () =>
                              updateAiConfig({
                                pilots_enabled: !aiConfig.pilots_enabled,
                                enabled_pilots: aiConfig.enabled_pilots.length
                                  ? aiConfig.enabled_pilots
                                  : ["consultation_note", "icd_coding", "claim_scrub", "demand_forecast"],
                                adapter_version: aiConfig.adapter_version,
                                forecast_window_days: aiConfig.forecast_window_days,
                                forecast_horizon_days: aiConfig.forecast_horizon_days,
                              }).then(() => undefined),
                            `Facility AI pilots ${!aiConfig.pilots_enabled ? "enabled" : "disabled"}.`
                          )
                        }
                      >
                        {aiConfig.pilots_enabled ? "Disable facility AI pilots" : "Opt in to all 4 pilots"}
                      </Button>
                    </div>
                  )}
                </div>
              )}
            </Card>

            {canAiConsent && (
              <Card>
                <h2>Per-patient AI consent</h2>
                <form
                  className="platform-form"
                  onSubmit={(e: FormEvent) => {
                    e.preventDefault();
                    void runAction(
                      () => setPatientAiConsent(consentForm).then(() => setConsentForm({ patient_id: "", is_granted: true, note: "" })),
                      "Patient AI consent updated."
                    );
                  }}
                >
                  <label>Patient UUID<TextInput value={consentForm.patient_id} onChange={(e) => setConsentForm({ ...consentForm, patient_id: e.target.value })} required /></label>
                  <label>
                    Consent decision
                    <SelectInput value={consentForm.is_granted ? "grant" : "withdraw"} onChange={(e) => setConsentForm({ ...consentForm, is_granted: e.target.value === "grant" })}>
                      <option value="grant">Grant opt-in consent</option>
                      <option value="withdraw">Withdraw consent</option>
                    </SelectInput>
                  </label>
                  <label>Note<TextInput value={consentForm.note} onChange={(e) => setConsentForm({ ...consentForm, note: e.target.value })} /></label>
                  <Button type="submit">Save consent</Button>
                </form>
              </Card>
            )}

            {canAiWrite && (
              <Card>
                <h2>Generate AI pilot draft</h2>
                <form
                  className="platform-form"
                  onSubmit={(e: FormEvent) => {
                    e.preventDefault();
                    void runAction(
                      () =>
                        generateAiDraft({
                          pilot_type: draftForm.pilot_type,
                          ...(draftForm.encounter_id ? { encounter_id: Number(draftForm.encounter_id) } : {}),
                          ...(draftForm.invoice_id ? { invoice_id: draftForm.invoice_id } : {}),
                          ...(draftForm.complaint ? { complaint: draftForm.complaint } : {}),
                          ...(draftForm.query_text ? { query_text: draftForm.query_text } : {}),
                        }).then(() => undefined),
                      "AI draft generated for human review."
                    );
                  }}
                >
                  <label>
                    Pilot
                    <SelectInput value={draftForm.pilot_type} onChange={(e) => setDraftForm({ ...draftForm, pilot_type: e.target.value as AiPilotType })}>
                      <option value="demand_forecast">Pharmacy/reagent demand forecast</option>
                      <option value="consultation_note">Consultation SOAP draft</option>
                      <option value="icd_coding">ICD coding suggestion</option>
                      <option value="claim_scrub">Claim-scrubbing pre-check</option>
                    </SelectInput>
                  </label>
                  {(draftForm.pilot_type === "consultation_note" || draftForm.pilot_type === "icd_coding") && (
                    <label>Encounter ID<TextInput value={draftForm.encounter_id} onChange={(e) => setDraftForm({ ...draftForm, encounter_id: e.target.value })} required /></label>
                  )}
                  {draftForm.pilot_type === "consultation_note" && (
                    <label>Complaint / summary<TextInput value={draftForm.complaint} onChange={(e) => setDraftForm({ ...draftForm, complaint: e.target.value })} /></label>
                  )}
                  {draftForm.pilot_type === "icd_coding" && (
                    <label>Clinical text query<TextInput value={draftForm.query_text} onChange={(e) => setDraftForm({ ...draftForm, query_text: e.target.value })} /></label>
                  )}
                  {draftForm.pilot_type === "claim_scrub" && (
                    <label>Invoice UUID<TextInput value={draftForm.invoice_id} onChange={(e) => setDraftForm({ ...draftForm, invoice_id: e.target.value })} required /></label>
                  )}
                  <Button type="submit">Generate draft</Button>
                </form>
              </Card>
            )}
          </div>

          <Card>
            <h2>Human-in-the-loop AI suggestions</h2>
            {aiSuggestions.length === 0 ? (
              <EmptyState title="No AI suggestions yet" description="Generated clinical, coding, claim, and demand forecast drafts appear here for sign-off." />
            ) : (
              <DataTable>
                <thead>
                  <tr><th>Pilot</th><th>Patient</th><th>Status</th><th>Output summary</th><th>Review</th></tr>
                </thead>
                <tbody>
                  {aiSuggestions.map((s) => (
                    <tr key={s.id}>
                      <td><strong>{AI_PILOT_LABELS[s.pilot_type]}</strong><br /><small>{s.adapter_version}</small></td>
                      <td>{s.patient_name ? `${s.patient_name} (${s.patient_uhid})` : "Facility-wide"}</td>
                      <td><Badge tone={aiStatusTone(s.status)}>{s.status}</Badge></td>
                      <td><pre className="platform-pre">{JSON.stringify(s.suggested_payload, null, 2)}</pre></td>
                      <td>
                        {canAiReview && s.status === "pending_review" ? (
                          <div className="platform-form">
                            <TextInput
                              aria-label={`Decision note for ${s.id}`}
                              placeholder="Review / rejection note"
                              value={aiReviewNotes[s.id] ?? ""}
                              onChange={(e) => setAiReviewNotes({ ...aiReviewNotes, [s.id]: e.target.value })}
                            />
                            <div className="platform-inline-actions">
                              <Button
                                type="button"
                                onClick={() =>
                                  void runAction(
                                    () => reviewAiSuggestion(s.id, { decision: "accepted", decision_note: aiReviewNotes[s.id] ?? "" }).then(() => undefined),
                                    "Suggestion accepted."
                                  )
                                }
                              >
                                Accept
                              </Button>
                              <Button
                                type="button"
                                variant="danger"
                                onClick={() => {
                                  const note = (aiReviewNotes[s.id] ?? "").trim();
                                  if (!note) { setError("Provide a decision note when rejecting a suggestion."); return; }
                                  void runAction(
                                    () => reviewAiSuggestion(s.id, { decision: "rejected", decision_note: note }).then(() => undefined),
                                    "Suggestion rejected."
                                  );
                                }}
                              >
                                Reject
                              </Button>
                            </div>
                          </div>
                        ) : (s.decision_note || "—")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            )}
          </Card>

          <div className="platform-grid">
            <Card>
              <h2>Patient AI consents</h2>
              {aiConsents.length === 0 ? (
                <EmptyState title="No patient consents recorded" description="Patient-scoped pilots require explicit opt-in consent." />
              ) : (
                <DataTable>
                  <thead><tr><th>Patient</th><th>Status</th><th>Note</th></tr></thead>
                  <tbody>
                    {aiConsents.map((c) => (
                      <tr key={c.id}>
                        <td>{c.patient_name} ({c.patient_uhid})</td>
                        <td><Badge tone={c.is_granted ? "success" : "warning"}>{c.is_granted ? "Granted" : "Withdrawn"}</Badge></td>
                        <td>{c.note || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              )}
            </Card>

            <Card>
              <h2>Immutable AI audit log</h2>
              {aiAuditLogs.length === 0 ? (
                <EmptyState title="No AI audit records" description="Every generation, consent check, and human decision is logged here." />
              ) : (
                <DataTable>
                  <thead><tr><th>Category</th><th>Decision</th><th>Consent</th><th>Actor</th><th>Time</th></tr></thead>
                  <tbody>
                    {aiAuditLogs.map((log) => (
                      <tr key={log.id}>
                        <td>{log.prompt_category}</td>
                        <td>{log.human_decision}</td>
                        <td>{log.consent_checked ? (log.consent_granted ? "Granted" : "Missing") : "N/A"}</td>
                        <td>{log.actor_username || "—"}</td>
                        <td>{new Date(log.created_at).toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              )}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
