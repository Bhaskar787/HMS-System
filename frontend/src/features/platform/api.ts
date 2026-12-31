import { api } from "../../shared/api/client";

function postJson<T>(path: string, body?: unknown): Promise<T> {
  return api<T>(path, {
    method: "POST",
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
}

function putJson<T>(path: string, body: unknown): Promise<T> {
  return api<T>(path, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

// ---------------------------------------------------------------- Outbox

export type EventDeliveryLogRecord = {
  id: string;
  subscription: string | null;
  subscription_name: string | null;
  attempt_no: number;
  outcome: "delivered" | "failed" | "dead_letter" | "skipped";
  response_code: number | null;
  signature_header: string;
  detail: string;
  created_at: string;
};

export type OutboxEventRecord = {
  id: string;
  event_id: string;
  event_type: string;
  schema_version: number;
  aggregate_type: string;
  aggregate_id: string;
  payload: Record<string, unknown>;
  status: "pending" | "delivered" | "failed" | "dead_letter";
  attempts: number;
  next_retry_at: string | null;
  last_error: string;
  delivered_at: string | null;
  created_at: string;
  delivery_logs: EventDeliveryLogRecord[];
};

export type WebhookSubscriptionRecord = {
  id: string;
  name: string;
  target_url: string;
  event_types: string[];
  signing_key_ref: string;
  delivery_mode: "dry_run" | "webhook";
  max_attempts: number;
  is_active: boolean;
  created_at: string;
};

export type OutboxRelaySummary = {
  processed: number;
  delivered: number;
  failed: number;
  dead_letter: number;
  skipped: number;
};

export const fetchOutboxEvents = (statusFilter = "", eventType = "") => {
  const params = new URLSearchParams();
  if (statusFilter) params.set("status", statusFilter);
  if (eventType) params.set("event_type", eventType);
  const query = params.toString();
  return api<OutboxEventRecord[]>(`/api/v1/outbox/events/${query ? `?${query}` : ""}`);
};

export const fetchWebhookSubscriptions = () =>
  api<WebhookSubscriptionRecord[]>("/api/v1/outbox/subscriptions/");

export const createWebhookSubscription = (body: {
  name: string;
  target_url: string;
  event_types: string[];
  signing_secret?: string;
  signing_key_ref?: string;
  delivery_mode: "dry_run" | "webhook";
  max_attempts?: number;
}) => postJson<WebhookSubscriptionRecord>("/api/v1/outbox/subscriptions/", body);

export const relayOutboxNow = (limit = 50) =>
  postJson<OutboxRelaySummary>("/api/v1/outbox/relay/", { limit });

export const replayOutboxEvent = (eventId: string) =>
  postJson<{ requeued: boolean; event: OutboxEventRecord }>(`/api/v1/outbox/events/${eventId}/replay/`);

// ---------------------------------------------------------------- Edge & Downtime

export type EdgeNodeRecord = {
  id: string;
  code: string;
  name: string;
  key_fingerprint: string;
  status: "active" | "suspended";
  last_heartbeat_at: string | null;
  software_version: string;
  capabilities: string[];
  created_at: string;
};

export type ZplTemplateRecord = {
  id: string;
  code: string;
  name: string;
  kind: "wristband" | "specimen_barcode" | "pharmacy_label";
  template_body: string;
  is_active: boolean;
  created_at: string;
};

export type EdgeQueueItemRecord = {
  id: string;
  edge_node: string;
  node_code: string;
  client_batch_id: string;
  payload_hash: string;
  source_type: string;
  payload: Record<string, unknown>;
  status: "queued" | "ingested" | "duplicate" | "rejected";
  error_detail: string;
  ingested_at: string | null;
  created_at: string;
};

export type DowntimeSnapshotRecord = {
  id: string;
  edge_node: string | null;
  node_code: string | null;
  snapshot_hash: string;
  signature_metadata: Record<string, unknown>;
  summary: {
    active_admissions: number;
    allergies: number;
    active_mar_orders: number;
    generated_at: string;
  };
  payload: Record<string, unknown>;
  created_at: string;
};

export type DowntimeBackEntryRecord = {
  id: string;
  edge_node: string | null;
  client_entry_id: string;
  patient: string;
  patient_uhid: string;
  patient_name: string;
  encounter: number | null;
  entry_kind: "vitals" | "note" | "triage";
  recorded_at: string;
  payload: Record<string, unknown>;
  status: "pending_review" | "committed" | "rejected";
  conflict_detected: boolean;
  conflict_detail: string;
  reviewed_by: number | null;
  reviewed_at: string | null;
  review_note: string;
  committed_record_ref: string;
  created_at: string;
};

export const fetchEdgeNodes = () => api<EdgeNodeRecord[]>("/api/v1/edge/nodes/");
export const registerEdgeNode = (body: {
  code: string;
  name: string;
  key_material: string;
  software_version?: string;
  capabilities?: string[];
}) => postJson<EdgeNodeRecord>("/api/v1/edge/nodes/", body);

export const sendEdgeHeartbeat = (body: { node_code: string; software_version?: string }) =>
  postJson<EdgeNodeRecord>("/api/v1/edge/heartbeat/", body);

export const fetchZplTemplates = () => api<ZplTemplateRecord[]>("/api/v1/edge/zpl-templates/");
export const createZplTemplate = (body: {
  code: string;
  name: string;
  kind: "wristband" | "specimen_barcode" | "pharmacy_label";
  template_body: string;
}) => postJson<ZplTemplateRecord>("/api/v1/edge/zpl-templates/", body);

export const renderZplTemplate = (templateId: string, context: Record<string, string>) =>
  postJson<{ template_id: string; code: string; kind: string; zpl: string; sanitized_keys: string[] }>(
    `/api/v1/edge/zpl-templates/${templateId}/render/`,
    { context }
  );

export const fetchEdgeQueue = () => api<EdgeQueueItemRecord[]>("/api/v1/edge/queue/");
export const fetchDowntimeSnapshots = () => api<DowntimeSnapshotRecord[]>("/api/v1/edge/downtime/snapshots/");
export const exportDowntimeSnapshot = (nodeCode = "") =>
  postJson<DowntimeSnapshotRecord>("/api/v1/edge/downtime/snapshots/", { node_code: nodeCode });

export const fetchDowntimeBackEntries = () => api<DowntimeBackEntryRecord[]>("/api/v1/edge/downtime/back-entries/");
export const reviewDowntimeBackEntry = (
  entryId: string,
  body: { decision: "commit" | "reject"; review_note: string }
) => postJson<DowntimeBackEntryRecord>(`/api/v1/edge/downtime/back-entries/${entryId}/review/`, body);

// ---------------------------------------------------------------- FHIR R4

export type FhirBundleResponse = {
  resourceType: "Bundle" | "CapabilityStatement" | "OperationOutcome";
  total?: number;
  entry?: { fullUrl?: string; resource: Record<string, unknown> }[];
  [key: string]: unknown;
};

export const fetchFhirMetadata = () => api<FhirBundleResponse>("/api/v1/fhir/r4/metadata");
export const searchFhirResource = (resourceType: string, queryString = "") => {
  const clean = queryString.trim().replace(/^\?/, "");
  return api<FhirBundleResponse>(`/api/v1/fhir/r4/${encodeURIComponent(resourceType)}/${clean ? `?${clean}` : ""}`);
};

// ---------------------------------------------------------------- Governed AI Pilots

export type AiPilotType = "consultation_note" | "icd_coding" | "claim_scrub" | "demand_forecast";

export type AiFacilityConfigRecord = {
  id: string | null;
  pilots_enabled: boolean;
  enabled_pilots: AiPilotType[];
  adapter_version: string;
  forecast_window_days: number;
  forecast_horizon_days: number;
  updated_at: string | null;
};

export type AiConsentRecord = {
  id: string;
  patient: string;
  patient_uhid: string;
  patient_name: string;
  is_granted: boolean;
  granted_at: string | null;
  withdrawn_at: string | null;
  note: string;
  updated_at: string;
};

export type AiSuggestionRecord = {
  id: string;
  pilot_type: AiPilotType;
  patient: string | null;
  patient_uhid: string | null;
  patient_name: string | null;
  encounter: number | null;
  invoice: string | null;
  status: "pending_review" | "accepted" | "edited_and_accepted" | "rejected";
  adapter_version: string;
  requires_human_signoff: boolean;
  suggested_payload: Record<string, unknown>;
  edited_payload: Record<string, unknown> | null;
  decision_note: string;
  reviewed_by: number | null;
  reviewed_at: string | null;
  created_at: string;
};

export type AiAuditLogRecord = {
  id: string;
  suggestion: string | null;
  patient: string | null;
  actor: number | null;
  actor_username: string | null;
  model_version: string;
  prompt_category: string;
  consent_checked: boolean;
  consent_granted: boolean;
  human_decision: string;
  metadata: Record<string, unknown>;
  created_at: string;
};

export const fetchAiConfig = () => api<AiFacilityConfigRecord>("/api/v1/ai/config/");
export const updateAiConfig = (body: {
  pilots_enabled: boolean;
  enabled_pilots: AiPilotType[];
  adapter_version: string;
  forecast_window_days: number;
  forecast_horizon_days: number;
}) => putJson<AiFacilityConfigRecord>("/api/v1/ai/config/", body);

export const fetchAiConsents = () => api<AiConsentRecord[]>("/api/v1/ai/consents/");
export const setPatientAiConsent = (body: { patient_id: string; is_granted: boolean; note?: string }) =>
  postJson<AiConsentRecord>("/api/v1/ai/consents/", body);

export const fetchAiSuggestions = () => api<AiSuggestionRecord[]>("/api/v1/ai/suggestions/");
export const generateAiDraft = (body: {
  pilot_type: AiPilotType;
  encounter_id?: number;
  invoice_id?: string;
  complaint?: string;
  query_text?: string;
}) => postJson<AiSuggestionRecord>("/api/v1/ai/suggestions/", body);

export const reviewAiSuggestion = (
  suggestionId: string,
  body: {
    decision: "accepted" | "edited_and_accepted" | "rejected";
    edited_payload?: Record<string, unknown>;
    decision_note?: string;
  }
) => postJson<AiSuggestionRecord>(`/api/v1/ai/suggestions/${suggestionId}/review/`, body);

export const fetchAiAuditLogs = () => api<AiAuditLogRecord[]>("/api/v1/ai/audit-logs/");
