import type { BoardBed, ChargeRule, ChargeUnit, Outcome, ParticularsFields, Settlement, SummaryField } from "./api";

/* Wording and small rules for the inpatient screens. */

export const BED_STATUS = {
  available: "Free", reserved: "Reserved", occupied: "Occupied", vacated: "Needs cleaning", blocked: "Blocked",
} as const;

export const SOURCES = { emergency: "From Emergency", opd: "From OPD", direct: "Direct" } as const;
export const ADMISSION_STATUS = { admitted: "Admitted", discharged: "Left the ward", cancelled: "Cancelled" } as const;

/** What the bill still needs before the gate pass, in words. */
export function settlementText(row: Settlement): string {
  if (row.basis === "paid") return "The bill is paid.";
  if (row.basis === "credit") return "The rest of the bill is on approved credit.";
  if (row.basis === "exception") return "Allowed to leave as an exception.";
  const open = [...(row.unbilled ? [`${row.unbilled} charge${row.unbilled === 1 ? " is" : "s are"} not billed yet`] : []), ...(Number(row.due) > 0 ? [`Rs ${row.due} is due`] : [])];
  return open.length ? `${open.join(" and ")}.` : "Billing is switched off here, so only a recorded exception opens the gate pass.";
}

export const OUTCOMES: Record<Outcome, string> = {
  discharge: "Discharge", lama: "Left against medical advice", refer: "Refer to another hospital", death: "Death", absconded: "Absconded",
};

/** Only the treating doctor decides to discharge, refer or record a death; ward staff may record a patient leaving. */
export function outcomeChoices(isTreatingDoctor: boolean): Outcome[] {
  return isTreatingDoctor ? ["discharge", "lama", "refer", "death", "absconded"] : ["lama", "absconded"];
}

/** What still stops this outcome. The server checks the same things again. */
export function outcomeBlockers(kind: Outcome, checklist: { label: string; is_required: boolean; done: boolean }[], summarySigned: boolean): string[] {
  const open = kind === "discharge" ? checklist.filter((row) => row.is_required && !row.done).map((row) => `Checklist: ${row.label}`) : [];
  return (kind === "discharge" || kind === "refer") && !summarySigned ? [...open, "The discharge summary is not signed"] : open;
}

export const SUMMARY_LABELS: Record<SummaryField, string> = {
  diagnosis: "Diagnosis", presentation: "Why the patient came", course: "Course in hospital", treatment: "Treatment given",
  condition: "Condition on leaving", medicines: "Medicines to take home", advice: "Advice", follow_up: "Follow-up",
};
export const SUMMARY_FIELDS = Object.keys(SUMMARY_LABELS) as SummaryField[];

export function ruleText(rule: ChargeRule): string {
  const unit = rule.unit === "day_cutoff" ? `Per day; a new day starts at ${String(rule.cutoff_hour).padStart(2, "0")}:00`
    : rule.unit === "day_24h" ? "Per 24 hours from the time of admission" : "Per hour from the time of admission";
  return `${unit}. When a patient moves within a ${rule.unit === "hour" ? "hour" : "day"}, the ${rule.move_rule === "first" ? "class at its start" : "class at its end"} is counted.`;
}

export function bedTimeText(rows: { bed_class: string; quantity: number }[], unit: ChargeUnit): string {
  const word = unit === "hour" ? "hour" : "day";
  return rows.map((row) => `${row.bed_class}: ${row.quantity} ${word}${row.quantity === 1 ? "" : "s"}`).join(", ");
}

export const placeText = (bed: { ward: string; room: string; code: string }) => `${bed.ward}, room ${bed.room}, bed ${bed.code}`;

/** Beds in use, grouped by ward and room, in the server's order. */
export function byRoom(beds: BoardBed[]): { ward: string; rooms: { room: string; beds: BoardBed[] }[] }[] {
  const wards: { ward: string; id: string; rooms: { room: string; id: string; beds: BoardBed[] }[] }[] = [];
  for (const bed of beds) {
    let ward = wards.find((row) => row.id === bed.ward_id);
    if (!ward) wards.push(ward = { ward: bed.ward, id: bed.ward_id, rooms: [] });
    let room = ward.rooms.find((row) => row.id === bed.room_id);
    if (!room) ward.rooms.push(room = { room: bed.room, id: bed.room_id, beds: [] });
    room.beds.push(bed);
  }
  return wards;
}

/** Beds this patient can be put on now: free ones, and the one held for them. */
export function bedsFor(beds: BoardBed[], patientId: string): BoardBed[] {
  return beds.filter((bed) => bed.is_active && (bed.status === "available" || (bed.status === "reserved" && bed.patient_id === patientId)));
}

export const NO_PARTICULARS: ParticularsFields = {
  attendant_name: "", attendant_relation: "", attendant_phone: "", consent_treatment: false, consent_share_information: false,
  consent_estimate: false, consent_by: "", estimate_amount: null, estimate_note: "",
};
