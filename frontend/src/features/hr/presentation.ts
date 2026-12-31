import type { CredentialExpiryAlerts, PayRunRecord, StaffClearanceRecord } from "./api";

export function credentialAlertCounts(alerts: CredentialExpiryAlerts) {
  return {
    expired: alerts.expired.length,
    days_30: alerts.days_30.length,
    days_60: alerts.days_60.length,
    days_90: alerts.days_90.length,
    total: alerts.expired.length + alerts.days_30.length + alerts.days_60.length + alerts.days_90.length,
  };
}

export function clearanceReady(row: StaffClearanceRecord): boolean {
  return (
    row.status === "in_progress"
    && row.active_privilege_count === 0
    && row.privileges_revoked
    && row.handover_completed
    && row.assets_returned
    && row.accounts_settled
  );
}

export function formatPayPeriod(year: number, month: number): string {
  return `${year}-${String(month).padStart(2, "0")}`;
}

export function nextPayrunAction(status: PayRunRecord["status"]): "calculate" | "approve" | "finalise" | null {
  if (status === "draft") return "calculate";
  if (status === "calculated") return "approve";
  if (status === "approved") return "finalise";
  return null;
}

export function payrunTone(status: PayRunRecord["status"]): "neutral" | "info" | "warning" | "success" {
  if (status === "finalised") return "success";
  if (status === "approved" || status === "calculated") return "info";
  return "neutral";
}
