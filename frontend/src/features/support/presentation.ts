import { hasPermission, isModuleEnabled } from "../auth/access";
import type { Me } from "../auth/api";

export const SUPPORT_SECTIONS = [
  { key: "cssd", label: "CSSD", module: "cssd" },
  { key: "dietary", label: "Dietary & kitchen", module: "dietary" },
  { key: "housekeeping", label: "Housekeeping & laundry", module: "housekeeping" },
  { key: "ambulance", label: "Ambulance", module: "ambulance" },
  { key: "biomedical", label: "Biomedical", module: "biomedical" },
  { key: "mrd", label: "Medical records (MRD)", module: "mrd" },
  { key: "feedback", label: "Feedback & SLA", module: "feedback" },
] as const;

export type SupportSectionKey = (typeof SUPPORT_SECTIONS)[number]["key"];

export function visibleSupportSections(user: Me | null) {
  return SUPPORT_SECTIONS.filter(
    (section) => isModuleEnabled(user, section.module) && hasPermission(user, `${section.module}.read`),
  );
}

export function canWriteSupportSection(user: Me | null, moduleCode: string): boolean {
  return isModuleEnabled(user, moduleCode) && hasPermission(user, `${moduleCode}.write`);
}

export function badgeToneForStatus(status: string): "neutral" | "success" | "warning" | "info" {
  if (["sterile", "passed", "delivered", "verified", "returned", "completed", "operational", "resolved", "signed_off", "in_mrd"].includes(status)) {
    return "success";
  }
  if (["failed", "down", "escalated", "skipped", "cancelled"].includes(status)) {
    return "warning";
  }
  if (["sterilising", "issued", "in_progress", "en_route", "dispatched", "assigned", "in_review", "borrowed"].includes(status)) {
    return "info";
  }
  return "neutral";
}

export function nextHousekeepingStatus(status: string): "in_progress" | "completed" | "verified" | null {
  if (status === "pending") return "in_progress";
  if (status === "in_progress") return "completed";
  if (status === "completed") return "verified";
  return null;
}
