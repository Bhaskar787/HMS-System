import { api } from "../../shared/api/client";

const reports = <T>(path: string, method = "GET", body?: unknown) =>
  api<T>(`/api/v1/reports/${path}`, {
    method,
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });

const query = (params: Record<string, string>) => {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
  return qs ? `?${qs}` : "";
};

export type CensusReport = {
  date_from: string;
  date_to: string;
  opd_visits: number;
  er_visits: number;
  er_currently_open: number;
  ipd_admissions: number;
  ipd_discharges: number;
  ipd_discharges_by_kind: Record<string, number>;
  ipd_deaths: number;
  ipd_current_admitted: number;
  beds_occupied: number;
  beds_total_active: number;
  ot_operations: number;
  ot_completed: number;
  icu_units_active: number;
  icu_current_patients: number;
};

export type CollectionsReport = {
  date_from: string;
  date_to: string;
  by_method: { method: string; received: string; returned: string; net: string }[];
  totals: { payments: string; deposits: string; refunds: string; deposit_balance_held: string };
  shift_summary: { open_count: number; closed_count: number; total_variance: string };
  shifts: {
    id: string;
    number: string;
    counter: string;
    cashier_name: string;
    status: string;
    opened_at: string;
    closed_at: string | null;
    opening_cash: string;
    expected_cash: string | null;
    counted_cash: string | null;
    variance: string | null;
    variance_reason: string;
    handed_to_name: string | null;
    handover_accepted: boolean;
  }[];
  refunds: { status: string; count: number; amount: string }[];
  deposits: { kind: string; count: number; amount: string }[];
};

export type UnbilledItem = {
  id: string;
  patient_id: string;
  patient_uhid: string;
  patient_name: string;
  service_code: string;
  description: string;
  source_module: string;
  quantity: string;
  unit_price: string | null;
  estimated_total: string;
  is_unpriced: boolean;
  price_problem: string;
  after_discharge_or_closure: boolean;
  occurred_at: string;
  age_hours: number;
};

export type UnbilledReport = {
  older_than_hours: number;
  summary: { total_pending: number; unpriced_count: number; after_discharge_or_closure_count: number };
  items: UnbilledItem[];
};

export type DiagnosticsReport = {
  summary: { pending_lab_count: number; pending_critical_count: number; pending_microbiology_count: number };
  pending_lab: {
    ordered_test_id: string;
    accession: string;
    patient_uhid: string;
    patient_name: string;
    test_name: string;
    priority: string;
    order_status: string;
    requested_at: string;
  }[];
  critical_notifications: {
    id: string;
    accession: string;
    patient_uhid: string;
    patient_name: string;
    status: string;
    created_at: string;
  }[];
  microbiology_backlog: {
    id: string;
    kind: string;
    stage: string;
    accession: string;
    patient_name: string;
    result_state: string;
    created_at: string;
  }[];
};

export type StockBatchAlert = {
  store_code: string;
  sku: string;
  item_name: string;
  batch_no: string;
  expiry_date: string | null;
  qty_on_hand: string;
  issue_unit: string;
};

export type StockAlertsReport = {
  summary: {
    expired_count: number;
    expiring_30_count: number;
    expiring_60_count: number;
    expiring_90_count: number;
    below_reorder_count: number;
  };
  expiry_buckets: {
    expired: StockBatchAlert[];
    days_0_30: StockBatchAlert[];
    days_31_60: StockBatchAlert[];
    days_61_90: StockBatchAlert[];
  };
  reorder_alerts: {
    item_id: string;
    sku: string;
    name: string;
    qty_on_hand: string;
    reorder_level: string;
    min_level: string;
  }[];
};

export type Dhis2Config = {
  id: string;
  org_unit_code: string;
  org_unit_name: string;
  data_set_code: string;
  is_active: boolean;
  updated_at: string;
};

export type HmisConfigEnvelope = {
  configured: boolean;
  config: Dhis2Config | null;
  available_metrics: { key: string; label: string }[];
};

export type HmisMapping = {
  id: string;
  indicator_key: string;
  data_element_code: string;
  category_option_combo: string;
  display_name: string;
  is_active: boolean;
  updated_at: string;
};

export type HmisExport = {
  id: string;
  export_number: string;
  fiscal_year: string;
  period: string;
  period_start: string;
  period_end: string;
  org_unit_code: string;
  data_set_code: string;
  counts_json: Record<string, number>;
  payload_json: {
    dataSet: string | null;
    completeDate: string;
    period: string;
    orgUnit: string;
    dataValues: { dataElement: string; categoryOptionCombo?: string; value: number }[];
  };
  created_at: string;
  recorded_by_name: string;
};

