import type { Appointment } from "./api";

/** The words staff see for each status, shared by the home screen and the appointment list. */
export const appointmentStatusLabels: Record<string, string> = {
  held: "Awaiting payment", booked: "Booked", checked_in: "Arrived", in_consultation: "With doctor", completed: "Finished",
  no_show: "Did not come", cancelled: "Cancelled", expired: "Expired", rescheduled: "Moved to another time",
};
export const appointmentStatusLabel = (status: string) => appointmentStatusLabels[status] ?? status.replaceAll("_", " ");

/** Presentation of the existing scheduling transitions. The server authorizes each action. */
export function appointmentActions(item: Pick<Appointment, "status" | "can_treat" | "can_mark_no_show" | "can_check_in">,
  canWrite: boolean, canTreat: boolean) {
  const booked = item.status === "booked";
  return {
    reschedule: canWrite && booked,
    cancel: canWrite && (booked || item.status === "held"),
    checkIn: canWrite && booked && item.can_check_in,
    noShow: canWrite && booked && item.can_mark_no_show,
    start: canTreat && Boolean(item.can_treat) && item.status === "checked_in",
    complete: canTreat && Boolean(item.can_treat) && item.status === "in_consultation",
  };
}
