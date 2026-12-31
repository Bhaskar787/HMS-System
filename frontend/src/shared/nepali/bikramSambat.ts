import { BS_ANCHOR_AD_ISO, BS_MAX_YEAR, BS_MIN_YEAR, BS_MONTH_DAYS } from "./bsCalendarData";
export { BS_MAX_YEAR, BS_MIN_YEAR };

export type BsDate = { year: number; month: number; day: number };

export const BS_MONTH_NAMES_EN = [
  "Baisakh", "Jestha", "Ashadh", "Shrawan", "Bhadra", "Ashwin",
  "Kartik", "Mangsir", "Poush", "Magh", "Falgun", "Chaitra",
] as const;

export const BS_MONTH_NAMES_NE = [
  "बैशाख", "जेठ", "असार", "साउन", "भदौ", "असोज",
  "कात्तिक", "मंसिर", "पुष", "माघ", "फागुन", "चैत्र",
] as const;

export const BS_WEEKDAYS_EN = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"] as const;
export const BS_WEEKDAYS_NE = ["आइत", "सोम", "मंगल", "बुध", "बिही", "शुक्र", "शनि"] as const;

const NEPALI_DIGITS = ["०", "१", "२", "३", "४", "५", "६", "७", "८", "९"] as const;
const MS_PER_DAY = 86_400_000;

function parseIsoUtc(iso: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec((iso || "").trim());
  if (!m) return null;
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  const utc = Date.UTC(year, month - 1, day);
  const check = new Date(utc);
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month - 1 || check.getUTCDate() !== day) {
    return null;
  }
  return utc;
}

function formatUtcIso(utcMs: number): string {
  const d = new Date(utcMs);
  const y = String(d.getUTCFullYear()).padStart(4, "0");
  const m = String(d.getUTCMonth() + 1).padStart(2, "0");
  const day = String(d.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

const ANCHOR_UTC = parseIsoUtc(BS_ANCHOR_AD_ISO)!;

export function toNepaliDigits(input: string | number): string {
  return String(input).replace(/\d/g, (ch) => NEPALI_DIGITS[Number(ch)]);
}

export function daysInBsMonth(year: number, month: number): number {
  const months = BS_MONTH_DAYS[year];
  if (!months || month < 1 || month > 12) return 0;
  return months[month - 1];
}

export function isValidBsDate(year: number, month: number, day: number): boolean {
  if (year < BS_MIN_YEAR || year > BS_MAX_YEAR) return false;
  const dim = daysInBsMonth(year, month);
  return dim > 0 && day >= 1 && day <= dim;
}

export function adIsoToBs(adIso: string): BsDate | null {
  const targetUtc = parseIsoUtc(adIso);
  if (targetUtc === null) return null;
  let remaining = Math.round((targetUtc - ANCHOR_UTC) / MS_PER_DAY);
  if (remaining < 0) return null;

  for (let year = BS_MIN_YEAR; year <= BS_MAX_YEAR; year++) {
    const months = BS_MONTH_DAYS[year];
    const yearDays = months.reduce((sum, n) => sum + n, 0);
    if (remaining >= yearDays) {
      remaining -= yearDays;
      continue;
    }
    for (let m = 1; m <= 12; m++) {
      const mDays = months[m - 1];
      if (remaining < mDays) {
        return { year, month: m, day: remaining + 1 };
      }
      remaining -= mDays;
    }
  }
  return null;
}

export function bsToAdIso(year: number, month: number, day: number): string | null {
  if (!isValidBsDate(year, month, day)) return null;
  let offsetDays = 0;
  for (let y = BS_MIN_YEAR; y < year; y++) {
    for (const d of BS_MONTH_DAYS[y]) offsetDays += d;
  }
  const months = BS_MONTH_DAYS[year];
  for (let m = 1; m < month; m++) {
    offsetDays += months[m - 1];
  }
  offsetDays += day - 1;
  return formatUtcIso(ANCHOR_UTC + offsetDays * MS_PER_DAY);
}

export function bsMonthFirstWeekday(year: number, month: number): number {
  const adIso = bsToAdIso(year, month, 1);
  if (!adIso) return 0;
  const utc = parseIsoUtc(adIso);
  return utc === null ? 0 : new Date(utc).getUTCDay();
}

export function todayAdIso(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kathmandu" });
}

export function formatBsDate(adIso: string, locale: "en" | "ne" = "en", includeMonthName = true): string {
  const bs = adIsoToBs(adIso);
  if (!bs) return adIso || "—";
  const mm = String(bs.month).padStart(2, "0");
  const dd = String(bs.day).padStart(2, "0");
  if (locale === "ne") {
    const base = `${toNepaliDigits(bs.year)}-${toNepaliDigits(mm)}-${toNepaliDigits(dd)} बि.सं.`;
    return includeMonthName ? `${base} (${toNepaliDigits(bs.day)} ${BS_MONTH_NAMES_NE[bs.month - 1]} ${toNepaliDigits(bs.year)})` : base;
  }
  const base = `${bs.year}-${mm}-${dd} BS`;
  return includeMonthName ? `${base} (${bs.day} ${BS_MONTH_NAMES_EN[bs.month - 1]})` : base;
}

export function bsFiscalYearForAd(adIso: string): string {
  const bs = adIsoToBs(adIso);
  if (!bs) return "";
  const startYear = bs.month >= 4 ? bs.year : bs.year - 1;
  return `${startYear}-${String((startYear + 1) % 100).padStart(2, "0")}`;
}

export function bsPeriodForAd(adIso: string): string {
  const bs = adIsoToBs(adIso);
  if (!bs) return "";
  return `${bs.year}${String(bs.month).padStart(2, "0")}`;
}
