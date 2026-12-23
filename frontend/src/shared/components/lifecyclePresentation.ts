export function matchesLifecycleFilter(active: boolean, filter: string) {
  return filter === "all" || (filter === "active" && active) || (filter === "inactive" && !active);
}

export function canConfirmLifecycle(input: {
  busy: boolean; blocked: boolean; validReason: boolean; requiresPassword: boolean;
  password: string; permanent: boolean; confirmation: string; confirmationText: string;
}) {
  return !input.busy && !input.blocked && input.validReason &&
    (!input.requiresPassword || Boolean(input.password)) &&
    (!input.permanent || input.confirmation === input.confirmationText);
}

export function staffLifecycleMenu<T extends string>(actions: readonly T[] | undefined): T[] {
  return (actions ?? []).filter(action => ["suspend", "reactivate", "depart"].includes(action));
}

export function scheduleLifecycleMenu<T extends string>(kind: "schedule" | "slot", actions: readonly T[] | undefined): T[] {
  const permitted = kind === "schedule" ? ["deactivate", "restore"] : ["block", "unblock"];
  return (actions ?? []).filter(action => permitted.includes(action));
}
