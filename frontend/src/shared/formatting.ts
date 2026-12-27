const kathmandu = { timeZone: "Asia/Kathmandu", calendar: "gregory", numberingSystem: "latn" } as const;

export function formatHospitalDateTime(value: string): string {
  return new Intl.DateTimeFormat("en-GB", { ...kathmandu, dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

export function formatHospitalTime(value: string): string {
  return new Intl.DateTimeFormat("en-GB", { ...kathmandu, timeStyle: "short" }).format(new Date(value));
}
