import type { DoseLogRecord, ImagingOrderRecord } from "./api";

export function orderStatusTone(status: ImagingOrderRecord["status"]): "neutral" | "info" | "warning" | "success" {
  if (status === "authorised") return "success";
  if (status === "cancelled") return "warning";
  if (status === "in_progress" || status === "completed" || status === "reported") return "info";
  return "neutral";
}

export function canCancelOrder(status: ImagingOrderRecord["status"]): boolean {
  return status === "ordered" || status === "scheduled" || status === "in_progress";
}

export function canPerformMpps(status: ImagingOrderRecord["status"]): boolean {
  return status === "ordered" || status === "scheduled" || status === "in_progress";
}

export function canDraftReport(status: ImagingOrderRecord["status"]): boolean {
  return status === "completed" || status === "reported";
}

export function canAddAddendum(order: ImagingOrderRecord): boolean {
  return order.status === "authorised" && order.report?.status === "authorised";
}

export function formatDoseSummary(dose: DoseLogRecord): string {
  const parts: string[] = [];
  if (dose.kvp) parts.push(`${dose.kvp} kVp`);
  if (dose.mas) parts.push(`${dose.mas} mAs`);
  if (dose.ctdi_vol) parts.push(`CTDIvol ${dose.ctdi_vol}`);
  if (dose.dlp) parts.push(`DLP ${dose.dlp}`);
  if (dose.dap) parts.push(`DAP ${dose.dap}`);
  return parts.join(" · ") || "Logged";
}

export function pacsViewerHref(order: ImagingOrderRecord, pacsEnabled: boolean): string | null {
  if (!pacsEnabled) return null;
  const link = order.pacs_links.find((item) => item.viewer_url);
  return link?.viewer_url ?? null;
}