export const fetchCensus = (date_from: string, date_to: string) =>
  reports<CensusReport>(`census/${query({ date_from, date_to })}`);

export const fetchCollections = (date_from: string, date_to: string) =>
  reports<CollectionsReport>(`collections/${query({ date_from, date_to })}`);

export const fetchUnbilled = (older_than_hours = "0") =>
  reports<UnbilledReport>(`unbilled/${query({ older_than_hours })}`);

export const fetchDiagnostics = (date_from = "", date_to = "") =>
  reports<DiagnosticsReport>(`diagnostics/${query({ date_from, date_to })}`);

export const fetchStockAlerts = () => reports<StockAlertsReport>("stock-alerts/");

export const fetchHmisConfig = () => reports<HmisConfigEnvelope>("hmis/config/");
export const saveHmisConfig = (body: { org_unit_code: string; org_unit_name: string; data_set_code: string; is_active: boolean }) =>
  reports<HmisConfigEnvelope>("hmis/config/", "PUT", body);

export const fetchHmisMappings = () => reports<HmisMapping[]>("hmis/mappings/");
export const saveHmisMapping = (body: { indicator_key: string; data_element_code: string; category_option_combo: string; display_name: string }) =>
  reports<HmisMapping>("hmis/mappings/", "POST", body);

export const fetchHmisExports = () => reports<HmisExport[]>("hmis/exports/");
export const generateHmisExport = (body: { period: string; period_start: string; period_end: string }) =>
  reports<HmisExport>("hmis/exports/", "POST", body);

export type BuilderColumn = { key: string; label: string; type: string };
export type BuilderSource = { key: string; label: string; columns: BuilderColumn[] };
export type CustomReportResult = {
  data_source: string;
  label: string;
  columns: BuilderColumn[];
  rows: Record<string, unknown>[];
  total_rows: number;
};
export type SavedReportTemplate = {
  id: string;
  name: string;
  data_source: string;
  columns: string[];
  filters: Record<string, string>;
  sort_by: string;
  sort_dir: "asc" | "desc";
  is_shared: boolean;
  created_at: string;
};
export type ReportDigestSchedule = {
  id: string;
  name: string;
  template_id: string | null;
  report_key: string;
  frequency: "daily" | "weekly" | "monthly";
  send_hour_nepal: number;
  recipients: string[];
  is_active: boolean;
  last_sent_at: string | null;
  created_at: string;
};
export type ReportDigestRun = {
  id: string;
  schedule_id: string;
  schedule_name: string;
  status: string;
  recipient_count: number;
  subject: string;
  body_preview: string;
  error_message: string;
  created_at: string;
};

export const fetchBuilderCatalog = () => reports<{ sources: BuilderSource[] }>("custom-builder/catalog/");
export const runCustomReport = (body: { data_source: string; columns: string[]; filters?: Record<string, string>; sort_by?: string; sort_dir?: "asc" | "desc" }) =>
  reports<CustomReportResult>("custom-builder/run/", "POST", body);
export const fetchReportTemplates = () => reports<SavedReportTemplate[]>("custom-builder/templates/");
export const saveReportTemplate = (body: { name: string; data_source: string; columns: string[]; filters?: Record<string, string>; sort_by?: string; sort_dir?: "asc" | "desc"; is_shared?: boolean }) =>
  reports<SavedReportTemplate>("custom-builder/templates/", "POST", body);
export const deleteReportTemplate = (id: string) => reports<void>(`custom-builder/templates/${id}/`, "DELETE");

export const fetchReportDigests = () => reports<ReportDigestSchedule[]>("digests/");
export const createReportDigest = (body: { name: string; template_id?: string | null; report_key?: string; frequency: "daily" | "weekly" | "monthly"; send_hour_nepal: number; recipients: string[]; is_active?: boolean }) =>
  reports<ReportDigestSchedule>("digests/", "POST", body);
export const toggleReportDigest = (id: string, is_active: boolean) =>
  reports<ReportDigestSchedule>(`digests/${id}/`, "PATCH", { is_active });
export const sendReportDigestNow = (id: string) => reports<ReportDigestRun>(`digests/${id}/send-now/`, "POST", {});
export const fetchDigestRuns = () => reports<ReportDigestRun[]>("digests/runs/");
