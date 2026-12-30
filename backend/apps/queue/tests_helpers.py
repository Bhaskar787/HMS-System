"""Authorized doctor scopes for service-level queue tests."""
from apps.identity.models import PractitionerProfile
from apps.queue import services
from apps.queue.authorization import QueueScope


def doctor_scope(practitioner_id):
    staff = PractitionerProfile.objects.select_related("staff").get(pk=practitioner_id).staff
    return QueueScope(staff.user_id, staff.facility_id, staff.department_id, "emr.write")


def call_next(practitioner_id, facility, now=None):
    return services.call_next(practitioner_id, facility, now, scope=doctor_scope(practitioner_id))


def doctor_queue(practitioner_id, facility, now=None):
    return services.doctor_queue(practitioner_id, facility, now, scope=doctor_scope(practitioner_id))


def start_consultation(ticket_id, practitioner_id, now=None):
    return services.start_consultation(ticket_id, practitioner_id, now, scope=doctor_scope(practitioner_id))


def complete(ticket_id, practitioner_id, now=None):
    return services.complete(ticket_id, practitioner_id, now, scope=doctor_scope(practitioner_id))


def send_back(ticket_id, practitioner_id):
    return services.send_back(ticket_id, practitioner_id, scope=doctor_scope(practitioner_id))
