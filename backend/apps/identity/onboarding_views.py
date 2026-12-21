"""Facility and staff account onboarding APIs.

Setup tokens are signed, expire after one day, and are returned only once from
the account-creation response. They are never written to audit metadata.
"""
import secrets

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.core.models import Department, Facility

from .access import facility_for_request
from .models import RoleAssignment, StaffProfile
from .permissions import require_module, require_permission
from .rbac_catalog import ROLES

SETUP_SALT = "hms.staff-password-setup.v1"
SETUP_MAX_AGE = 24 * 60 * 60
User = get_user_model()


def _new_setup_token(user_id):
    # The nonce makes repeated issuance produce a new token even within the
    # same second, which is when Django's timestamp signer would otherwise
    # generate the same value for an identical payload.
    return signing.dumps({"user_id": user_id, "nonce": secrets.token_urlsafe(12)}, salt=SETUP_SALT)


class IsSystemSuperuser(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_active and request.user.is_superuser)


class FacilitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Facility
        fields = ("id", "code", "name", "group_code", "is_active")
        read_only_fields = ("id", "is_active")


class DepartmentCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ("code", "name", "is_clinical")


class StaffAccountCreateSerializer(serializers.Serializer):
    staff_code = serializers.CharField(max_length=20)
    username = serializers.CharField(max_length=150, validators=User._meta.get_field("username").validators)
    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=200)
    designation = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    department = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    role = serializers.ChoiceField(choices=ROLES)

    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("This username is already in use.")
        return value

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("This email is already in use.")
        return value

    def validate_staff_code(self, value):
        if StaffProfile.objects.filter(staff_code=value).exists():
            raise serializers.ValidationError("This staff code is already in use.")
        return value


class PasswordSetupSerializer(serializers.Serializer):
    token = serializers.CharField()
    password = serializers.CharField(write_only=True, trim_whitespace=False, min_length=1)


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)


class AccountStatusSerializer(serializers.Serializer):
    is_active = serializers.BooleanField()


