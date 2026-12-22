/** Safe messages for portal service and authorization failures. */
export function portalFailureMessage(status: number): string | null {
  if (status >= 500) return "This patient portal service is temporarily unavailable. Please contact the hospital.";
  if (status === 403) return "This patient portal action is currently unavailable or you do not have access.";
  return null;
}

export function patientPortalOptions(capabilities: { portal_available: boolean; registration_available: boolean; booking_available: boolean }) {
  return {
    signIn: capabilities.portal_available,
    register: capabilities.portal_available && capabilities.registration_available,
    link: capabilities.portal_available && capabilities.registration_available,
    book: capabilities.portal_available && capabilities.booking_available,
  };
}

export function portalAppointmentActions(
  item: { status: string; demo_confirmation_enabled: boolean },
  capabilities: { portal_available: boolean; online_confirmation_available: boolean } | null,
) {
  return {
    cancel: Boolean(capabilities?.portal_available && ["held", "booked"].includes(item.status)),
    confirmDemo: Boolean(capabilities?.portal_available && capabilities.online_confirmation_available &&
      item.demo_confirmation_enabled && item.status === "held"),
  };
}
