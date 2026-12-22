export function passwordsMatch(password: string, confirmation: string): boolean {
  return password === confirmation;
}

export function staffAccountLabel(state: string | undefined, active: boolean, pending: boolean): string {
  const labels: Record<string, string> = {
    pending_activation: "Pending activation", active: "Active",
    password_setup_required: "Password setup required", suspended: "Suspended",
    invitation_expired: "Invitation expired", email_delivery_failed: "Email delivery failed",
  };
  return (state && labels[state]) || (!active ? "Suspended" : pending ? "Password setup required" : "Active");
}
