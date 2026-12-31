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

// --- CSSD ---
export type SteriliserMachine = { id: string; code: string; name: string; machine_type: string; is_active: boolean };
export type InstrumentTray = {
  id: string; code: string; name: string; department_id: number | null; department_name: string;
  item_summary: string; status: string; current_cycle_id: string | null; current_cycle_load: string; is_active: boolean;
};
export type SterilisationCycle = {
  id: string; load_number: string; machine_id: string; machine_code: string; machine_name: string;
  started_at: string; completed_at: string | null; temperature_c: string | null; pressure_kpa: string | null;
  bi_result: string; ci_result: string; status: string; notes: string;
  trays: { tray_id: string; tray_code: string; tray_name: string }[];
};
export type TrayIssue = {
  id: string; issue_number: string; tray_id: string; tray_code: string; tray_name: string;
  cycle_id: string; load_number: string; operation_id: string | null; operation_number: string;
  admission_id: string | null; patient_id: string | null; patient_uhid: string; patient_name: string;
  destination_label: string; issued_to_name: string; issued_at: string; returned_at: string | null;
  decontaminated_at: string | null; decontamination_notes: string; status: string;
};

export const fetchCssdMachines = () => api<SteriliserMachine[]>("/api/v1/support/cssd/machines/");
export const createCssdMachine = (body: { code: string; name: string; machine_type: string }) =>
  postJson<SteriliserMachine>("/api/v1/support/cssd/machines/", body);
export const fetchCssdTrays = () => api<InstrumentTray[]>("/api/v1/support/cssd/trays/");
export const createCssdTray = (body: { code: string; name: string; item_summary?: string }) =>
  postJson<InstrumentTray>("/api/v1/support/cssd/trays/", body);
export const fetchCssdCycles = () => api<SterilisationCycle[]>("/api/v1/support/cssd/cycles/");
export const startCssdCycle = (body: { machine_id: string; tray_ids: string[]; temperature_c?: string; pressure_kpa?: string; notes?: string }) =>
  postJson<SterilisationCycle>("/api/v1/support/cssd/cycles/", body);
export const completeCssdCycle = (cycleId: string, body: { bi_result: "pass" | "fail"; ci_result: "pass" | "fail"; notes?: string }) =>
  postJson<SterilisationCycle>(`/api/v1/support/cssd/cycles/${cycleId}/complete/`, body);
export const fetchCssdIssues = () => api<TrayIssue[]>("/api/v1/support/cssd/issues/");
export const issueCssdTray = (body: { tray_id: string; destination_label: string; issued_to_name?: string; operation_id?: string | null; admission_id?: string | null }) =>
  postJson<TrayIssue>("/api/v1/support/cssd/issues/", body);
export const returnCssdTray = (issueId: string, body: { decontamination_notes?: string; mark_decontaminated?: boolean }) =>
  postJson<TrayIssue>(`/api/v1/support/cssd/issues/${issueId}/return/`, body);

// --- Dietary ---
export type DietType = { id: string; code: string; name: string; description: string; is_npo: boolean; is_active: boolean };
export type DietOrder = {
  id: string; admission_id: string; admission_number: string; patient_id: string; patient_uhid: string; patient_name: string;
  diet_type_id: string; diet_type_code: string; diet_type_name: string; is_npo: boolean;
  allergies_note: string; meal_notes: string; status: string; ordered_at: string; stopped_at: string | null;
};
export type KitchenMealRow = {
  diet_order_id: string; admission_id: string; admission_number: string; patient_id: string; patient_uhid: string; patient_name: string;
  ward_id: string | null; ward_name: string; bed_code: string; diet_type_id: string; diet_type_code: string; diet_type_name: string;
  is_npo: boolean; allergies_note: string; meal_notes: string; meal_date: string; meal_slot: string;
  delivery_id: string | null; delivery_status: string; delivered_at: string | null; delivery_notes: string;
};

export const fetchDietTypes = () => api<DietType[]>("/api/v1/support/dietary/types/");
export const createDietType = (body: { code: string; name: string; description?: string; is_npo?: boolean }) =>
  postJson<DietType>("/api/v1/support/dietary/types/", body);
export const fetchDietOrders = () => api<DietOrder[]>("/api/v1/support/dietary/orders/");
export const placeDietOrder = (body: { admission_id: string; diet_type_id: string; allergies_note?: string; meal_notes?: string }) =>
  postJson<DietOrder>("/api/v1/support/dietary/orders/", body);
export const stopDietOrder = (orderId: string) =>
  postJson<DietOrder>(`/api/v1/support/dietary/orders/${orderId}/stop/`);
export const fetchKitchenMeals = (slot?: string) =>
  api<KitchenMealRow[]>(`/api/v1/support/dietary/kitchen-meals/${slot ? `?meal_slot=${encodeURIComponent(slot)}` : ""}`);
