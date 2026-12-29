from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.core.models import Department, Facility, FacilityModule
from apps.core.modules import is_module_enabled
from apps.identity.access import department_for_request, department_scope_is_valid, facility_for_request
from apps.identity.models import PractitionerProfile, RoleAssignment, RolePermission, StaffProfile
from apps.identity.selectors import active_role_assignments
from apps.scheduling.services import _share_lock

READ = "laboratory.catalog_read"
CONFIGURE = "laboratory.catalog_configure"
APPROVE = "laboratory.catalog_approve"


def authorize(request, permission, *, lock=False, allow_disabled=False):
    """Resolve one applicable assignment, without consulting staff home department."""
    facility = facility_for_request(request)
    user = request.user
    explicit_department = request.headers.get("X-Department-Code") or request.query_params.get("department")
    if not facility or not department_scope_is_valid(request):
        raise PermissionDenied("Select an authorized laboratory facility and department.")
    if explicit_department and permission != READ:
        raise PermissionDenied("Catalogue administration requires facility-wide context.")
    staff = StaffProfile.objects.filter(user=user, facility=facility).first()
    practitioner = PractitionerProfile.objects.filter(staff=staff).first() if staff and permission == APPROVE else None
    if lock:
        if practitioner:
            _share_lock(PractitionerProfile, practitioner.pk)
            practitioner = PractitionerProfile.objects.filter(pk=practitioner.pk).first()
        _share_lock(Facility, facility.pk)
        facility = Facility.objects.filter(pk=facility.pk, is_active=True).first()
        if facility is None:
            raise PermissionDenied("Laboratory facility is unavailable.")
        # Use the existing flag row to serialize catalogue writes per facility.
        FacilityModule.objects.select_for_update().filter(facility=facility, module_id="laboratory").first()
    if not allow_disabled and not is_module_enabled(facility, "laboratory"):
        raise PermissionDenied("The laboratory module is disabled.", code="laboratory_disabled")
    if staff and lock:
        _share_lock(StaffProfile, staff.pk)
        _share_lock(get_user_model(), user.pk)
        staff.refresh_from_db()
        user.refresh_from_db()
        # A request authenticated before employment/session revocation may be waiting on a lock.
        token = request.auth
        if token is not None:
            from apps.identity.sessions import validate_session
            validate_session(user, token, "staff", request=request)
    if not user.is_active or not staff or staff.status != StaffProfile.Status.ACTIVE or staff.facility_id != facility.pk:
        raise PermissionDenied("Active facility staff is required.")

    grants = active_role_assignments(user).filter(facility=facility)
    if permission == APPROVE:
        grants = grants.filter(group__name="Pathologist")
    department = None
    if permission == READ:
        if explicit_department:
            department = department_for_request(request)
            if department is None:
                raise PermissionDenied("Select an authorized laboratory department.")
        elif not grants.filter(department__isnull=True, group__module_permissions__permission__code=READ).exists():
            # Infer only a single active department carrying this action.
            ids = list(grants.filter(department__isnull=False, group__module_permissions__permission__code=READ)
                       .order_by("department_id").values_list("department_id", flat=True).distinct()[:2])
            if len(ids) != 1:
                raise PermissionDenied("Select an authorized laboratory department.")
            department = Department.objects.filter(pk=ids[0], facility=facility, is_active=True).first()
            if department is None:
                raise PermissionDenied("Select an authorized laboratory department.")

    scope_filter = Q(department__isnull=True)
    if department is not None:
        scope_filter |= Q(department=department)
    grants = grants.filter(scope_filter)
    if lock:
        for pk in grants.order_by("pk").values_list("pk", flat=True):
            _share_lock(RoleAssignment, pk)
    role_permissions = RolePermission.objects.filter(group_id__in=grants.values("group_id"), permission__code=permission)
    if lock:
        for pk in role_permissions.order_by("pk").values_list("pk", flat=True):
            _share_lock(RolePermission, pk)
    if not role_permissions.exists():
        raise PermissionDenied("The catalogue action requires an explicit scoped grant.")
    if permission == APPROVE:
        if (not practitioner or practitioner.staff_id != staff.pk or not practitioner.registration_no.strip()
                or practitioner.council != PractitionerProfile.Council.NMC
                or (practitioner.valid_until and practitioner.valid_until < timezone.localdate())):
            raise PermissionDenied("A current pathologist registration is required.")
    return facility, department
