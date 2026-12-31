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

export type ModalityRecord = {
  id: string;
  code: string;
  name: string;
  modality_type: string;
  ae_title: string;
  room: string;
  department_id: number | null;
  is_active: boolean;
};

export type ReportTemplateRecord = {
  id: string;
  code: string;
  name: string;
  modality_type: string;
  sections: string[];
  body_template: string;
  is_active: boolean;
};

export type ImagingProcedureRecord = {
  id: string;
  code: string;
  name: string;
  modality_id: string;
  modality_code: string;
  modality_name: string;
  modality_type: string;
  requires_contrast: boolean;
  prep_notes: string;
  default_template_id: string | null;
  service_code: string;
  is_active: boolean;
};

export type DoseLogRecord = {
  id: string;
  modality_code: string;
  kvp: string | null;
  mas: string | null;
  ctdi_vol: string | null;
  dlp: string | null;
  dap: string | null;
  notes: string;
  recorded_by_username: string;
  recorded_at: string;
};

export type ReportVersionRecord = {
  id: string;
  version_number: number;
  template_id: string | null;
  findings: string;
  impression: string;
  structured_data: Record<string, unknown>;
  is_critical_finding: boolean;
  critical_communicated_to: string;
  created_by_username: string | null;
  created_at: string;
};

export type AddendumRecord = {
  id: string;
  addendum_number: number;
  reason: string;
  text: string;
  signed_by_username: string;
  signed_at: string;
};

export type ImagingReportRecord = {
  id: string;
  status: "draft" | "authorised";
  current_version: number;
  drafted_by_username: string | null;
  authorised_by_username: string | null;
  authorised_at: string | null;
  versions: ReportVersionRecord[];
  addenda: AddendumRecord[];
};

export type PacsStudyLinkRecord = {
  id: string;
  order_id: string;
  study_instance_uid: string;
  series_count: number;
  instance_count: number;
  notes: string;
  viewer_url: string;
  created_at: string;
};

export type ImagingOrderRecord = {
  id: string;
  accession_number: string;
  patient_id: string;
  patient_uhid: string;
  patient_name: string;
  encounter_id: number | null;
  admission_id: string | null;
  department_id: number | null;
  procedure_id: string;
  procedure_code: string;
  procedure_name: string;
  requires_contrast: boolean;
  modality_id: string;
  modality_code: string;
  modality_type: string;
  ordering_practitioner_name: string | null;
  priority: "routine" | "urgent" | "stat";
  clinical_indication: string;
  pregnancy_status: string;
  contrast_allergy_screen: string;
  contrast_notes: string;
  status: "ordered" | "scheduled" | "in_progress" | "completed" | "reported" | "authorised" | "cancelled";
  scheduled_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  cancelled_at: string | null;
  cancel_reason: string;
  created_at: string;
  report: ImagingReportRecord | null;
  dose_logs: DoseLogRecord[];
  pacs_links: PacsStudyLinkRecord[];
};

export type MwlItem = {
  order_id: string;
  AccessionNumber: string;
  PatientID: string;
  PatientName: string;
  PatientSex: string;
  PatientBirthDate: string;
  Modality: string;
  ScheduledStationAETitle: string;
  ScheduledProcedureStepStartDateTime: string;
  ScheduledProcedureStepDescription: string;
  RequestedProcedureID: string;
  Priority: string;
  OrderStatus: string;
};

export type PacsConfigRecord = {
  viewer_url_template: string;
  ae_title: string;
  dicomweb_base_url: string;
  is_active: boolean;
};

export const fetchModalities = () => api<ModalityRecord[]>("/api/v1/radiology/modalities/");
export const createModality = (body: Record<string, unknown>) =>
  postJson<ModalityRecord>("/api/v1/radiology/modalities/", body);
export const fetchProcedures = () => api<ImagingProcedureRecord[]>("/api/v1/radiology/procedures/");
export const createProcedure = (body: Record<string, unknown>) =>
  postJson<ImagingProcedureRecord>("/api/v1/radiology/procedures/", body);
export const fetchTemplates = () => api<ReportTemplateRecord[]>("/api/v1/radiology/templates/");
export const createTemplate = (body: Record<string, unknown>) =>
  postJson<ReportTemplateRecord>("/api/v1/radiology/templates/", body);

export const fetchImagingOrders = (statusFilter = "") =>
  api<ImagingOrderRecord[]>(`/api/v1/radiology/orders/${statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : ""}`);
export const placeImagingOrder = (body: Record<string, unknown>) =>
  postJson<ImagingOrderRecord>("/api/v1/radiology/orders/", body);
export const scheduleImagingOrder = (orderId: string, body: { scheduled_at: string; modality_id?: string | null }) =>
  postJson<ImagingOrderRecord>(`/api/v1/radiology/orders/${encodeURIComponent(orderId)}/schedule/`, body);
export const cancelImagingOrder = (orderId: string, reason: string) =>
  postJson<ImagingOrderRecord>(`/api/v1/radiology/orders/${encodeURIComponent(orderId)}/cancel/`, { reason });
export const updateMpps = (orderId: string, body: Record<string, unknown>) =>
  postJson<ImagingOrderRecord>(`/api/v1/radiology/orders/${encodeURIComponent(orderId)}/mpps/`, body);
export const logRadiationDose = (orderId: string, body: Record<string, unknown>) =>
  postJson<DoseLogRecord>(`/api/v1/radiology/orders/${encodeURIComponent(orderId)}/dose/`, body);
export const saveReportDraft = (orderId: string, body: Record<string, unknown>) =>
  putJson<ImagingOrderRecord>(`/api/v1/radiology/orders/${encodeURIComponent(orderId)}/report/`, body);
export const authoriseReport = (orderId: string) =>
  postJson<ImagingOrderRecord>(`/api/v1/radiology/orders/${encodeURIComponent(orderId)}/report/authorise/`);
export const addReportAddendum = (orderId: string, body: { reason: string; text: string }) =>
  postJson<ImagingOrderRecord>(`/api/v1/radiology/orders/${encodeURIComponent(orderId)}/report/addenda/`, body);
export const fetchMwl = (modalityCode = "") =>
  api<MwlItem[]>(`/api/v1/radiology/mwl/${modalityCode ? `?modality_code=${encodeURIComponent(modalityCode)}` : ""}`);

export const fetchPacsConfig = () => api<PacsConfigRecord>("/api/v1/pacs/config/");
export const savePacsConfig = (body: PacsConfigRecord) => putJson<PacsConfigRecord>("/api/v1/pacs/config/", body);
export const linkPacsStudy = (body: Record<string, unknown>) => postJson<PacsStudyLinkRecord>("/api/v1/pacs/studies/", body);