export const recordMealDelivery = (body: { diet_order_id: string; meal_slot: string; delivery_status: "delivered" | "skipped"; notes?: string }) =>
  postJson<{ id: string; status: string }>("/api/v1/support/dietary/kitchen-meals/", body);

// --- Housekeeping ---
export type CleaningTask = {
  id: string; task_number: string; bed_id: string | null; bed_code: string; ward_id: string | null; ward_name: string;
  area_name: string; priority: string; status: string; source: string; assigned_to_id: number | null; assigned_to_name: string;
  started_at: string | null; completed_at: string | null; verified_at: string | null; notes: string; created_at: string;
};
export type LaundryBatch = {
  id: string; batch_number: string; ward_id: string | null; ward_name: string; department_id: number | null; department_name: string;
  item_description: string; sent_count: number; returned_count: number; status: string;
  sent_at: string; washed_at: string | null; returned_at: string | null; notes: string;
};

export const fetchCleaningTasks = () => api<CleaningTask[]>("/api/v1/support/housekeeping/tasks/");
export const createCleaningTask = (body: { area_name: string; priority: string; notes?: string }) =>
  postJson<CleaningTask>("/api/v1/support/housekeeping/tasks/", body);
export const transitionCleaningTask = (taskId: string, body: { status: "in_progress" | "completed" | "verified"; notes?: string }) =>
  postJson<CleaningTask>(`/api/v1/support/housekeeping/tasks/${taskId}/transition/`, body);
export const fetchLaundryBatches = () => api<LaundryBatch[]>("/api/v1/support/housekeeping/laundry/");
export const createLaundryBatch = (body: { item_description: string; sent_count: number; notes?: string }) =>
  postJson<LaundryBatch>("/api/v1/support/housekeeping/laundry/", body);
export const transitionLaundryBatch = (batchId: string, body: { status: "washed" | "returned"; returned_count?: number }) =>
  postJson<LaundryBatch>(`/api/v1/support/housekeeping/laundry/${batchId}/transition/`, body);

// --- Ambulance ---
export type AmbulanceVehicle = { id: string; code: string; plate_number: string; vehicle_type: string; is_active: boolean };
export type AmbulanceTrip = {
  id: string; trip_number: string; vehicle_id: string; vehicle_code: string; plate_number: string;
  patient_id: string | null; patient_uhid: string; patient_name: string;
  pickup_location: string; drop_location: string; crew_notes: string;
  start_odometer: number; end_odometer: number | null; status: string; dispatched_at: string;
};

export const fetchAmbulanceVehicles = () => api<AmbulanceVehicle[]>("/api/v1/support/ambulance/vehicles/");
export const createAmbulanceVehicle = (body: { code: string; plate_number: string; vehicle_type: string }) =>
  postJson<AmbulanceVehicle>("/api/v1/support/ambulance/vehicles/", body);
export const fetchAmbulanceTrips = () => api<AmbulanceTrip[]>("/api/v1/support/ambulance/trips/");
export const dispatchAmbulanceTrip = (body: { vehicle_id: string; pickup_location: string; drop_location: string; start_odometer: number; patient_id?: string | null; crew_notes?: string }) =>
  postJson<AmbulanceTrip>("/api/v1/support/ambulance/trips/", body);
export const actOnAmbulanceTrip = (tripId: string, body: { action: "en_route" | "complete" | "cancel"; end_odometer?: number; reason?: string }) =>
  postJson<AmbulanceTrip>(`/api/v1/support/ambulance/trips/${tripId}/action/`, body);

// --- Biomedical ---
export type EquipmentAsset = {
  id: string; asset_tag: string; serial_number: string; name: string; manufacturer: string; model_name: string;
  vendor_name: string; department_id: number | null; department_name: string; ward_id: string | null; ward_name: string;
  warranty_expiry: string | null; calibration_due_date: string | null; status: string;
};
export type MaintenanceSchedule = {
  id: string; asset_id: string; asset_tag: string; asset_name: string; title: string;
  interval_days: number; last_performed_on: string | null; next_due_on: string; is_active: boolean;
};
export type BreakdownTicket = {
  id: string; ticket_number: string; asset_id: string; asset_tag: string; asset_name: string;
  reported_issue: string; priority: string; status: string; assigned_to_id: number | null; assigned_to_name: string;
  resolution_notes: string; parts_cost_note: string; created_at: string;
};

export const fetchBiomedicalAssets = () => api<EquipmentAsset[]>("/api/v1/support/biomedical/assets/");
export const createBiomedicalAsset = (body: { asset_tag: string; name: string; serial_number?: string; vendor_name?: string; calibration_due_date?: string | null }) =>
  postJson<EquipmentAsset>("/api/v1/support/biomedical/assets/", body);
export const fetchBiomedicalSchedules = () => api<MaintenanceSchedule[]>("/api/v1/support/biomedical/maintenance/");
export const createBiomedicalSchedule = (body: { asset_id: string; title: string; interval_days: number; next_due_on: string }) =>
  postJson<MaintenanceSchedule>("/api/v1/support/biomedical/maintenance/", body);
