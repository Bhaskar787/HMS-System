"""Facility and performing-department authorization for analyzer transport."""
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from apps.core.models import Department, Facility, FacilityModule
from apps.identity.access import facility_for_request
from apps.identity.models import PractitionerProfile, RolePermission, StaffProfile
from apps.identity.selectors import active_role_assignments
from apps.identity.sessions import validate_session
from apps.scheduling.services import _share_lock

from .order_access import require_synthetic_environment
from .selectors import performing_departments

CONFIGURE = "analyzers.configure"
APPROVE = "analyzers.approve_profile"


def require_analyzer_environment(request):
    if not settings.ANALYZER_SYNTHETIC_INTAKE_ENABLED:
        raise PermissionDenied("Synthetic analyzer access is unavailable.")
    require_synthetic_environment(request)


def operating_scope(facility_id, department_id):
    """Lock live scope in a fixed order, before locking an instrument."""
    _share_lock(Facility, facility_id)
    facility = Facility.objects.filter(pk=facility_id, is_active=True).first()
    if facility is None:
        raise PermissionDenied("The analyzer scope is unavailable.")
    flags = FacilityModule.objects.filter(facility=facility, module_id__in=("analyzers", "laboratory"))
    for key in flags.order_by("module_id").values_list("pk", flat=True):
        _share_lock(FacilityModule, key)
    if flags.filter(is_enabled=True).count() != 2:
        raise PermissionDenied("The analyzer scope is unavailable.")
    _share_lock(Department, department_id)
    department = performing_departments(facility).filter(pk=department_id).first()
    if department is None:
        raise PermissionDenied("The analyzer scope is unavailable.")
    return facility, department


@dataclass(frozen=True)
class StaffScope:
    facility: Facility
    department: Department
    practitioner: PractitionerProfile | None


def staff_scope(request, permission, *, query_fields=()):
    require_analyzer_environment(request)
    if not request.auth:
        raise AuthenticationFailed("A current staff session is required.")
    facility = facility_for_request(request)
    code = request.headers.get("X-Department-Code")
    if request.query_params.keys() - {"page", "page_size", *query_fields} or not facility or not code:
        raise PermissionDenied("Select an authorized analyzer facility and performing department.")
    department_id = performing_departments(facility).filter(code=code).values_list("pk", flat=True).first()
    if department_id is None:
        raise PermissionDenied("Select an authorized analyzer facility and performing department.")
    practitioner = None
    if permission == APPROVE:
        practitioner = PractitionerProfile.objects.filter(staff__user=request.user, staff__facility=facility).first()
        if practitioner:
            _share_lock(PractitionerProfile, practitioner.pk)
            practitioner.refresh_from_db()
        if (not practitioner or practitioner.council != PractitionerProfile.Council.NMC
                or not practitioner.registration_no.strip()
                or (practitioner.valid_until and practitioner.valid_until < timezone.localdate())):
            raise PermissionDenied("Current Pathologist registration is required.")
    facility, department = operating_scope(facility.pk, department_id)
    staff = StaffProfile.objects.filter(user=request.user, facility=facility).first()
    if not staff:
        raise PermissionDenied("Active facility staff is required.")
    # A lifecycle writer can own the staff lock while waiting on another scope.
    staff = StaffProfile.objects.select_for_update(no_key=True, nowait=True).get(pk=staff.pk)
    _share_lock(get_user_model(), request.user.pk)
    request.user.refresh_from_db()
    validate_session(request.user, request.auth, "staff", request=request)
    if staff.status != StaffProfile.Status.ACTIVE or (practitioner and practitioner.staff_id != staff.pk):
        raise PermissionDenied("Active facility staff is required.")
    assignments = active_role_assignments(request.user).filter(facility=facility).filter(
        Q(department__isnull=True) | Q(department=department),
    )
    if permission == APPROVE:
        assignments = assignments.filter(group__name="Pathologist")
    for row in assignments.order_by("pk"):
        _share_lock(type(row), row.pk)
    grants = RolePermission.objects.filter(group_id__in=assignments.values("group_id"),
                                           permission__code=permission)
    for key in grants.order_by("pk").values_list("pk", flat=True):
        _share_lock(RolePermission, key)
    if not grants.exists():
        raise PermissionDenied("An explicit scoped analyzer grant is required.")
    return StaffScope(facility, department, practitioner)
