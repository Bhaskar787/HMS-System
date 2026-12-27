export const portalActions = (actions: string[] | undefined) =>
  (actions || []).filter((action): action is "suspend" | "restore" => action === "suspend" || action === "restore");

export const canRecordConsent = (kind: string, attested: boolean, busy: boolean) =>
  ["treatment_and_data", "portal_link"].includes(kind) && attested && !busy;

export const canWithdrawConsent = (withdrawnAt: string | null) => withdrawnAt === null;
