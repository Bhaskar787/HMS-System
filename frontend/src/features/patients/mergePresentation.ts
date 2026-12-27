export function canReviewDuplicates(permissions: string[]) {
  return permissions.includes("registration.review_duplicates") || permissions.includes("registration.merge_patient")
    || permissions.includes("registration.read_merge_history");
}

// A synchronous gate also covers multiple submissions before React renders.
export function beginSubmission(gate: { current: boolean }) {
  if (gate.current) return false;
  gate.current = true;
  return true;
}
