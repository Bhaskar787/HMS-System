from django.contrib.auth.models import Group

from apps.core.catalog import MODULES
from apps.core.models import Facility
from apps.core.modules import sync_module_catalog

from .models import ModulePermission, RolePermission, RolePermissionCustomization
from .rbac_catalog import ROLES, all_permission_codes, permission_code, permissions_for_role


ACTION_LABELS = {"read": "Read", "write": "Create and update", "approve": "Approve or authorise"}


def sync_roles():
    for name in ROLES:
        Group.objects.get_or_create(name=name)


def sync_permissions():
    sync_module_catalog()
    wanted = set(all_permission_codes())
    names = {code: name for code, name, *_ in MODULES}
    for module_code, action in wanted:
        ModulePermission.objects.update_or_create(
            code=permission_code(module_code, action),
            defaults={
                "module_id": module_code,
                "action": action,
                "name": f"{ACTION_LABELS[action]} {names.get(module_code, module_code)}",
            },
        )
    ModulePermission.objects.exclude(
        code__in=[permission_code(m, a) for m, a in wanted]
    ).delete()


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
        RolePermission.objects.bulk_create(
            [
                RolePermission(group=group, permission=by_code[code])
                for code in wanted - existing
                if code in by_code
            ]
        )


def sync_rbac():
    sync_role_matrix()
    from apps.core.modules import ensure_facility_modules

    for facility in Facility.objects.all():
        ensure_facility_modules(facility)
