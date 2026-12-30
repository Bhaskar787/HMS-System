import type { Anaesthesia, Answer, ChecklistLine, Destination, Entry, EntryKind, NoteField, OperationDetail, OperationStatus, Reading, Side, Stage } from "./api";

/* Wording and small rules for the theatre screens. The server checks every rule again. */

export const STATUS: Record<OperationStatus, string> = {
  booked: "Booked", postponed: "Postponed", signed_in: "In theatre", operating: "Operating", signed_out: "Signed out",
  recovery: "In recovery", completed: "Finished", cancelled: "Cancelled",
};
export const IN_THEATRE: OperationStatus[] = ["signed_in", "operating", "signed_out"];
export const isWaiting = (status: OperationStatus) => status === "booked" || status === "postponed";
export function statusTone(status: OperationStatus): "neutral" | "success" | "warning" | "info" {
  if (IN_THEATRE.includes(status) || status === "recovery") return "warning";
  return status === "booked" ? "info" : status === "completed" ? "success" : "neutral";
}

export const SIDES: Record<Side, string> = { left: "Left", right: "Right", both: "Both sides", none: "No side applies" };
export const ANAESTHESIA: Record<Anaesthesia, string> = {
  general: "General", regional: "Spinal, epidural or block", sedation: "Sedation", local: "Local, by the surgeon",
};
export const STAGES: { key: Stage; title: string; when: string }[] = [
  { key: "pre_op", title: "Pre-op checklist", when: "Before the patient leaves for the theatre" },
  { key: "sign_in", title: "Sign-in", when: "Before anaesthesia" },
  { key: "time_out", title: "Time-out", when: "Before the first cut" },
  { key: "sign_out", title: "Sign-out", when: "Before the patient leaves the theatre" },
];
export const ANSWERS: Record<Answer, string> = { yes: "Yes", no: "No", na: "Not applicable" };
export const ENTRY_KINDS: Record<EntryKind, string> = {
  assessment: "Assessment before anaesthesia", readings: "Readings", drug: "Medicine given", fluid: "Fluid or blood given", event: "Event or note",
};
export const DESTINATIONS: Record<Destination, string> = {
  ward: "Back to the ward", icu: "To intensive care", emergency: "Back to Emergency", home: "Home (day case)", died: "Died in the theatre department",
};
export const NOTE_LABELS: Record<NoteField, string> = {
  performed: "Operation performed", findings: "Findings", technique: "Steps of the operation", specimens: "Specimens sent",
  blood_loss: "Blood loss", complications: "Complications", plan: "Instructions after the operation",
};
export const NOTE_FIELDS = Object.keys(NOTE_LABELS) as NoteField[];
export const NO_NOTE = Object.fromEntries(NOTE_FIELDS.map((field) => [field, ""])) as Record<NoteField, string>;

export const READINGS: { key: Reading; label: string; unit: string; max: number }[] = [
  { key: "bp_systolic", label: "BP upper", unit: "mmHg", max: 300 }, { key: "bp_diastolic", label: "BP lower", unit: "mmHg", max: 200 },
  { key: "pulse", label: "Pulse", unit: "/min", max: 300 }, { key: "respiratory_rate", label: "Breaths", unit: "/min", max: 100 },
  { key: "spo2", label: "SpO2", unit: "%", max: 100 }, { key: "etco2", label: "End-tidal CO2", unit: "mmHg", max: 150 },
];

export function readingsText(row: Partial<Record<Reading, number | null>>): string {
  const pressure = row.bp_systolic != null ? [`BP ${row.bp_systolic}/${row.bp_diastolic}`] : [];
  return [...pressure, ...READINGS.slice(2).flatMap(({ key, label, unit }) => row[key] == null ? [] : [`${label} ${row[key]}${unit === "%" ? "%" : ` ${unit}`}`])].join(", ");
}

export function entryText(row: Entry): string {
  return [readingsText(row), row.text, row.dose].filter(Boolean).join(", ");
}

/** The one checklist that can be confirmed now, or null. The order is the server's: no stage can be skipped. */
export function nextStage(row: Pick<OperationDetail, "status" | "pre_op_done">): Stage | null {
  if (row.status === "booked") return row.pre_op_done ? "sign_in" : "pre_op";
  return row.status === "signed_in" ? "time_out" : row.status === "operating" ? "sign_out" : null;
}

export type Draft = Record<string, { answer: Answer | ""; note: string }>;

/** What still stops confirming a checklist. Only a doctor may send an emergency patient with a required pre-op line not done. */
export function checklistProblem(lines: ChecklistLine[], draft: Draft, stage: Stage, emergencyDoctor: boolean): string {
  for (const line of lines) {
    const { answer = "", note = "" } = draft[line.id] ?? {};
    if (!answer) return "Answer every line.";
    if (answer !== "yes" && !note.trim()) return `Write a note for: ${line.label}`;
    if (answer === "no" && line.is_required && !(stage === "pre_op" && emergencyDoctor)) return `This must be done first: ${line.label}`;
  }
  return "";
}

export const today = (now: number) => new Date(now + 5.75 * 3600_000).toISOString().slice(0, 10);
export function shiftDay(date: string, days: number): string {
  return new Date(Date.parse(`${date}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
}

/** Groups in the order the theatre works: who is inside, today's bookings, then what needs a decision. */
export function groupOperations<T extends { status: OperationStatus; starts_at: string | null }>(rows: T[], date: string): { title: string; rows: T[] }[] {
  const start = Date.parse(`${date}T00:00:00+05:45`);
  const late = (row: T) => row.status === "booked" && row.starts_at !== null && Date.parse(row.starts_at) < start;
  const inside = (row: T) => IN_THEATRE.includes(row.status) || row.status === "recovery";
  return [
    { title: "In theatre and recovery now", rows: rows.filter(inside) },
    { title: "Booked for this day", rows: rows.filter((row) => row.status === "booked" && !late(row)) },
    { title: "Booked earlier and not started", rows: rows.filter(late) },
    { title: "Postponed, waiting for a new time", rows: rows.filter((row) => row.status === "postponed") },
    { title: "Finished or cancelled", rows: rows.filter((row) => row.status === "completed" || row.status === "cancelled") },
  ].filter((group) => group.rows.length > 0);
}
