from apps.core import schema_serializers as shapes
from django.contrib.auth.models import Group
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.models import Department
from apps.core.audit import record_security_event

from .access import facility_for_request, resolve_group_permission_codes
from .delegation import management_scope, require_delegation, require_staff_management, is_system_admin
from rest_framework.exceptions import PermissionDenied
from .models import (
    ModulePermission,
    RoleAssignment,
    RolePermission,
    RolePermissionChange,
    RolePermissionCustomization,
    StaffProfile,
    TenantRolePermission,
    TenantRolePermissionCustomization,
)
from .permissions import require_module, require_permission
from .rbac_catalog import ROLES, all_permission_codes, permission_code


class StaffChoiceSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(allow_null=True)
    department_id = serializers.IntegerField(allow_null=True)

    class Meta:
        model = StaffProfile
        fields = ("staff_code", "full_name", "designation", "department_id", "user_id")


class AssignmentInputSerializer(serializers.Serializer):
    staff_code = serializers.CharField(max_length=20)
    role = serializers.ChoiceField(choices=ROLES)
    department = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    valid_from = serializers.DateField(required=False, default=timezone.localdate)
    valid_to = serializers.DateField(required=False, allow_null=True, default=None)

    def validate(self, attrs):
        if attrs["valid_to"] and attrs["valid_to"] < attrs["valid_from"]:
            raise serializers.ValidationError({"valid_to": "Expiry date must be on or after the start date."})
        return attrs


class AssignmentSerializer(serializers.ModelSerializer):
    staff_code = serializers.CharField(source="user.staff_profile.staff_code")
    staff_name = serializers.CharField(source="user.staff_profile.full_name")
    username = serializers.CharField(source="user.username")
    role = serializers.CharField(source="group.name")
    facility_code = serializers.CharField(source="facility.code")
    department_code = serializers.CharField(source="department.code", allow_null=True)

    class Meta:
        model = RoleAssignment
        fields = (
            "id", "staff_code", "staff_name", "username", "role", "facility_code",
            "department_code", "valid_from", "valid_to", "revoked_at",
        )


class PermissionSetSerializer(serializers.Serializer):
    permissions = serializers.ListField(child=serializers.CharField(max_length=80), allow_empty=True)


class RolePermissionsSerializer(serializers.Serializer):
    role = serializers.CharField()
    permissions = serializers.ListField(child=serializers.CharField())


class DepartmentChoiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ("id", "code", "name", "is_active")


ADMIN_READ = [require_module("admin"), require_permission("admin.read")]
ADMIN_WRITE = [require_module("admin"), require_permission("admin.write")]


def _security_event_metadata(event):
    """Expose only the small set of non-sensitive details used by the audit UI."""
    allowed_keys = {
        "rbac.permissions.changed": ("role", "scope"),
        "rbac.assignment.created": ("role", "department"),
        "rbac.assignment.revoked": ("role", "department"),
        "authorization.denied": ("method", "requirement"),
        "queue.authorization.denied": ("method",),
        "queue.operation.rejected": ("method",),
    }.get(event.action, ())
    if event.resource_type in {"walk_in_ticket", "display_board"} and event.action in {
        "walk_in.issued", "walk_in.checked_in", "walk_in.cancelled", "walk_in.called",
        "walk_in.consultation_started", "walk_in.completed", "walk_in.sent_back", "walk_in.no_show",
        "queue.board.created", "queue.board.updated", "queue.board.activated",
        "queue.board.deactivated", "queue.board.link_rotated",
    }:
        allowed_keys = ("department_id", "previous_status", "status", "source")
    safe = {}
    for key in allowed_keys:
        value = event.metadata.get(key)
        if event.resource_type in {"walk_in_ticket", "display_board"}:
            valid = {
                "department_id": isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 18,
                "source": value in ("staff", "system"),
                "status": value in ("issued", "waiting", "called", "in_consultation", "completed", "cancelled", "no_show", "active", "inactive"),
                "previous_status": value in ("issued", "waiting", "called", "in_consultation", "completed", "cancelled", "no_show", "active", "inactive"),
            }
            if not valid.get(key, False):
                continue
        if isinstance(value, str) and len(value) <= 120:
            safe[key] = value
    return safe


