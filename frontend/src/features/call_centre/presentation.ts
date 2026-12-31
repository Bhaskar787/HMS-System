/* Wording for the call centre screens. */

export const PURPOSES = {
  appointment: "Appointment", doctor_times: "Doctor times", services: "Services and prices",
  report_ready: "Whether a report is ready", complaint: "Complaint", other: "Other",
} as const;
export const RELATIONS = { self: "The patient", relative: "Relative or friend", other: "Someone else" } as const;
export const OUTCOMES = {
  answered: "Question answered", booked: "Appointment booked", passed_on: "Passed to another department",
  not_reached: "Could not reach the caller", not_needed: "No longer needed",
} as const;
export const EVENTS = {
  logged: "Call logged", reached: "Called back and spoke", no_answer: "Called back, no answer",
  assigned: "Assigned", linked: "Linked to a patient", booked: "Appointment booked",
} as const;

export type Outcome = keyof typeof OUTCOMES;

/** Today on the hospital's calendar, as the date fields expect it. */
export function hospitalDay(now = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

export function dayText(day: string): string {
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" }).format(new Date(`${day}T00:00:00Z`));
}

/** When the caller expects to hear from us, compared with today. */
export function dueState(day: string | null, today: string): { text: string; late: boolean } {
  if (!day) return { text: "", late: false };
  if (day < today) return { text: `Overdue since ${dayText(day)}`, late: true };
  return { text: day === today ? "Call back today" : `Call back on ${dayText(day)}`, late: false };
}

/** The ways a call can be closed by hand; booking closes it by itself. */
export function closingOutcomes(reached: boolean): Outcome[] {
  return reached ? ["answered", "passed_on", "not_needed"] : ["not_reached"];
}

export function sessionText(session: { start: string; end: string; walk_in: boolean; room: string }): string {
  return `${session.start.slice(0, 5)} to ${session.end.slice(0, 5)}${session.walk_in ? ", walk-in tokens" : ""}${session.room ? `, ${session.room}` : ""}`;
}