class StaffProfileUpdateSerializer(serializers.Serializer):
    """Editable staff directory fields; login identity and staff code stay stable."""
    full_name = serializers.CharField(max_length=200, required=False)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    designation = serializers.CharField(max_length=100, required=False, allow_blank=True)

    def validate_email(self, value):
        staff = self.context["staff"]
        if value and User.objects.filter(email__iexact=value).exclude(pk=staff.user_id).exists():
            raise serializers.ValidationError("This email is already in use.")
        return value


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated, IsSystemSuperuser])
def facilities(request):
    if request.method == "GET":
        return Response(FacilitySerializer(Facility.objects.filter(is_active=True), many=True).data)
    payload = FacilitySerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    with transaction.atomic():
        facility = payload.save()
        # Bootstrap the role/permission catalog too, so the first facility
        # can use HMS administration without running a separate seed step.
        from .rbac import sync_rbac
        sync_rbac()
        record_security_event(request=request, actor=request.user, facility=facility,
            action="facility.created", result="success", resource_type="facility",
            resource_id=facility.code, metadata={})
    return Response(FacilitySerializer(facility).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def create_department(request):
    facility = facility_for_request(request)
    payload = DepartmentCreateSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    department = Department.objects.create(facility=facility, **payload.validated_data)
    record_security_event(request=request, actor=request.user, facility=facility,
        action="department.created", result="success", resource_type="department",
        resource_id=department.code, metadata={})
    return Response({"id": department.id, "code": department.code, "name": department.name}, status=201)


@api_view(["GET", "POST"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def staff_accounts(request):
    facility = facility_for_request(request)
    if facility is None:
        raise AuthenticationFailed("Select an authorized facility.")
    if request.method == "GET":
        rows = StaffProfile.objects.filter(facility=facility, user__isnull=False).select_related("user", "department")
        assignments = RoleAssignment.objects.filter(
            facility=facility, user_id__in=[row.user_id for row in rows],
        ).select_related("group", "department").order_by("group__name", "valid_from")
        roles_by_user = {}
        today = timezone.localdate()
        for assignment in assignments:
            if assignment.revoked_at:
                assignment_status = "revoked"
            elif assignment.valid_from > today:
                assignment_status = "scheduled"
            elif assignment.valid_to and assignment.valid_to < today:
                assignment_status = "expired"
            else:
                assignment_status = "active"
            roles_by_user.setdefault(assignment.user_id, []).append({
                "name": assignment.group.name,
                "department": assignment.department.code if assignment.department else None,
                "status": assignment_status,
            })
        return Response([{
            "staff_code": row.staff_code, "username": row.user.username,
            "email": row.email, "full_name": row.full_name,
            "designation": row.designation, "phone": row.phone,
            "department": row.department.code if row.department else None,
            "department_name": row.department.name if row.department else None,
            "status": row.status, "is_active": row.user.is_active,
            "must_change_password": row.user.must_change_password,
            "roles": roles_by_user.get(row.user_id, []),
        } for row in rows])

    payload = StaffAccountCreateSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    data = payload.validated_data
    department = None
    if data["department"]:
        department = get_object_or_404(Department, facility=facility, code=data["department"], is_active=True)
    group = get_object_or_404(Group, name=data["role"])
    with transaction.atomic():
        user = User.objects.create_user(username=data["username"], email=data["email"], is_active=True)
        user.set_unusable_password()
        user.must_change_password = True
        user.save(update_fields=["password", "must_change_password"])
        staff = StaffProfile.objects.create(
            staff_code=data["staff_code"], user=user, full_name=data["full_name"],
            facility=facility, department=department, designation=data["designation"],
            phone=data["phone"], email=data["email"], status=StaffProfile.Status.ACTIVE,
        )
        RoleAssignment.objects.create(
            user=user, group=group, facility=facility, department=department,
            valid_from=timezone.localdate(),
        )
        setup_token = _new_setup_token(user.pk)
        record_security_event(request=request, actor=request.user, facility=facility,
            action="staff.account.created", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={"role": group.name})
    # This signed value is a one-time setup credential; never log it or persist it.
    return Response({
        "staff_code": staff.staff_code, "username": user.username,
        "setup_token": setup_token, "expires_in": SETUP_MAX_AGE,
    }, status=status.HTTP_201_CREATED)


@api_view(["PATCH"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def staff_account_status(request, staff_code):
    facility = facility_for_request(request)
    payload = AccountStatusSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    with transaction.atomic():
        staff = get_object_or_404(
            StaffProfile.objects.select_for_update().select_related("user"),
            facility=facility, staff_code=staff_code, user__isnull=False,
        )
        staff.user.is_active = payload.validated_data["is_active"]
        staff.user.save(update_fields=["is_active"])
        staff.status = StaffProfile.Status.ACTIVE if staff.user.is_active else StaffProfile.Status.ON_LEAVE
        staff.save(update_fields=["status"])
        record_security_event(request=request, actor=request.user, facility=facility,
            action="staff.account.status_changed", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={"is_active": staff.user.is_active})
    return Response({"staff_code": staff.staff_code, "is_active": staff.user.is_active, "status": staff.status})


@api_view(["PATCH"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def update_staff_profile(request, staff_code):
    facility = facility_for_request(request)
    with transaction.atomic():
        staff = get_object_or_404(
            # Lock only the profile row. ``department`` is nullable, so asking
            # PostgreSQL to lock every row pulled in by select_related would
            # attempt FOR UPDATE on the nullable side of an outer join.
            StaffProfile.objects.select_for_update(of=("self",)).select_related("user", "department"),
            facility=facility, staff_code=staff_code, user__isnull=False,
        )
        payload = StaffProfileUpdateSerializer(data=request.data, partial=True, context={"staff": staff})
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        if "email" in data:
            staff.user.email = data["email"]
            staff.user.save(update_fields=["email"])
        for field, value in data.items():
            setattr(staff, field, value)
        staff.save()
        record_security_event(request=request, actor=request.user, facility=facility,
            action="staff.profile.updated", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={"fields": sorted(request.data.keys())})
    return Response({
        "staff_code": staff.staff_code, "username": staff.user.username,
        "email": staff.email, "full_name": staff.full_name,
        "designation": staff.designation, "phone": staff.phone,
        "department": staff.department.code if staff.department else None,
        "department_name": staff.department.name if staff.department else None,
        "status": staff.status, "is_active": staff.user.is_active,
    })


@api_view(["POST"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def resend_staff_setup_link(request, staff_code):
    """Issue a fresh, short-lived password setup token for a pending account."""
    facility = facility_for_request(request)
    if facility is None:
        raise AuthenticationFailed("Select an authorized facility.")
    with transaction.atomic():
        staff = get_object_or_404(
            StaffProfile.objects.select_for_update().select_related("user"),
            facility=facility, staff_code=staff_code, user__isnull=False,
        )
        if not staff.user.is_active:
            raise serializers.ValidationError({"detail": "Reactivate this staff account before sending a setup link."})
        if not staff.user.must_change_password:
            raise serializers.ValidationError({"detail": "This account has already set its password. Use the password reset process instead."})
        setup_token = _new_setup_token(staff.user_id)
        record_security_event(request=request, actor=request.user, facility=facility,
            action="staff.password_setup_link.issued", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={})
    return Response({"staff_code": staff.staff_code, "username": staff.user.username,
        "setup_token": setup_token, "expires_in": SETUP_MAX_AGE})


@api_view(["POST"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def create_staff_password_reset_link(request, staff_code):
    """Put an active account back into required-password-setup state and issue a reset link."""
    facility = facility_for_request(request)
    if facility is None:
        raise AuthenticationFailed("Select an authorized facility.")
    with transaction.atomic():
        staff = get_object_or_404(
            StaffProfile.objects.select_for_update().select_related("user"),
            facility=facility, staff_code=staff_code, user__isnull=False,
        )
        if not staff.user.is_active:
            raise serializers.ValidationError({"detail": "Reactivate this staff account before creating a reset link."})
        staff.user.must_change_password = True
        staff.user.save(update_fields=["must_change_password"])
        setup_token = _new_setup_token(staff.user_id)
        record_security_event(request=request, actor=request.user, facility=facility,
            action="staff.password_reset_link.issued", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={})
    return Response({"staff_code": staff.staff_code, "username": staff.user.username,
        "setup_token": setup_token, "expires_in": SETUP_MAX_AGE})


@api_view(["POST"])
@permission_classes([])
def setup_password(request):
    payload = PasswordSetupSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    try:
        signed = signing.loads(payload.validated_data["token"], salt=SETUP_SALT, max_age=SETUP_MAX_AGE)
    except signing.BadSignature as exc:
        raise AuthenticationFailed("The password setup link is invalid or expired.") from exc
    with transaction.atomic():
        try:
            user = User.objects.select_for_update().get(pk=signed["user_id"], is_active=True)
        except (User.DoesNotExist, KeyError, TypeError) as exc:
            raise AuthenticationFailed("The password setup link is invalid or expired.") from exc
        if not user.must_change_password:
            raise AuthenticationFailed("The password setup link is invalid or expired.")
        try:
            from django.contrib.auth.password_validation import validate_password
            validate_password(payload.validated_data["password"], user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        user.set_password(payload.validated_data["password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
    staff = StaffProfile.objects.filter(user=user).select_related("facility").first()
    setup_facility = staff.facility if staff and staff.facility.is_active else None
    record_security_event(request=request, actor=user, facility=setup_facility,
        action="auth.password.setup", result="success", resource_type="user", resource_id=user.pk, metadata={})
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def change_password(request):
    payload = PasswordChangeSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    user = request.user
    if not user.check_password(payload.validated_data["current_password"]):
        raise AuthenticationFailed("Current password is incorrect.")
    try:
        from django.contrib.auth.password_validation import validate_password
        validate_password(payload.validated_data["new_password"], user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"new_password": list(exc.messages)}) from exc
    user.set_password(payload.validated_data["new_password"])
    user.must_change_password = False
    user.save(update_fields=["password", "must_change_password"])
    record_security_event(request=request, actor=user, facility=facility_for_request(request),
        action="auth.password.changed", result="success", resource_type="user", resource_id=user.pk, metadata={})
    return Response(status=status.HTTP_204_NO_CONTENT)
