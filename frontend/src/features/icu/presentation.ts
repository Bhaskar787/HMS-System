import type { Vitals } from "../emr/api";
import type { Entry, Flowsheet, GcsField, Hour, Sofa, SofaPart, UnitKind, VentilatorField } from "./api";

/* Wording for the intensive care screens. Nothing here scores, judges or advises: staff choose every number. */

export const UNIT_KINDS: Record<UnitKind, string> = { icu: "ICU", hdu: "HDU" };
export const VENTILATOR: { key: VentilatorField; label: string; unit: string }[] = [
  { key: "fio2", label: "FiO2", unit: "%" }, { key: "peep", label: "PEEP", unit: "cmH2O" }, { key: "tidal_volume", label: "Tidal volume", unit: "ml" },
  { key: "set_rate", label: "Set rate", unit: "/min" }, { key: "pressure_support", label: "Pressure support", unit: "cmH2O" }, { key: "peak_pressure", label: "Peak pressure", unit: "cmH2O" },
];
export const GCS: { key: GcsField; label: string; max: number }[] = [
  { key: "gcs_eye", label: "Eyes", max: 4 }, { key: "gcs_verbal", label: "Speech", max: 5 }, { key: "gcs_motor", label: "Movement", max: 6 },
];
export const SOFA: { key: SofaPart; label: string }[] = [
  { key: "respiration", label: "Breathing" }, { key: "coagulation", label: "Coagulation" }, { key: "liver", label: "Liver" },
  { key: "cardiovascular", label: "Heart and circulation" }, { key: "nervous_system", label: "Nervous system" }, { key: "kidney", label: "Kidneys" },
];
export type VitalField = "bp_systolic" | "bp_diastolic" | "pulse" | "respiratory_rate" | "temperature_c" | "spo2";
export const VITALS: { key: VitalField; label: string; unit: string; step?: string }[] = [
  { key: "bp_systolic", label: "BP upper", unit: "mmHg" }, { key: "bp_diastolic", label: "BP lower", unit: "mmHg" }, { key: "pulse", label: "Pulse", unit: "/min" },
  { key: "respiratory_rate", label: "Breaths", unit: "/min" }, { key: "temperature_c", label: "Temp", unit: "°C", step: "0.1" }, { key: "spo2", label: "SpO2", unit: "%" },
];

export function vitalsText(row: Vitals): string {
  return [
    row.bp_systolic !== null && `BP ${row.bp_systolic}/${row.bp_diastolic}`, row.pulse !== null && `Pulse ${row.pulse}`, row.respiratory_rate !== null && `Breaths ${row.respiratory_rate}`,
    row.temperature_c !== null && `Temp ${row.temperature_c} °C`, row.spo2 !== null && `SpO2 ${row.spo2}%`,
    row.weight_kg !== null && `Weight ${row.weight_kg} kg`, row.height_cm !== null && `Height ${row.height_cm} cm`,
  ].filter(Boolean).join(", ");
}

export function ventilatorText(row: Entry): string {
  if (!row.ventilator_mode) return "";
  return [row.ventilator_mode, ...VENTILATOR.flatMap(({ key, label, unit }) => row[key] === null ? [] : [`${label} ${row[key]}${unit === "%" ? "%" : ` ${unit}`}`])].join(", ");
}

/** The three parts are always shown. Without a testable speech there is no total. */
export function gcsText(row: Entry): string {
  if (row.gcs_eye === null) return "";
  const parts = `E${row.gcs_eye} V${row.verbal_not_testable ? " not testable" : row.gcs_verbal} M${row.gcs_motor}`;
  return row.gcs_total === null ? `${parts}, no total` : `${parts}, total ${row.gcs_total}`;
}

export function sofaText(row: Sofa): string {
  if (row.total !== null) return `SOFA ${row.total}`;
  return `SOFA not complete, ${SOFA.filter(({ key }) => row[key] !== null).length} of ${SOFA.length} parts`;
}

export const hoursText = (count: number) => count === 1 ? "1 hour without vitals" : `${count} hours without vitals`;
export const signed = (value: number) => value > 0 ? `+${value}` : String(value);

/** What the chart says about an hour with no vitals: a gap must never look like a quiet hour. */
export function hourState(row: Hour, now: string): "missing" | "outside" | "later" | "current" | "charted" | "partial" {
  if (row.vitals.some((vitals) => !vitals.corrected)) return "charted";
  if (row.is_missing) return "missing";
  const start = Date.parse(row.hour), at = Date.parse(now);
  if (start > at) return "later";
  if (!row.in_unit) return "outside";
  return at < start + 3600_000 ? "current" : "partial";
}
export const HOUR_STATES = { missing: "No vitals", outside: "Not in the unit", later: "", current: "Not yet", charted: "", partial: "Part of the hour" };

/** The vitals that count now for an entry: a ward nurse may have corrected them since. */
export function currentVitals(sheet: Pick<Flowsheet, "hours">, id: number | null): Vitals | null {
  const all = sheet.hours.flatMap((hour) => hour.vitals);
  let found = all.find((row) => row.id === id) ?? null;
  for (let next = found; next; next = all.find((row) => row.corrects_id === found!.id) ?? null) found = next;
  return found;
}
