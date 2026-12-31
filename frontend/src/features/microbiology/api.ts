import { api } from "../../shared/api/client";
import type { Page } from "../../shared/api/pagination";
import type { BenchItem, Result } from "../laboratory/api";
import type { Finding, Specialty } from "./presentation";

/* Microbiology API (backend: apps/microbiology). Review, reports and release use the laboratory API. */

const BASE = "/api/v1/microbiology";

function send<T>(path: string, method: string, body?: unknown): Promise<T> {
  return api<T>(`${BASE}/${path}`, { method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
}

export type ListKind = "organisms" | "antibiotics";
export type Entry = { id: string; code: string; name: string; is_active: boolean };
export type Setup = Record<ListKind, Entry[]>;
export type Person = { id: number; name: string };
export type People = { my_practitioner_id: number | null; technologists: Person[]; pathologists: Person[] };
export type WorkItem = BenchItem & { specialty: Specialty; test_name: string; stage: "preliminary" | "final" | null; priority: string; requested_at: string };
export type Version = Result & { created_at: string; follow_up: string; entered_by: string; finding: Finding | null };
export type ItemDetail = { item: BenchItem & { specialty: Specialty; test_name: string }; results: Version[] };
export type Antibiogram = {
  date_from: string; date_to: string; first_isolate_only: boolean; final_cultures: number; cultures_with_growth: number;
  isolates: number; patients: number; denominator: string;
  organisms: { organism: string; isolates: number; patients: number;
    antibiotics: { antibiotic: string; tested: number; S: number; I: number; R: number }[] }[];
};

export const fetchSetup = () => send<Setup>("setup/", "GET");
export const addEntry = (kind: ListKind, body: { code: string; name: string }) => send<Entry>(`${kind}/`, "POST", body);
export const setEntryActive = (kind: ListKind, id: string, is_active: boolean) => send<Entry>(`${kind}/${id}/`, "PATCH", { is_active });
export const fetchPeople = () => send<People>("people/", "GET");
export const fetchWork = (filters: { specialty: string; show: string; page: number }) => {
  const query = new URLSearchParams({ show: filters.show, page: String(filters.page) });
  if (filters.specialty) query.set("specialty", filters.specialty);
  return send<Page<WorkItem>>(`worklist/?${query}`, "GET");
};
export const fetchItem = (id: string) => send<ItemDetail>(`items/${id}/`, "GET");
export const startResult = (id: string, workRevision: number) =>
  send<ItemDetail>(`items/${id}/results/`, "POST", { expected_revision: workRevision });
export const saveFinding = (result: Version, kind: Specialty, body: object) =>
  send<ItemDetail>(`results/${result.id}/${kind}/`, "PUT", { expected_revision: result.revision, ...body });
export const fetchAntibiogram = (from: string, to: string, first: boolean) =>
  send<Antibiogram>(`antibiogram/?${new URLSearchParams({ date_from: from, date_to: to, first_isolate_only: String(first) })}`, "GET");
