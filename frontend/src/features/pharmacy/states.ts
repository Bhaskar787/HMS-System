import type { PrescriptionState } from "./api";

export const STATE_LABELS: Record<PrescriptionState, string> = {
  waiting: "Waiting", open: "Partly dispensed", completed: "Dispensed", closed: "Closed", cancelled: "Cancelled", expired: "Expired",
};
export const STATE_TONES: Record<PrescriptionState, "info" | "warning" | "success" | "neutral"> = {
  waiting: "info", open: "warning", completed: "success", closed: "neutral", cancelled: "neutral", expired: "neutral",
};
