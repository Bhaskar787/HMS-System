import { staffSession } from "../../shared/api/client";
import type { Page } from "../../shared/api/pagination";

type Filters = Record<string, string | number | boolean | undefined>;
const root = "/api/v1/laboratory/";
export function labPath(path: string, filters: Filters = {}) {
  const [pathname, current] = path.split("?");
  const query = new URLSearchParams(current);
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  return root + pathname + (query.size ? "?" + query : "");
}

export function readLab<T>(path: string, signal: AbortSignal, facilityWide = false) {
  return staffSession.request<T>(root + path, { signal }, { facilityWide });
}

export function writeLab<T>(path: string, data: object, signal: AbortSignal, options: {
  method?: "PATCH" | "POST"; facilityWide?: boolean; key?: string;
} = {}) {
  return staffSession.request<T>(root + path, {
    method: options.method ?? "POST", signal, body: JSON.stringify(data),
    headers: options.key ? { "Idempotency-Key": options.key } : undefined,
  }, { facilityWide: options.facilityWide });
}

export function getLabPdf(path: string, signal: AbortSignal) {
  return staffSession.request<Blob>(root + path, { signal }, { responseType: "pdf" });
}
export type LabPage<T> = Page<T>;
export type LabRow = { id: string };
export type CatalogueVersion = LabRow & { test_id: string; code: string; kind: string; specialty: string; name: string; number: number; revision: number; published_at: string | null; retired_at: string | null; effective_from: string | null; effective_until: string | null; category_id: string; department_id: number };
export type CatalogueDefinition = CatalogueVersion & { method: string; instructions: string; members: { member_version_id: string; required: boolean }[]; parameters: object[]; specimen_requirements: object[]; reference_rules: ({ id: string } & Record<string, unknown>)[] };
export type Order = LabRow & { accession: string; revision: number; patient: string; priority: string; status: string; requested_at: string; items?: (LabRow & { test_code: string; test_name: string; ready_for_testing: boolean })[] };
export type BenchItem = LabRow & { order_id: string; accession: string; test_code: string; specialty: string; work_revision: number; assigned_to_id: number | null; ready_for_testing: boolean; workflow_status: string; result_status: string; parameters?: Parameter[]; accepted_samples?: Sample[] };
export type Parameter = LabRow & { name: string; code: string; value_type: string; required: boolean; unit_id: string | null; allowed_values: string[] };
export type Sample = LabRow & { specimen_type: string; collected_at: string; requirement_id: string };
export type Eligibility = { available_actions: string[]; blocking_reasons: string[] };
export type Result = LabRow & Eligibility & { ordered_test_id: string; number: number; revision: number; review_version: number; entered_by_id: number; state: string; invalidated_by_id: string | null; observations: Observation[] };
export type Observation = { analyzer_imported?: boolean; parameter_id: string; numeric_literal: string; coded_value: string; text_value: string; unavailable_reason: string; samples: Sample[]; reference_status: string };
export type Confirmation = { confirmation: string };
