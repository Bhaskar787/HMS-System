import { api } from "../../shared/api/client";

export type FreeSlot = {
  id: number;
  practitioner_id: number;
  department_id: number;
  practitioner_name: string;
  department_name: string;
  start_at: string;
  end_at: string;
};

export type Appointment = {
  id: number;
  patient_id: string;
  patient_name: string;
  patient_uhid: string;
  slot: number;
  practitioner_id: number;
  practitioner_name: string;
  department_name: string;
  appointment_date: string;
  start_at: string;
  end_at: string;
  status: string;
  channel: "counter" | "phone" | "online" | "walk_in";
  hold_expires_at: string | null;
  checked_in_at: string | null;
  cancelled_at: string | null;
  cancel_reason: string;
  rescheduled_from: number | null;
  created_at: string;
};

export type PractitionerChoice = {
  id: number;
  name: string;
  designation: string;
  specialty: string;
  department_id: number | null;
  department_name: string | null;
};

export type SchedulingDepartment = { id: number; code: string; name: string; practitioner_count: number };

export const fetchSchedulingDepartments = () => api<SchedulingDepartment[]>("/api/v1/scheduling/departments/");
export const searchPractitioners = (query = "", departmentCode = "") => {
  const params = new URLSearchParams();
  if (query.trim()) params.set("q", query.trim());
  if (departmentCode) params.set("department_code", departmentCode);
  return api<PractitionerChoice[]>(`/api/v1/scheduling/practitioners/${params.size ? `?${params}` : ""}`);
};

export const fetchFreeSlots = (practitionerId: number, date: string) =>
  api<FreeSlot[]>(`/api/v1/scheduling/slots/free/?practitioner_id=${practitionerId}&date=${encodeURIComponent(date)}`);
export const fetchAppointments = (filters: { patient_id?: string; date?: string; practitioner_id?: string; department_code?: string; status?: string; patient_q?: string } = {}) => {
  const query = new URLSearchParams(filters).toString();
  return api<Appointment[]>(`/api/v1/scheduling/appointments/${query ? `?${query}` : ""}`);
};
export const fetchAppointment = (id: number) => api<Appointment>(`/api/v1/scheduling/appointments/${id}/`);
export const bookAppointment = (data: { patient_id: string; slot_id: number; channel?: Appointment["channel"] }) =>
  api<Appointment>("/api/v1/scheduling/appointments/", { method: "POST", body: JSON.stringify(data) });
export const confirmAppointment = (id: number) => appointmentAction(id, "confirm");
export const checkInAppointment = (id: number) => appointmentAction(id, "check-in");
export const markNoShow = (id: number) => appointmentAction(id, "no-show");
export const startConsultation = (id: number) => appointmentAction(id, "start-consultation");
export const completeAppointment = (id: number) => appointmentAction(id, "complete");
export const cancelAppointment = (id: number, reason: string) =>
  api<Appointment>(`/api/v1/scheduling/appointments/${id}/cancel/`, { method: "POST", body: JSON.stringify({ reason }) });
export const rescheduleAppointment = (id: number, slotId: number) =>
  api<Appointment>(`/api/v1/scheduling/appointments/${id}/reschedule/`, {
    method: "POST",
    body: JSON.stringify({ slot_id: slotId }),
  });

function appointmentAction(id: number, action: string) {
  return api<Appointment>(`/api/v1/scheduling/appointments/${id}/${action}/`, { method: "POST" });
}
