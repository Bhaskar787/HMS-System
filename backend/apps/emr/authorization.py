"""Clinical access is limited to the eligible treating doctor of each encounter."""
from django.db.models import Q

from apps.core.models import Department
from apps.identity.access import (
    department_for_request, department_scope_is_valid, facility_for_request,
    granted_permission_codes,
)
from apps.identity.selectors import active_role_assignments, practitioner_for_user
from apps.core.modules import is_module_enabled
from apps.patients.selectors import patients_in_department, visible_patient_queryset

from .models import Encounter


def clinical_encounters(request, permission="emr.read"):
    """No directory-wide clinical access. A current encounter establishes treatment
    only for its assigned doctor; department-only grants remain independently required.
    """
    facility = facility_for_request(request)
    rows = Encounter.objects.none()
    if not facility or not is_module_enabled(facility, "registration") or not department_scope_is_valid(request):
        return facility, rows
    doctor = practitioner_for_user(request.user, facility)
    if not doctor:
        return facility, rows
    selected = department_for_request(request)
    patients = visible_patient_queryset(facility)
    departments = Department.objects.filter(facility=facility, is_active=True)
    if selected:
        departments = departments.filter(pk=selected.pk)
    allowed = Q(pk__in=[])
    for department in departments:
        codes = granted_permission_codes(request.user, facility=facility, department=department, explicit_only=True)
        if permission not in codes:
            continue
        if not active_role_assignments(request.user).filter(
            facility=facility, group__name="Doctor"
        ).filter(Q(department__isnull=True) | Q(department=department)).exists():
            continue
        if "registration.read" in granted_permission_codes(request.user, facility=facility, explicit_only=True):
            allowed |= Q(department=department, patient__in=patients)
        else:
            scoped = patients_in_department(patients, facility=facility, department=department)
            allowed |= Q(department=department, patient__in=scoped)
    return facility, Encounter.objects.filter(
        allowed, facility=facility, practitioner=doctor
    ).select_related("department", "practitioner__staff", "patient")


def lock_mutation_scope(request):
    """Hold authorization inputs stable until the clinical transaction finishes."""
    from django.contrib.auth import get_user_model
    from apps.core.models import FacilityModule
    from apps.identity.models import RoleAssignment, RolePermission, StaffProfile
    from apps.identity.selectors import active_role_assignments
    from apps.scheduling.services import _share_lock

    facility = facility_for_request(request)
    if not facility:
        return
    _share_lock(type(facility), facility.pk)
    for pk in FacilityModule.objects.filter(facility=facility, module_id__in=("emr", "registration")).order_by("pk").values_list("pk", flat=True):
        _share_lock(FacilityModule, pk)
    _share_lock(get_user_model(), request.user.pk)
    request.user.refresh_from_db()
    for pk in StaffProfile.objects.filter(user=request.user).values_list("pk", flat=True):
        _share_lock(StaffProfile, pk)
    assignments = list(active_role_assignments(request.user).filter(facility=facility).order_by("pk"))
    for assignment in assignments:
        _share_lock(RoleAssignment, assignment.pk)
    for pk in RolePermission.objects.filter(
        group_id__in=[a.group_id for a in assignments],
        permission__code__in=("emr.read", "emr.write", "registration.read"),
    ).order_by("pk").values_list("pk", flat=True):
        _share_lock(RolePermission, pk)
    from apps.identity.models import PractitionerProfile
    for pk in PractitionerProfile.objects.filter(staff__user=request.user, staff__facility=facility).values_list("pk", flat=True):
        _share_lock(PractitionerProfile, pk)


def lock_encounter_patient(encounter):
    from apps.patients.models import Patient, PatientDepartmentAccessGrant
    from apps.scheduling.services import _share_lock
    _share_lock(Department, encounter.department_id)
    _share_lock(Patient, encounter.patient_id)
    for pk in PatientDepartmentAccessGrant.objects.filter(
        patient_id=encounter.patient_id, department_id=encounter.department_id
    ).order_by("pk").values_list("pk", flat=True):
        _share_lock(PatientDepartmentAccessGrant, pk)