def _legacy_safe_resource_id(event):
    # Patient and unknown resource types may carry patient identifiers.
    return event.resource_id if event.resource_type in {
        "role", "role_assignment", "staff", "department", "module", "facility", "api", "login",
    } else ""


@extend_schema(responses=StaffChoiceSerializer(many=True))
@api_view(["GET"])
@permission_classes(ADMIN_READ)
def list_staff(request):
    facility = facility_for_request(request)
    scope = management_scope(request, "admin.read")
    rows = StaffProfile.objects.filter(facility=facility, status=StaffProfile.Status.ACTIVE, user__isnull=False)
    if scope.department:
        rows = rows.filter(Q(department=scope.department) | Q(
            user__role_assignments__facility=facility, user__role_assignments__department=scope.department,
            user__role_assignments__revoked_at__isnull=True)).distinct()
    return Response(StaffChoiceSerializer(rows.select_related("department", "user"), many=True).data)


@extend_schema(responses=AssignmentSerializer(many=True))
@api_view(["GET"])
@permission_classes(ADMIN_READ)
def list_role_assignments(request):
    facility = facility_for_request(request)
    rows = (
        RoleAssignment.objects.filter(facility=facility, user__staff_profile__isnull=False)
        .select_related("user", "user__staff_profile", "group", "facility", "department")
        .order_by("user__staff_profile__full_name", "group__name", "valid_from")
    )
    scope = management_scope(request, "admin.read")
    if scope.department:
        rows = rows.filter(department=scope.department)
    return Response(AssignmentSerializer(rows, many=True).data)


@extend_schema(request=AssignmentInputSerializer, responses=AssignmentSerializer)
@api_view(["POST"])
@permission_classes(ADMIN_WRITE)
def create_role_assignment(request):
    facility = facility_for_request(request)
    payload = AssignmentInputSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    data = payload.validated_data
    scope = management_scope(request)
    with transaction.atomic():
        from .lifecycle_services import lock_active_scope
        lock_active_scope(facility)
        staff = get_object_or_404(
            StaffProfile.objects.select_for_update(of=("self",)).select_related("user"),
            staff_code=data["staff_code"], facility=facility, status=StaffProfile.Status.ACTIVE,
        )
        if staff.user_id is None or not staff.user.is_active:
            raise serializers.ValidationError({"staff_code": "Staff must have an active login account."})
        department = None
        if data["department"]:
            department = get_object_or_404(Department, facility=facility, code=data["department"], is_active=True)
            lock_active_scope(facility, department)
        require_staff_management(request, scope, staff)
        require_delegation(request, scope, data["role"], department)
        group = get_object_or_404(Group, name=data["role"])
        # A facility-wide assignment overlaps any department assignment for the
        # same role. A department assignment overlaps its own and facility-wide
        # assignments, but not assignments in unrelated departments.
        overlap = RoleAssignment.objects.filter(
            user=staff.user, group=group, facility=facility, revoked_at__isnull=True,
        )
        if department is not None:
            overlap = overlap.filter(Q(department__isnull=True) | Q(department=department))
        overlap = overlap.filter(
            Q(valid_to__isnull=True) | Q(valid_to__gte=data["valid_from"])
        )
        if data["valid_to"]:
            overlap = overlap.filter(valid_from__lte=data["valid_to"])
        if overlap.exists():
            raise serializers.ValidationError({"role": "This role already has an overlapping assignment for that scope."})
        row = RoleAssignment.objects.create(
            user=staff.user,
            group=group,
            facility=facility,
            department=department,
            valid_from=data["valid_from"],
            valid_to=data["valid_to"],
        )
        record_security_event(
            request=request,
            actor=request.user,
            facility=facility,
            action="rbac.assignment.created",
            result="success",
            resource_type="role_assignment",
            resource_id=row.pk,
            metadata={
                "role": group.name,
                "department": department.code if department else None,
                "valid_from": data["valid_from"].isoformat(),
                "valid_to": data["valid_to"].isoformat() if data["valid_to"] else None,
            },
        )
    row = RoleAssignment.objects.select_related("user", "user__staff_profile", "group", "facility", "department").get(pk=row.pk)
    return Response(AssignmentSerializer(row).data, status=status.HTTP_201_CREATED)


