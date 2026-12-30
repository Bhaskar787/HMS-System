export function patientSexLabel(sex: string) {
  return ({ M: "Male", F: "Female", O: "Other", U: "Unknown" } as Record<string, string>)[sex] ?? "Unknown";
}

export function patientIdentifierLabel(kind: string) {
  return ({
    citizenship: "Citizenship certificate",
    national_id: "National ID",
    passport: "Passport",
    hib: "Health Insurance Board number",
    ssf: "Social Security Fund ID",
    corporate: "Corporate employee ID",
    legacy: "Legacy hospital ID",
  } as Record<string, string>)[kind] ?? kind.replaceAll("_", " ");
}

export function patientDate(value: string | null) {
  if (!value) return "Not recorded";
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const [year, month, day] = value.split("-").map(Number);
    return new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Kathmandu" })
      .format(new Date(Date.UTC(year, month - 1, day, 6)));
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Not recorded";
  return new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Kathmandu" })
    .format(parsed);
}

export function patientDateTime(value: string | null) {
  if (!value) return "Not recorded";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Not recorded";
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kathmandu",
  }).format(parsed);
}