export const completeBiomedicalSchedule = (scheduleId: string) =>
  postJson<MaintenanceSchedule>(`/api/v1/support/biomedical/maintenance/${scheduleId}/complete/`, {});
export const fetchBreakdownTickets = () => api<BreakdownTicket[]>("/api/v1/support/biomedical/tickets/");
export const openBreakdownTicket = (body: { asset_id: string; reported_issue: string; priority: string; mark_asset_down?: boolean }) =>
  postJson<BreakdownTicket>("/api/v1/support/biomedical/tickets/", body);
export const actOnBreakdownTicket = (ticketId: string, body: { action: "assign" | "resolve"; resolution_notes?: string; parts_cost_note?: string }) =>
  postJson<BreakdownTicket>(`/api/v1/support/biomedical/tickets/${ticketId}/action/`, body);

// --- MRD ---
export type RecordFolder = {
  id: string; folder_number: string; patient_id: string; patient_uhid: string; patient_name: string;
  current_location: string; status: string; borrowed_by_name: string; due_back_at: string | null; is_overdue: boolean;
};
export type CodingReview = {
  id: string; encounter_id: number; encounter_number: string; patient_id: string; patient_uhid: string; patient_name: string;
  icd_codes: { code: string; description: string }[]; status: string; notes: string; signed_off_at: string | null;
};
export type BirthRegisterRow = {
  id: string; register_number: string; mother_uhid: string; mother_name: string; newborn_name: string;
  sex: string; birth_datetime: string; weight_grams: number | null; delivery_type: string; corrects_id: string | null;
};
export type DeathRegisterRow = {
  id: string; register_number: string; patient_uhid: string; deceased_name: string;
  sex: string; death_datetime: string; cause_of_death: string; corrects_id: string | null;
};

export const fetchMrdFolders = () => api<RecordFolder[]>("/api/v1/support/mrd/folders/");
export const createMrdFolder = (body: { patient_id: string; current_location: string }) =>
  postJson<RecordFolder>("/api/v1/support/mrd/folders/", body);
export const borrowMrdFolder = (folderId: string, body: { due_back_at: string; current_location?: string; borrowed_by_name?: string }) =>
  postJson<RecordFolder>(`/api/v1/support/mrd/folders/${folderId}/borrow/`, body);
export const returnMrdFolder = (folderId: string, body: { current_location?: string }) =>
  postJson<RecordFolder>(`/api/v1/support/mrd/folders/${folderId}/return/`, body);
export const fetchCodingReviews = () => api<CodingReview[]>("/api/v1/support/mrd/coding-reviews/");
export const saveCodingReview = (body: { encounter_id: number; icd_codes: { code: string; description: string }[]; notes?: string; sign_off?: boolean }) =>
  postJson<CodingReview>("/api/v1/support/mrd/coding-reviews/", body);
export const fetchBirthRegister = () => api<BirthRegisterRow[]>("/api/v1/support/mrd/birth-register/");
export const createBirthRegister = (body: { newborn_name?: string; sex: string; birth_datetime: string; weight_grams?: number | null; delivery_type?: string }) =>
  postJson<BirthRegisterRow>("/api/v1/support/mrd/birth-register/", body);
export const fetchDeathRegister = () => api<DeathRegisterRow[]>("/api/v1/support/mrd/death-register/");
export const createDeathRegister = (body: { deceased_name: string; sex?: string; death_datetime: string; cause_of_death: string }) =>
  postJson<DeathRegisterRow>("/api/v1/support/mrd/death-register/", body);

// --- Feedback ---
export type FeedbackConfig = { praise_sla_hours: number | null; complaint_sla_hours: number | null; grievance_sla_hours: number | null };
export type FeedbackEntry = {
  id: string; entry_number: string; entry_type: string; category: string; patient_uhid: string; patient_name: string;
  submitter_name: string; summary: string; details: string; sla_target_hours: number | null; sla_due_at: string | null;
  is_sla_breached: boolean; status: string; response_note: string; resolved_at: string | null; created_at: string;
};

export const fetchFeedbackConfig = () => api<FeedbackConfig>("/api/v1/support/feedback/config/");
export const saveFeedbackConfig = (body: FeedbackConfig) => putJson<FeedbackConfig>("/api/v1/support/feedback/config/", body);
export const fetchFeedbackEntries = () => api<FeedbackEntry[]>("/api/v1/support/feedback/entries/");
export const createFeedbackEntry = (body: { entry_type: string; category: string; summary: string; submitter_name?: string; details?: string }) =>
  postJson<FeedbackEntry>("/api/v1/support/feedback/entries/", body);
export const updateFeedbackEntry = (entryId: string, body: { status: "in_review" | "escalated" | "resolved"; response_note?: string }) =>
  postJson<FeedbackEntry>(`/api/v1/support/feedback/entries/${entryId}/update/`, body);