@extend_schema(request=None, responses={204: None})
@api_view(["DELETE"])
@permission_classes(ADMIN_WRITE)
def revoke_role_assignment(request, assignment_id):
    facility = facility_for_request(request)
    with transaction.atomic():
        row = get_object_or_404(
            RoleAssignment.objects.select_for_update(),
            pk=assignment_id, facility=facility, revoked_at__isnull=True,
        )
        scope = management_scope(request)
        staff = get_object_or_404(StaffProfile.objects.select_related("user"), user_id=row.user_id, facility=facility)
        require_staff_management(request, scope, staff)
        require_delegation(request, scope, row.group.name, row.department)
        row.revoked_at = timezone.now()
        row.revoked_by = request.user
        row.save(update_fields=["revoked_at", "revoked_by", "updated_at", "updated_by"])
        record_security_event(
            request=request,
            actor=request.user,
            facility=facility,
            action="rbac.assignment.revoked",
            result="success",
            resource_type="role_assignment",
            resource_id=row.pk,
            metadata={"role": row.group.name, "department": row.department.code if row.department else None},
        )
    return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(responses=shapes.RoleName(many=True))
@api_view(["GET"])
@permission_classes(ADMIN_READ)
def list_roles(request):
    return Response([{"name": name} for name in ROLES])


@extend_schema(responses={"200": {"type": "array", "items": {"type": "string"}}})
@api_view(["GET"])
@permission_classes(ADMIN_READ)
def list_permission_codes(request):
    catalog = {permission_code(module, action) for module, action in all_permission_codes()}
    return Response(sorted(catalog))


@extend_schema(responses=shapes.RoleChange(many=True))
@api_view(["GET"])
@permission_classes(ADMIN_READ)
def list_role_permission_changes(request):
    if not is_system_admin(request.user):
        raise PermissionDenied("Global permission history requires a system administrator.")
    changes = RolePermissionChange.objects.select_related("group", "changed_by")[:200]
    return Response([
        {
            "role": change.group.name,
            "changed_by": change.changed_by.username,
            "scope": change.scope,
            "permissions_before": change.permissions_before,
            "permissions_after": change.permissions_after,
            "changed_at": change.changed_at,
        }
        for change in changes
    ])


@extend_schema(responses=shapes.SecurityEvent(many=True))
@api_view(["GET"])
@permission_classes(ADMIN_READ)
def list_security_events(request):
    from apps.core.models import SecurityAuditEvent
    from rest_framework.exceptions import PermissionDenied

    facility = facility_for_request(request)
    # Never turn an unresolved or unauthorized facility into a query for global
    # (facility=NULL) events.
    if facility is None:
        raise PermissionDenied("Select a facility you are authorized to access.")
    scope = management_scope(request, "admin.read")
    if scope.department:
        raise PermissionDenied("Facility security history requires facility-wide access.")
    events = SecurityAuditEvent.objects.filter(facility=facility).select_related("actor")[:200]
    return Response([
        {
            "id": event.pk,
            "facility": facility.code,
            "actor": event.actor.username if event.actor_id else None,
            "action": event.action,
            "resource_type": event.resource_type,
            "resource_id": _legacy_safe_resource_id(event),
            "result": event.result,
            # Keep the legacy field nullable for response compatibility while
            # withholding network addresses from this general admin listing.
            "remote_addr": None,
            "metadata": _security_event_metadata(event),
            "created_at": event.created_at,
        }
        for event in events
    ])


@extend_schema(responses=DepartmentChoiceSerializer(many=True))
@api_view(["GET"])
@permission_classes(ADMIN_READ)
def list_departments(request):
    facility = facility_for_request(request)
    scope = management_scope(request, "admin.read")
    rows = Department.objects.filter(facility=facility)
    if request.query_params.get("include_inactive") != "true" or scope.department:
        rows = rows.filter(is_active=True)
    if scope.department:
        rows = rows.filter(pk=scope.department.pk)
    return Response(DepartmentChoiceSerializer(rows, many=True).data)


