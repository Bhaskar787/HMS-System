import type { RoleAssignment } from "./api";

export type AssignmentStatus = "active" | "future-dated" | "expired" | "revoked";

function kathmanduDate() {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return `${values.year}-${values.month}-${values.day}`;
}

export function assignmentStatus(assignment: RoleAssignment, today = kathmanduDate()): AssignmentStatus {
  if (assignment.revoked_at) return "revoked";
  if (assignment.valid_from > today) return "future-dated";
  if (assignment.valid_to && assignment.valid_to < today) return "expired";
  return "active";
}

const SAFE_METADATA_KEYS = ["role", "scope", "department", "method", "requirement"] as const;

export function safeEventMetadata(metadata: Record<string, unknown>): string[] {
  return SAFE_METADATA_KEYS.flatMap((key) => {
    const value = metadata[key];
    if (value === undefined || value === null) return [];
    const rendered = Array.isArray(value) ? value.filter((item) => typeof item === "string").join(", ") : String(value);
    return rendered ? [`${key.replaceAll("_", " ")}: ${rendered}`] : [];
  });
}

export function permissionGrantLabel(code: string): string {
  if (code === "portal.recover_account") return "Authorize in-person portal recovery";
  if (code === "appointments.manage_own_setup") return "Manage own practitioner setup";
  if (code === "registration.grant_patient_access") return "Grant patient department access";
  if (code === "registration.revoke_patient_access") return "Revoke patient department access";
  const action = code.split(".").at(-1);
  if (action === "read") return "Read";
  if (action === "write") return "Write (create and update)";
  if (action === "approve") return "Approve";
  const words = (action ?? code).replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
