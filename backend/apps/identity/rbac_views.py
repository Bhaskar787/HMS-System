from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from django.db import transaction
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.errors import ModuleLockedError
from apps.core.audit import record_security_event
from apps.core.models import FacilityModule, TenantModuleEntitlement
from apps.core.modules import ensure_facility_modules, is_module_enabled, set_module_enabled
from apps.core.tenants import active_tenant_from_context

from .delegation import management_scope, is_system_admin, role_is_delegatable
from rest_framework.exceptions import PermissionDenied
from django.contrib.auth.models import Group
from .access import (
    department_for_request,
    department_scope_is_valid,
    effective_permission_codes,
    facility_for_request,
    resolve_group_permission_codes,
)
from .models import ModulePermission, RolePermission
from .permissions import require_module, require_permission
from .rbac_catalog import ROLES


class FacilityModuleSerializer(serializers.Serializer):
    code = serializers.CharField(source="module.code")
    name = serializers.CharField(source="module.name")
    domain = serializers.CharField(source="module.domain")
    phase = serializers.CharField(source="module.phase")
    always_on = serializers.BooleanField(source="module.always_on")
    is_enabled = serializers.BooleanField()


class ToggleModuleSerializer(serializers.Serializer):
    is_enabled = serializers.BooleanField()


class RoleGrantSerializer(serializers.Serializer):
    role = serializers.CharField()
    permissions = serializers.ListField(child=serializers.CharField())


