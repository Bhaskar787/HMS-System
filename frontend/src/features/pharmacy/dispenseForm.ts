/** Pure rules of the dispensing form, kept apart from the screen so they can be tested. */
import type { CheckResult, DispenseLineInput, PrescriptionLine } from "./api";

export type LineDraft = {
  include: boolean; item_id: string; quantity: string; prescribed_units_each: string; batch_id: string;
  dose_amount: string; is_substitution: boolean; substitution_reason: string; batch_override_reason: string; controlled_mismatch_reason: string;
};

export function emptyDraft(line: PrescriptionLine): LineDraft {
  return {
    include: Number(line.remaining) > 0, item_id: "", quantity: "", prescribed_units_each: "", batch_id: "",
    dose_amount: "", is_substitution: false, substitution_reason: "", batch_override_reason: "", controlled_mismatch_reason: "",
  };
}

/** Whole issue units that fit in what is left: 200 ml left and 100 ml bottles give 2.
 *  When not even one sealed pack fits, suggest that one pack, except for a controlled drug. */
export function suggestedQuantity(remaining: string, unitsEach: string, controlled: boolean): string {
  const each = Number(unitsEach);
  if (!(each > 0)) return "";
  const fits = Math.floor(Number(remaining) / each);
  return String(fits === 0 && each > 1 && !controlled ? 1 : fits);
}

/** Lines the pharmacist can still hand out today. */
export const dispensableLines = (lines: PrescriptionLine[]) => lines.filter((line) => Number(line.remaining) > 0 && !line.expired);

export function chosenLines(lines: PrescriptionLine[], drafts: Record<number, LineDraft>): PrescriptionLine[] {
  return lines.filter((line) => drafts[line.id]?.include);
}

/** The first thing the pharmacist still has to fill in before the check, or null. */
export function missingBeforeCheck(lines: PrescriptionLine[], drafts: Record<number, LineDraft>): string | null {
  const chosen = chosenLines(lines, drafts);
  if (!chosen.length) return "Choose at least one medicine.";
  for (const line of chosen) {
    const draft = drafts[line.id];
    if (!draft.item_id) return `Choose the stock item for ${line.drug_name}.`;
    if (!(Number(draft.prescribed_units_each) > 0)) return `Enter how much of the prescription one unit of ${line.drug_name} covers.`;
    if (!(Number(draft.quantity) > 0)) return `Enter the quantity for ${line.drug_name}.`;
  }
  return null;
}

export function toRequestLines(lines: PrescriptionLine[], drafts: Record<number, LineDraft>): DispenseLineInput[] {
  return chosenLines(lines, drafts).map((line) => {
    const { include: _include, batch_id, dose_amount, ...rest } = drafts[line.id];
    void _include;
    return { prescription_item_id: line.id, ...rest, batch_id: batch_id || null, dose_amount: dose_amount || null };
  });
}

/** What still blocks dispensing after the check: every alert and exception needs its own reason. */
export function missingBeforeDispense(
  check: CheckResult, drafts: Record<number, LineDraft>, alertReasons: Record<string, string>, witness: { username: string; password: string },
): string | null {
  if (check.lines.some((line) => Number(line.short_by) > 0)) return "There is not enough usable stock in this store.";
  for (const line of check.lines) {
    const draft = drafts[line.prescription_item_id];
    if (line.needs_substitution_reason && !draft.substitution_reason.trim()) return "Give the reason for the substitution.";
    if (line.needs_batch_reason && !draft.batch_override_reason.trim()) return "Give the reason for using another batch.";
    if (line.needs_mismatch_reason && !draft.controlled_mismatch_reason.trim()) return "Give the reason for the controlled drug mismatch.";
  }
  if (check.alerts.some((alert) => !alertReasons[alert.key]?.trim())) return "Give a reason for every safety alert.";
  if (check.needs_witness && (!witness.username.trim() || !witness.password)) return "The witness must sign with their own username and password.";
  return null;
}