def _validate_role_permission_payload(role_name: str, data):
    if role_name not in ROLES:
        return None, None, None, Response({"detail": "Unknown predefined role."}, status=status.HTTP_404_NOT_FOUND)
    payload = PermissionSetSerializer(data=data)
    payload.is_valid(raise_exception=True)
    codes = payload.validated_data["permissions"]
    if len(codes) != len(set(codes)):
        raise serializers.ValidationError({"permissions": "Permission codes must be unique."})
    permissions = list(ModulePermission.objects.filter(code__in=codes).select_related("module"))
    catalog = {permission_code(module, action) for module, action in all_permission_codes()}
    found = {permission.code for permission in permissions} & catalog
    if found != set(codes):
        raise serializers.ValidationError({"permissions": {"unknown": sorted(set(codes) - found)}})
    group = get_object_or_404(Group, name=role_name)
    return group, permissions, sorted(codes), None


@extend_schema(request=PermissionSetSerializer, responses=RolePermissionsSerializer)
@api_view(["PUT"])
@permission_classes(ADMIN_WRITE)
def set_role_permissions(request, role_name):
    if not is_system_admin(request.user):
        raise PermissionDenied("Global role definitions require a system administrator.")
    group, permissions, after, err = _validate_role_permission_payload(role_name, request.data)
    if err:
        return err
    with transaction.atomic():
        before = sorted(RolePermission.objects.filter(group=group).values_list("permission__code", flat=True))
        if before != after:
            RolePermission.objects.filter(group=group).delete()
            RolePermission.objects.bulk_create(
                [RolePermission(group=group, permission=permission) for permission in permissions]
            )
            RolePermissionChange.objects.create(
                group=group,
                changed_by=request.user,
                scope="global",
                permissions_before=before,
                permissions_after=after,
            )
            RolePermissionCustomization.objects.update_or_create(
                group=group,
                defaults={"customized_by": request.user},
            )
            record_security_event(
                request=request,
                actor=request.user,
                facility=facility_for_request(request),
                action="rbac.permissions.changed",
                result="success",
                resource_type="role",
                resource_id=group.pk,
                metadata={"role": group.name, "scope": "global", "before": before, "after": after},
            )
    return Response({"role": role_name, "permissions": after})


@extend_schema(request=PermissionSetSerializer, responses=RolePermissionsSerializer)
@api_view(["PUT"])
@permission_classes(ADMIN_WRITE)
def set_tenant_role_permissions(request, role_name):
    facility = facility_for_request(request)
    if facility is None:
        raise PermissionDenied("Select a facility you are authorized to access.")
    scope = management_scope(request, "admin.write")
    if scope.department:
        raise PermissionDenied("Tenant role customization requires facility-wide access.")
    group, permissions, after, err = _validate_role_permission_payload(role_name, request.data)
    if err:
        return err
    tenant = facility.tenant
    with transaction.atomic():
        before = sorted(resolve_group_permission_codes([group.pk], tenant_id=tenant.pk))
        TenantRolePermission.objects.filter(tenant=tenant, group=group).delete()
        TenantRolePermission.objects.bulk_create(
            [TenantRolePermission(tenant=tenant, group=group, permission=p) for p in permissions]
        )
        TenantRolePermissionCustomization.objects.update_or_create(
            tenant=tenant,
            group=group,
            defaults={"customized_by": request.user},
        )
        if before != after:
            RolePermissionChange.objects.create(
                group=group,
                changed_by=request.user,
                scope="tenant",
                permissions_before=before,
                permissions_after=after,
            )
            record_security_event(
                request=request,
                actor=request.user,
                facility=facility,
                action="rbac.permissions.changed",
                result="success",
                resource_type="role",
                resource_id=group.pk,
                metadata={"role": group.name, "scope": f"tenant:{tenant.slug}"},
            )
    return Response({"role": role_name, "permissions": after})