def _facility_or_400(request):
    facility = facility_for_request(request)
    if facility is None:
        return None, Response(
            {"detail": "No facility selected. Send X-Facility-Code or assign the user to a facility."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return facility, None


@extend_schema(responses=FacilityModuleSerializer(many=True))
@api_view(["GET"])
def list_modules(request):
    """Modules for the current facility, with on/off state. Any logged-in user."""
    facility, error = _facility_or_400(request)
    if error:
        return error
    ensure_facility_modules(facility)
    flags = (
        FacilityModule.objects.filter(facility=facility)
        .select_related("module")
        .order_by("module__sort_order")
    )
    return Response(FacilityModuleSerializer(flags, many=True).data)


@extend_schema(request=ToggleModuleSerializer, responses=FacilityModuleSerializer)
@api_view(["PATCH"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def toggle_module(request, code):
    """Turn a module on or off for this facility (report 4.17 / 9.5 feature flags)."""
    facility, error = _facility_or_400(request)
    if error:
        return error
    if management_scope(request).department:
        raise PermissionDenied("Module changes require facility-wide access.")
    payload = ToggleModuleSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    try:
        with transaction.atomic():
            flag = FacilityModule.objects.select_for_update().get(facility=facility, module_id=code)
            before = flag.is_enabled
            flag = set_module_enabled(facility, code, payload.validated_data["is_enabled"])
            if before != flag.is_enabled:
                record_security_event(
                    request=request,
                    actor=request.user,
                    facility=facility,
                    action="module.toggled",
                    result="success",
                    resource_type="module",
                    resource_id=code,
                    metadata={"before": before, "after": flag.is_enabled},
                )
    except FacilityModule.DoesNotExist:
        return Response({"detail": f"Unknown module '{code}'."}, status=status.HTTP_404_NOT_FOUND)
    except ModuleLockedError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(FacilityModuleSerializer(flag).data)


@extend_schema(responses=RoleGrantSerializer(many=True))
@api_view(["GET"])
@permission_classes([require_module("admin"), require_permission("admin.read")])
def role_matrix(request):
    """Current role → permission grants (section 7.3), including tenant overrides."""
    facility = facility_for_request(request)
    tenant = facility.tenant if facility is not None and facility.tenant_id else (
        getattr(request, "tenant", None) or active_tenant_from_context()
    )
    tenant_id = tenant.pk if tenant is not None else None
    groups_by_name = {g.name: g.pk for g in Group.objects.filter(name__in=ROLES)}
    rows = []
    for name in ROLES:
        gid = groups_by_name.get(name)
        codes = sorted(resolve_group_permission_codes([gid], tenant_id=tenant_id)) if gid else []
        rows.append({"role": name, "permissions": codes})
    return Response(RoleGrantSerializer(rows, many=True).data)


@api_view(["GET"])
@permission_classes([require_module("admin"), require_permission("admin.read")])
def module_rbac_matrix(request):
    """Module-first RBAC view: each module with its actions and per-role grants."""
    from apps.core.models import Module
    from apps.core.tenants import is_tenant_entitled

    facility = facility_for_request(request)
    tenant = facility.tenant if facility is not None and facility.tenant_id else (
        getattr(request, "tenant", None) or active_tenant_from_context()
    )
    tenant_id = tenant.pk if tenant is not None else None
    groups_by_name = {g.name: g.pk for g in Group.objects.filter(name__in=ROLES)}
    role_codes = {
        name: resolve_group_permission_codes([groups_by_name[name]], tenant_id=tenant_id)
        if name in groups_by_name else set()
        for name in ROLES
    }
    perms_by_module: dict[str, list[dict]] = {}
    for perm in ModulePermission.objects.all().order_by("code"):
        perms_by_module.setdefault(perm.module_id, []).append(
            {"code": perm.code, "action": perm.action, "name": perm.name}
        )
    modules_out = []
    for mod in Module.objects.all().order_by("sort_order"):
        actions = perms_by_module.get(mod.code, [])
        action_codes = {item["code"] for item in actions}
        modules_out.append({
            "code": mod.code,
            "name": mod.name,
            "domain": mod.domain,
            "phase": mod.phase,
            "is_entitled": is_tenant_entitled(tenant, mod.code) if tenant else True,
            "permissions": actions,
            "role_grants": {
                role: sorted(role_codes[role] & action_codes) for role in ROLES
            },
        })
    return Response(modules_out)


@extend_schema(
    parameters=[
        OpenApiParameter(
            name="permission",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            required=True,
            description="Permission code to check, for example pharmacy.write.",
        ),
        OpenApiParameter(
            name="facility",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            required=False,
            description="Optional facility code; staff users can omit this to use their assigned facility.",
        ),
        OpenApiParameter(
            name="department",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            required=False,
            description="Optional department code for a department-scoped permission check.",
        ),
    ],
    responses={"200": {"type": "object", "properties": {"allowed": {"type": "boolean"}}}},
)
@api_view(["GET"])
def check_permission(request):
    """Ask whether the caller currently has a permission at this facility."""
    code = request.GET.get("permission", "")
    if not code:
        return Response({"detail": "Query parameter permission is required."}, status=400)
    facility = facility_for_request(request)
    from .access import department_for_request, user_has_permission

    allowed = department_scope_is_valid(request) and user_has_permission(
        request.user,
        code,
        facility=facility,
        department=department_for_request(request),
    )
    return Response({"permission": code, "allowed": allowed})


def me_access_payload(request):
    facility = facility_for_request(request)
    if facility is not None:
        ensure_facility_modules(facility)
        flags = FacilityModule.objects.filter(facility=facility).select_related("module")
        modules = FacilityModuleSerializer(flags, many=True).data
    else:
        modules = []
    permissions = sorted(
        effective_permission_codes(
            request.user,
            facility=facility,
            department=department_for_request(request),
        )
    )
    if not department_scope_is_valid(request):
        permissions = []
    # Patient merge operations require explicit role grants even for superusers.
    from .access import granted_permission_codes
    explicit_wide = granted_permission_codes(request.user, facility=facility, explicit_only=True) if facility else set()
    explicit_scoped = granted_permission_codes(request.user, facility=facility,
        department=department_for_request(request), explicit_only=True) if facility else set()
    merge_codes = {"registration.review_duplicates", "registration.merge_patient", "registration.read_merge_history"}
    permissions = [p for p in permissions if p not in merge_codes or
        p in (explicit_scoped if p == "registration.review_duplicates" else explicit_wide)]
    from rest_framework.exceptions import PermissionDenied
    permissions = [p for p in permissions if not p.startswith("laboratory.") or p in explicit_scoped]
    administration = None
    if facility:
        try:
            scope = management_scope(request)
        except PermissionDenied:
            pass
        else:
            administration = {
                "department": scope.department.code if scope.department else None,
                "delegatable_roles": [name for name in ROLES if is_system_admin(request.user) or role_is_delegatable(name)],
            }
    staff = getattr(request.user, "staff_profile", None)
    from .selectors import active_role_assignments
    from apps.core.models import Department
    assignments = active_role_assignments(request.user).filter(facility=facility) if facility else active_role_assignments(request.user).none()
    facility_wide = assignments.filter(department__isnull=True).exists()
    departments = Department.objects.filter(facility=facility, is_active=True)
    if not facility_wide:
        departments = departments.filter(pk__in=assignments.values("department_id"))
    queue_permissions = sorted(p for p in explicit_scoped
        if p in permissions and p in {"queue.read", "queue.write", "admin.write", "emr.write"}
    ) if (facility and staff and staff.facility_id == facility.pk and
          staff.status == "active" and is_module_enabled(facility, "queue") and
          department_scope_is_valid(request)) else []
    tenant = facility.tenant if facility is not None and facility.tenant_id else (
        getattr(request, "tenant", None) or active_tenant_from_context()
    )
    tenant_payload = None
    if tenant is not None:
        tenant_payload = {
            "slug": tenant.slug,
            "name": tenant.name,
            "plan": tenant.plan.code if tenant.plan_id else None,
            "status": tenant.status,
            "entitled_modules": list(
                TenantModuleEntitlement.objects.filter(tenant=tenant, is_entitled=True)
                .values_list("module_id", flat=True)
                .order_by("module__sort_order")
            ),
        }
    return {
        "tenant": tenant_payload,
        "facility_wide_scope": facility_wide,
        "operational_departments": list(departments.order_by("name").values("code", "name")),
        "queue_permissions": queue_permissions,
        "administration": administration,
        "facility": facility.code if facility else None,
        "facility_name": facility.name if facility else None,
        "permissions": permissions,
        "facility_permissions": sorted(p for p in effective_permission_codes(request.user, facility=facility)
            if p in explicit_wide or (not p.startswith("laboratory.") and
                p not in {"registration.grant_patient_access", "registration.revoke_patient_access"})) if facility and department_scope_is_valid(request) else [],
        "modules": modules,
    }
