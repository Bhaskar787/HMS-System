import type { ChartRow, Dose, DoseOutcome, FluidDirection, Order } from "./api";

export const DOSE_OUTCOMES: Record<DoseOutcome, string> = {
  given: "Given", held: "Held", refused: "Refused", missed: "Missed", error: "Entered in error",
};
export const FLUID_KINDS: Record<FluidDirection, [string, string][]> = {
  in: [["oral", "By mouth"], ["iv", "IV fluid"], ["feed", "Tube feed"], ["blood", "Blood product"], ["other", "Other"]],
  out: [["urine", "Urine"], ["vomit", "Vomit"], ["stool", "Stool"], ["drain", "Drain"], ["other", "Other"]],
};
export const fluidLabel = (direction: FluidDirection, kind: string) => FLUID_KINDS[direction].find(([key]) => key === kind)?.[1] ?? kind;

export function scheduleText(order: Pick<Order, "schedule" | "dose_times">): string {
  if (order.schedule === "times") return `Every day at ${order.dose_times.join(", ")}`;
  return order.schedule === "once" ? "Once only" : "As needed";
}

/** Whether a dose with no fixed time can still be recorded; a one-time dose closes once given or missed. */
export function canRecordUntimed(row: Pick<ChartRow, "order" | "records">): boolean {
  if (row.order.status !== "active" || row.order.schedule === "times") return false;
  return row.order.schedule === "as_needed"
    || !row.records.some((dose) => !dose.corrected && (dose.outcome === "given" || dose.outcome === "missed"));
}

/** A slot can be recorded until it is given or missed. A held or refused dose may still be given later. */
export const slotIsOpen = (outcome: DoseOutcome | "") => outcome === "" || outcome === "held" || outcome === "refused";

export function doseNeedsReason(outcome: DoseOutcome, corrects: Dose | null): boolean {
  return outcome !== "given" || corrects !== null;
}

/** "8:00, 20:00" -> ["08:00", "20:00"], or null when any part is not a time of day. */
export function parseTimes(text: string): string[] | null {
  const parts = text.split(/[\s,;]+/).filter(Boolean).map((part) => /^([01]?\d|2[0-3]):([0-5]\d)$/.exec(part));
  return parts.length && parts.every(Boolean) ? parts.map((part) => `${part![1].padStart(2, "0")}:${part![2]}`) : null;
}

export const sumOfDoses = (rows: { doses_due: number }[]) => rows.reduce((total, row) => total + row.doses_due, 0);
