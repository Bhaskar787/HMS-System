export function patientSexLabel(sex: string) {
  return ({ M: "Male", F: "Female", O: "Other", U: "Unknown" } as Record<string, string>)[sex] ?? "Unknown";
}

export function patientDate(value: string | null) {
  if (!value) return "Not recorded";
  const [year, month, day] = value.slice(0, 10).split("-").map(Number);
  if (!year || !month || !day) return "Not recorded";
  return new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Kathmandu" })
    .format(new Date(Date.UTC(year, month - 1, day, 6)));
}
