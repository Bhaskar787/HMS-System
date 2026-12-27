"""Queue operations use explicit HMS staff grants and the shared patient privacy policy."""
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

from apps.core.models import Department, Facility, FacilityModule
from apps.core.modules import is_module_enabled
from apps.identity.access import (
    department_for_request, department_scope_is_valid, facility_for_request,
    granted_permission_codes,
)
from apps.identity.lifecycle_services import lock_active_scope
from apps.identity.models import StaffProfile
from apps.patients.selectors import patients_in_department, visible_patient_queryset


@dataclass(frozen=True)
class QueueScope:
    actor_id: int
    facility_id: int
    department_id: int | None
    permission: str


def _denied():
    raise PermissionDenied("No queue authority for this scope.")


def _actor(actor_id, facility_id, *, lock=False):
    from apps.scheduling.services import _share_lock
    if lock:
        _share_lock(get_user_model(), actor_id)
    user = get_user_model().objects.filter(pk=actor_id, is_active=True).first()
    staff = StaffProfile.objects.filter(
        user_id=actor_id, facility_id=facility_id, status=StaffProfile.Status.ACTIVE
    ).first()
    if not user or not staff:
        _denied()
    if lock:
        _share_lock(StaffProfile, staff.pk)
        staff.refresh_from_db()
        if staff.status != StaffProfile.Status.ACTIVE or staff.facility_id != facility_id:
            _denied()
    return user


def _lock_grants(user, facility, permission):
    from apps.identity.models import RoleAssignment, RolePermission
    from apps.identity.selectors import active_role_assignments
    from apps.scheduling.services import _share_lock
    assignments = list(active_role_assignments(user).filter(facility=facility).order_by("pk"))
    for assignment in assignments:
        _share_lock(RoleAssignment, assignment.pk)
    for grant_id in RolePermission.objects.filter(
        group_id__in={a.group_id for a in assignments}, permission__code=permission
    ).order_by("pk").values_list("pk", flat=True):
        _share_lock(RolePermission, grant_id)


def queue_scope(request, permission):
    facility = facility_for_request(request)
    if not facility or not department_scope_is_valid(request):
        _denied()
    user = _actor(request.user.pk, facility.pk)
    if not is_module_enabled(facility, "queue"):
        _denied()
    wide = permission in granted_permission_codes(user, facility=facility, explicit_only=True)
    explicit = bool(request.headers.get("X-Department-Code") or request.GET.get("department"))
    department = department_for_request(request) if explicit or not wide else None
    if not wide and not department:
        _denied()
    scope = QueueScope(user.pk, facility.pk, department.pk if department else None, permission)
    if department:
        authorize_department(scope, department)
    elif not wide:
        _denied()
    return scope


def authorize_department(scope, department, *, lock=False):
    if not scope or not department or department.facility_id != scope.facility_id:
        _denied()
    if scope.department_id is not None and scope.department_id != department.pk:
        _denied()
    facility = Facility.objects.filter(pk=scope.facility_id, is_active=True).first()
    if not facility or not Department.objects.filter(
        pk=department.pk, facility=facility, is_active=True
    ).exists():
        _denied()
    if lock:
        lock_active_scope(facility, department)
        from apps.scheduling.services import _share_lock
        modules = {"queue", scope.permission.split(".")[0]}
        flags = list(FacilityModule.objects.filter(facility=facility, module_id__in=modules).order_by("module_id"))
        if len(flags) != len(modules):
            _denied()
        for flag in flags:
            _share_lock(FacilityModule, flag.pk)
    user = _actor(scope.actor_id, facility.pk, lock=lock)
    if lock:
        _lock_grants(user, facility, scope.permission)
    if not is_module_enabled(facility, "queue") or not is_module_enabled(facility, scope.permission.split(".")[0]):
        _denied()
    # A facility-wide scope must still have a facility-wide grant on recheck.
    grant_department = department if scope.department_id is not None else None
    if scope.permission not in granted_permission_codes(
        user, facility=facility, department=grant_department, explicit_only=True
    ):
        _denied()
    return user, facility


def scoped_departments(scope):
    qs = Department.objects.filter(facility_id=scope.facility_id, facility__is_active=True, is_active=True)
    return qs.filter(pk=scope.department_id) if scope.department_id is not None else qs


def queue_patients(scope, department):
    user, facility = authorize_department(scope, department)
    patients = visible_patient_queryset(facility)
    if scope.permission in granted_permission_codes(user, facility=facility, explicit_only=True):
        return patients
    return patients_in_department(patients, facility=facility, department=department)


def doctor_authority(scope, practitioner_id, department, *, lock=False):
    """Authorize the current doctor's own queue, without granting directory access."""
    from apps.identity.models import PractitionerProfile
    from apps.identity.selectors import active_role_assignments
    from apps.scheduling.services import _lock_practitioner
    from django.utils import timezone

    if not scope or scope.permission != "emr.write":
        _denied()
    if lock:
        _lock_practitioner(practitioner_id)
    user, facility = authorize_department(scope, department, lock=lock)
    practitioner = PractitionerProfile.objects.select_related("staff").filter(
        pk=practitioner_id, staff__user=user, staff__facility=facility,
        staff__status=StaffProfile.Status.ACTIVE,
    ).first()
    if not practitioner:
        _denied()
    if practitioner.valid_until and practitioner.valid_until < timezone.localdate():
        _denied()
    roles = active_role_assignments(user).filter(facility=facility, group__name="Doctor").filter(
        Q(department__isnull=True) | Q(department=department))
    if not roles.exists():
        _denied()
    # Recheck the permission after locking assignments and permission rows.
    if scope.permission not in granted_permission_codes(user, facility=facility,
            department=department if scope.department_id is not None else None, explicit_only=True):
        _denied()
    return practitioner
