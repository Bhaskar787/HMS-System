import { canOpenAiPilots, canOpenEdge, canOpenFhir, canOpenOutbox } from "../auth/access";
import type { Me } from "../auth/api";
import type { AiPilotType, FhirBundleResponse } from "./api";

export type PlatformTabKey = "outbox" | "edge" | "fhir" | "ai_pilots";

export type PlatformTab = {
  key: PlatformTabKey;
  label: string;
};

export function visiblePlatformTabs(user: Me | null): PlatformTab[] {
  const tabs: PlatformTab[] = [];
  if (canOpenOutbox(user)) tabs.push({ key: "outbox", label: "Outbox monitor" });
  if (canOpenEdge(user)) tabs.push({ key: "edge", label: "Edge & downtime sync" });
  if (canOpenFhir(user)) tabs.push({ key: "fhir", label: "FHIR R4 explorer" });
  if (canOpenAiPilots(user)) tabs.push({ key: "ai_pilots", label: "Governed AI pilots" });
  return tabs;
}

export function resolveActivePlatformTab(
  requested: string | null,
  tabs: PlatformTab[]
): PlatformTabKey | null {
  if (!tabs.length) return null;
  if (requested && tabs.some((t) => t.key === requested)) {
    return requested as PlatformTabKey;
  }
  return tabs[0].key;
}

export function outboxStatusTone(status: string): "neutral" | "success" | "warning" | "info" {
  if (status === "delivered") return "success";
  if (status === "failed" || status === "dead_letter") return "warning";
  return "info";
}

export function aiStatusTone(status: string): "neutral" | "success" | "warning" | "info" {
  if (status === "accepted" || status === "edited_and_accepted") return "success";
  if (status === "rejected") return "warning";
  return "info";
}

export const AI_PILOT_LABELS: Record<AiPilotType, string> = {
  consultation_note: "Consultation SOAP draft",
  icd_coding: "ICD coding suggestion",
  claim_scrub: "Claim-scrubbing pre-check",
  demand_forecast: "Pharmacy/reagent demand forecast",
};

export const FHIR_RESOURCE_TYPES = [
  "Patient",
  "Practitioner",
  "Encounter",
  "ServiceRequest",
  "Observation",
  "DiagnosticReport",
  "MedicationRequest",
  "Claim",
] as const;

export function bundleEntries(bundle: FhirBundleResponse | null): Record<string, unknown>[] {
  if (!bundle || bundle.resourceType !== "Bundle" || !Array.isArray(bundle.entry)) {
    return [];
  }
  return bundle.entry.map((item) => item.resource);
}

export function extractZplPlaceholders(templateBody: string): string[] {
  const seen = new Set<string>();
  const matches = templateBody.matchAll(/\{\{([a-zA-Z0-9_]+)\}\}/g);
  for (const match of matches) {
    seen.add(match[1]);
  }
  return Array.from(seen);
}

export function sanitizeZplPreviewInput(value: string): string {
  return Array.from(value)
    .filter((ch) => {
      const code = ch.charCodeAt(0);
      return code >= 32 && code !== 127;
    })
    .join("")
    .replace(/[\^~]/g, " ")
    .trim();
}

export function missingReviewNote(
  decision: "commit" | "reject",
  conflictDetected: boolean,
  reviewNote: string
): string | null {
  if (decision === "reject" && !reviewNote.trim()) {
    return "Enter a review note when rejecting a downtime back-entry.";
  }
  if (decision === "commit" && conflictDetected && !reviewNote.trim()) {
    return "Conflict detected: explain the reconciliation decision before committing.";
  }
  return null;
}
