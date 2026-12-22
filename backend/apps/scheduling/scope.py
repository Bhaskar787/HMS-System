"""Resolve scheduling authority once and recheck it inside mutations."""
from dataclasses import dataclass

from rest_framework.exceptions import PermissionDenied

from apps.identity.access import (
    department_for_request, department_scope_is_valid, facility_for_request, user_has_permission,
)
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.identity.selectors import active_role_assignments


@dataclass(frozen=True)
class SchedulingScope:
    facility_id: int
    department_id: int | None = None
    practitioner_id: int | None = None
    patient_id: object = None
    actor: object = None
    permission: str = ""
    request: object = None


def staff_scope(request, permission="appointments.write", *, own_practitioner=False):
    facility = facility_for_request(request)
    if not facility or not department_scope_is_valid(request):
        raise PermissionDenied("Select an authorized facility and department.")
    department = department_for_request(request)
    explicit_department = bool(request.headers.get("X-Department-Code") or request.GET.get("department"))
    if not explicit_department and user_has_permission(request.user, permission, facility=facility):
        department = None
    if not user_has_permission(request.user, permission, facility=facility, department=department):
        raise PermissionDenied("No scheduling permission for this scope.")
    practitioner_id = None
    if own_practitioner:
        practitioner_id = PractitionerProfile.objects.filter(
            staff__user=request.user, staff__facility=facility, staff__status=StaffProfile.Status.ACTIVE,
        ).values_list("pk", flat=True).first()
        if practitioner_id is None:
            raise PermissionDenied("An assigned practitioner is required.")
    return SchedulingScope(facility.pk, department.pk if department else None,
                           practitioner_id, actor=request.user, permission=permission, request=request)


def patient_scope(account, request=None):
    return SchedulingScope(account.patient.registered_facility_id, patient_id=account.patient_id,
                           actor=account.user, permission="patient", request=request)


def validate_scope(scope, *, facility_id, department_id, practitioner_id, patient_id):
    from apps.core.models import Department, Facility
    from apps.patients.models import Patient
    from apps.portal.models import PatientAccount

    if not scope or scope.facility_id != facility_id:
        raise PermissionDenied("Appointment is outside your authorized facility.")
    if scope.department_id is not None and scope.department_id != department_id:
        raise PermissionDenied("Appointment is outside your authorized department.")
    if scope.practitioner_id is not None and scope.practitioner_id != practitioner_id:
        raise PermissionDenied("Appointment is outside your authorized practitioner scope.")
    if scope.patient_id is not None and str(scope.patient_id) != str(patient_id):
        raise PermissionDenied("Appointment is outside your authorized patient scope.")
    if scope.permission == "patient":
        from django.conf import settings
        allowed = PatientAccount.objects.filter(user=scope.actor, patient_id=patient_id,
            is_active=True, is_verified=True, phone_verified_at__isnull=False,
            user__is_active=True, user__is_superuser=False, user__staff_profile__isnull=True,
            patient__registered_facility_id=facility_id, patient__status=Patient.Status.ACTIVE,
            patient__is_restricted=False, patient__registered_facility__is_active=True,
            patient__registered_facility__code=settings.PORTAL_FACILITY_CODE).exists()
    elif scope.actor is not None:
        from django.contrib.auth import get_user_model
        actor = get_user_model().objects.filter(pk=scope.actor.pk, is_active=True).first()
        facility = Facility.objects.filter(pk=facility_id, is_active=True).first()
        department = Department.objects.filter(pk=scope.department_id, facility_id=facility_id,
            is_active=True).first() if scope.department_id is not None else None
        allowed = bool(actor and facility and (scope.department_id is None or department) and
            user_has_permission(actor, scope.permission, facility=facility, department=department))
        if scope.practitioner_id is not None:
            allowed = allowed and PractitionerProfile.objects.filter(pk=scope.practitioner_id,
                staff__user=scope.actor, staff__facility_id=facility_id, staff__status=StaffProfile.Status.ACTIVE).exists()
            if scope.permission == "emr.write" and actor:
                from django.db.models import Q
                allowed = allowed and active_role_assignments(actor).filter(
                    facility_id=facility_id, group__name="Doctor"
                ).filter(Q(department__isnull=True) | Q(department_id=department_id)).exists()
    else:
        allowed = False
    if not allowed:
        raise PermissionDenied("Scheduling authorization is no longer valid.")
