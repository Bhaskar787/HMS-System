import type { BloodComponentRecord, BloodRequestRecord, ExpiryAlerts } from "./api";

export function bloodGroupLabel(abo: string, rh: string): string {
  return `${abo}${rh === "pos" ? "+" : "-"}`;
}

export function componentTypeLabel(kind: string): string {
  const labels: Record<string, string> = {
    whole_blood: "Whole blood",
    prbc: "PRBC",
    ffp: "FFP",
    platelets: "Platelets",
    cryo: "Cryoprecipitate",
  };
  return labels[kind] ?? kind;
}

export function unitStatusTone(status: BloodComponentRecord["status"]): "neutral" | "info" | "warning" | "success" {
  if (status === "available") return "success";
  if (status === "quarantined" || status === "discarded") return "warning";
  if (status === "reserved" || status === "issued") return "info";
  return "neutral";
}

export function canReleaseUnit(unit: BloodComponentRecord): boolean {
  return unit.status === "quarantined" && unit.tti_status === "cleared";
}

export function canCrossmatchUnit(unit: BloodComponentRecord, request: BloodRequestRecord): boolean {
  return (
    unit.status === "available"
    && unit.tti_status === "cleared"
    && unit.component_type === request.component_type
    && (request.status === "pending" || request.status === "crossmatched" || request.status === "partially_issued")
  );
}

export function expiryAlertCounts(alerts: ExpiryAlerts) {
  return {
    expired: alerts.expired.length,
    days_7: alerts.days_7.length,
    days_14: alerts.days_14.length,
    days_30: alerts.days_30.length,
    total: alerts.expired.length + alerts.days_7.length + alerts.days_14.length + alerts.days_30.length,
  };
}
