from django.contrib.auth.models import Group
from django.db import transaction

from apps.core.catalog import MODULES
from apps.core.models import Facility
from apps.core.modules import sync_module_catalog

from .models import ModulePermission, RolePermission, RolePermissionCustomization
from .rbac_catalog import ROLES, all_permission_codes, permission_code, permissions_for_role


ACTION_LABELS = {"read": "Read", "write": "Create and update", "approve": "Approve or authorise"}
PERMISSION_NAMES = {
                    "analyzers.review": "Review scoped synthetic analyzer messages and validation",
                    "analyzers.configure": "Configure synthetic analyzer devices and credentials",
                    "analyzers.approve_profile": "Independently approve a synthetic analyzer profile",
                    "laboratory.result_enter": "Enter manual laboratory results",
                    "laboratory.worklist_assign": "Assign laboratory bench work",
                    "laboratory.result_verify": "Independently verify laboratory results",
                    "laboratory.result_authorize": "Clinically authorize laboratory results",
                    "laboratory.critical_notify": "Record critical laboratory communication",
                    "laboratory.report_prepare": "Prepare and render internal synthetic laboratory reports",
                    "laboratory.report_internal_read": "Review scoped internal synthetic laboratory reports",
                    "laboratory.report_issue": "Issue eligible synthetic laboratory reports",
                    "laboratory.report_disclose": "Authorize exact-version synthetic laboratory report disclosure",
                    "laboratory.report_amend": "Register amendments and withdraw synthetic laboratory reports",
                    "laboratory.report_history": "Read protected synthetic laboratory report lifecycle history",
                    "laboratory.critical_ack": "Acknowledge assigned critical laboratory notifications",
                    "laboratory.specimen_disposition": "Receive and assess laboratory specimens",
                    "laboratory.collect": "Collect laboratory specimens",
                    "laboratory.order_place": "Place laboratory orders",
                    "laboratory.clinical_read": "Read own laboratory orders",
                    "laboratory.order_cancel_request": "Request laboratory order cancellation",
                    "laboratory.worklist_read": "Read laboratory order worklist",
                    "laboratory.order_disposition": "Dispose of early laboratory orders",
                    "laboratory.catalog_read": "Read laboratory catalogue",
                    "laboratory.catalog_configure": "Configure laboratory catalogue",
                    "laboratory.catalog_approve": "Approve laboratory catalogue","registration.correct_patient": "Correct sensitive patient identity",
                    "registration.correct_patient_identifier": "Correct patient identifiers",
                    "registration.read_correction_history": "Read patient correction history",
                    "registration.correct_patient_contact": "Correct patient contacts", "portal.manage_account_status": "Manage patient portal account status",
                    "registration.manage_consent": "Manage patient consent", "appointments.manage_own_setup": "Manage own practitioner setup",
                    "appointments.manage_schedule_lifecycle": "Manage clinical schedule lifecycle",
                    "appointments.manage_own_schedule_lifecycle": "Manage own schedule lifecycle",
                    "portal.recover_account": "Authorize in-person patient portal recovery"}


def sync_roles():
    for name in ROLES:
        Group.objects.get_or_create(name=name)


def sync_permissions():
    sync_module_catalog()
    wanted = set(all_permission_codes())
    names = {code: name for code, name, *_ in MODULES}
    for module_code, action in sorted(wanted):
        ModulePermission.objects.update_or_create(
            code=permission_code(module_code, action),
            defaults={
                "module_id": module_code,
                "action": action,
                "name": PERMISSION_NAMES.get(permission_code(module_code, action)) or f"{ACTION_LABELS.get(action, action)} {names.get(module_code, module_code)}",
            },
        )
    # Retain retired catalog entries and their custom grants for review.
    # They are not newly granted by the default matrix.


def sync_role_matrix():
    """Replace each default role's grants with the catalogued matrix."""
    sync_roles()
    sync_permissions()
    by_code = {p.code: p for p in ModulePermission.objects.all()}
    default_names = set(ROLES)
    customised_groups = set(
        RolePermissionCustomization.objects.filter(group__name__in=default_names)
        .values_list("group_id", flat=True)
    )
    for group in Group.objects.filter(name__in=default_names):
        if group.pk in customised_groups:
            continue
        wanted = permissions_for_role(group.name)
        existing = set(
            RolePermission.objects.filter(group=group).values_list("permission__code", flat=True)
        )
        RolePermission.objects.filter(group=group).exclude(permission__code__in=wanted).delete()
        RolePermission.objects.bulk_create(
            [
                RolePermission(group=group, permission=by_code[code])
                for code in sorted(wanted - existing)
                if code in by_code
            ]
        )


@transaction.atomic
def sync_rbac():
    sync_role_matrix()
    from apps.core.modules import ensure_facility_modules

    for facility in Facility.objects.all():
        ensure_facility_modules(facility)
