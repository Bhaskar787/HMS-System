/* Wording and arithmetic for the emergency screens. The system never suggests a level. */

export const LEVELS = [
  { level: 1, name: "Resuscitation", colour: "red" },
  { level: 2, name: "Emergent", colour: "orange" },
  { level: 3, name: "Urgent", colour: "yellow" },
  { level: 4, name: "Less urgent", colour: "green" },
  { level: 5, name: "Non-urgent", colour: "blue" },
] as const;

export function levelLabel(level: number | null): string {
  const found = LEVELS.find((item) => item.level === level);
  return found ? `Level ${found.level} · ${found.name}` : "Not triaged";
}

export const ARRIVAL_MODES = {
  walk_in: "Walked in", ambulance: "Ambulance", police: "Brought by police", referred: "Referred", other: "Other",
} as const;

export const OUTCOMES = {
  discharge: "Discharge", admit: "Request admission", refer: "Refer elsewhere", lama: "Left against advice", death: "Death",
} as const;

export const INCIDENT_TYPES = {
  road_accident: "Road traffic accident", assault: "Assault", sexual_violence: "Sexual violence", self_harm: "Self-harm",
  poisoning: "Poisoning", burn: "Burn", fall: "Fall", workplace: "Workplace injury", brought_dead: "Brought dead", other: "Other",
} as const;

export function formatMinutes(seconds: number): string {
  const minutes = Math.max(0, Math.floor(seconds / 60));
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

type Timed = { arrived_at: string; seen_at: string | null; closed_at?: string | null; due_at: string | null };

/** Waiting time and target status at `now` (server clock), so the board keeps counting between polls. */
export function waitState(visit: Timed, now: number): { waiting: string; seen: boolean; breached: boolean; target: string } {
  const until = visit.seen_at ?? visit.closed_at ?? null;
  const waiting = formatMinutes(((until ? Date.parse(until) : now) - Date.parse(visit.arrived_at)) / 1000);
  if (until || !visit.due_at) return { waiting, seen: Boolean(visit.seen_at), breached: false, target: "" };
  const left = (Date.parse(visit.due_at) - now) / 1000;
  return left < 0
    ? { waiting, seen: false, breached: true, target: `Over target by ${formatMinutes(-left)}` }
    : { waiting, seen: false, breached: false, target: `${formatMinutes(left)} to target` };
}

export function ageText(dob: string | null, estimated: boolean, now: number): string {
  if (!dob) return "age unknown";
  const [year, month, day] = dob.split("-").map(Number);
  const today = new Date(now + 5.75 * 3600_000); // Nepal time, read with the UTC getters
  let months = (today.getUTCFullYear() - year) * 12 + today.getUTCMonth() + 1 - month;
  if (today.getUTCDate() < day) months -= 1;
  const age = months < 1 ? "under 1 month" : months === 1 ? "1 month" : months < 24 ? `${months} months` : `${Math.floor(months / 12)} years`;
  return estimated ? `about ${age}` : age;
}

/** A datetime-local value typed in the hospital, as an exact time (Nepal is always UTC+05:45). */
export function hospitalTimeToIso(value: string): string | null {
  return value ? new Date(`${value}:00+05:45`).toISOString() : null;
}

export function isoToHospitalTime(value: string | null): string {
  return value ? new Date(Date.parse(value) + 5.75 * 3600_000).toISOString().slice(0, 16) : "";
}

/** 1 January of the birth year, marked as an estimate, when only an age is known. */
export function estimatedBirthDate(age: number, now: number): string {
  return `${new Date(now + 5.75 * 3600_000).getUTCFullYear() - age}-01-01`;
}
