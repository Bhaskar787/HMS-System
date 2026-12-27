"""Facility and staff onboarding APIs with post-commit credential delivery."""
from datetime import timedelta
from math import ceil
from drf_spectacular.utils import extend_schema
from apps.core import schema_serializers as shapes


from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db import models
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes, authentication_classes, throttle_classes
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.core.models import Department, Facility

from .access import facility_for_request
from .delegation import management_scope, require_delegation, require_staff_management
from rest_framework.exceptions import PermissionDenied
from .models import RoleAssignment, StaffProfile, StaffEmailDelivery
from .permissions import require_module, require_permission
from .rbac_catalog import ROLES
from .sessions import credential_hash, issue_password_credential, revoke_user_sessions
from .throttling import PasswordCredentialThrottle
from .staff_email import queue_staff_email
from .sessions import account_eligible
from .lifecycle_views import LifecycleInput

SETUP_MAX_AGE = 24 * 60 * 60
User = get_user_model()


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
    email_confirmed = serializers.BooleanField()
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
    sign_in = serializers.BooleanField(required=False, default=False)


class PasswordSetupSessionSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    facility = serializers.CharField()


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)


class AccountStatusSerializer(serializers.Serializer):
    is_active = serializers.BooleanField()


class ConfirmedAccountStatusSerializer(LifecycleInput):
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


@extend_schema(methods=["GET"], responses=FacilitySerializer(many=True))
@extend_schema(methods=["POST"], request=FacilitySerializer, responses={201: FacilitySerializer})
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated, IsSystemSuperuser])
def facilities(request):
    if request.method == "GET":
        return Response(FacilitySerializer(Facility.objects.all(), many=True).data)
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


@extend_schema(request=DepartmentCreateSerializer, responses={201: shapes.CategoryOption})
@api_view(["POST"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def create_department(request):
    facility = facility_for_request(request)
    if management_scope(request).department:
        raise PermissionDenied("Department creation requires facility-wide access.")
    payload = DepartmentCreateSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    from .lifecycle_services import lock_active_scope
    with transaction.atomic():
        lock_active_scope(facility)
        department = Department.objects.create(facility=facility, **payload.validated_data)
        record_security_event(request=request, actor=request.user, facility=facility,
            action="department.created", result="success", resource_type="department",
            resource_id=department.code, metadata={})
    return Response({"id": department.id, "code": department.code, "name": department.name}, status=201)


@extend_schema(methods=["GET"], responses=shapes.StaffAccountResponse(many=True))
@extend_schema(methods=["POST"], request=StaffAccountCreateSerializer, responses={201: shapes.StaffDelivery})
@api_view(["GET", "POST"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def staff_accounts(request):
    facility = facility_for_request(request)
    if facility is None:
        raise AuthenticationFailed("Select an authorized facility.")
    scope = management_scope(request)
    if request.method == "GET":
        rows = StaffProfile.objects.filter(facility=facility, user__isnull=False).select_related("user", "department")
        if scope.department:
            rows = rows.filter(department=scope.department)
        assignments = RoleAssignment.objects.filter(
            facility=facility, user_id__in=[row.user_id for row in rows],
        ).select_related("group", "department").order_by("group__name", "valid_from")
        if scope.department:
            assignments = assignments.filter(department=scope.department)
        def can_manage(row):
            from .lifecycle_services import protected_staff
            try:
                require_staff_management(request, scope, row)
            except PermissionDenied:
                return False
            return not protected_staff(row, facility, request.user)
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
            "staff_code": row.staff_code, "can_manage": can_manage(row), "username": row.user.username,
            "lifecycle_actions": (["suspend", "depart"] if row.status == StaffProfile.Status.ACTIVE else
                ["reactivate", "depart"] if row.status in (StaffProfile.Status.SUSPENDED, StaffProfile.Status.ON_LEAVE)
                else []) if can_manage(row) else [],
            "email": row.email, "full_name": row.full_name,
            "designation": row.designation, "phone": row.phone,
            "department": row.department.code if row.department else None,
            "department_name": row.department.name if row.department else None,
            "status": row.status, "is_active": row.user.is_active,
            "must_change_password": row.user.must_change_password,
            "roles": roles_by_user.get(row.user_id, []),
            **staff_delivery_status(row.user),
        } for row in rows])

    payload = StaffAccountCreateSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    data = payload.validated_data
    department = None
    if data["department"]:
        department = get_object_or_404(Department, facility=facility, code=data["department"], is_active=True)
    require_delegation(request, scope, data["role"], department)
    if not data["email_confirmed"]:
        raise serializers.ValidationError({"email_confirmed": "Confirm the staff work email before sending an invitation."})
    group = get_object_or_404(Group, name=data["role"])
    with transaction.atomic():
        from .lifecycle_services import lock_active_scope
        lock_active_scope(facility, department)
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
        delivery = issue_staff_email(request, user, staff, "invite")
        record_security_event(request=request, actor=request.user, facility=facility,
            action="staff.account.created", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={"role": group.name})
    return Response(delivery_response(delivery, staff, user), status=status.HTTP_201_CREATED)

@extend_schema(request=ConfirmedAccountStatusSerializer, responses=shapes.StaffStatus)
@api_view(["PATCH"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def staff_account_status(request, staff_code):
    facility = facility_for_request(request)
    with transaction.atomic():
        staff = get_object_or_404(
            StaffProfile.objects.select_related("user"),
            facility=facility, staff_code=staff_code, user__isnull=False,
        )
        require_staff_management(request, management_scope(request), staff)
        from . import lifecycle_services
        status_payload = AccountStatusSerializer(data=request.data)
        status_payload.is_valid(raise_exception=True)
        payload = LifecycleInput(data=request.data)
        payload.is_valid(raise_exception=True)
        lifecycle_services.apply(request, "staff", staff.pk,
            "reactivate" if status_payload.validated_data["is_active"] else "suspend", **payload.validated_data)
        staff.refresh_from_db()
    return Response({"staff_code": staff.staff_code, "is_active": staff.user.is_active, "status": staff.status})


@extend_schema(request=StaffProfileUpdateSerializer, responses=shapes.StaffProfileResponse)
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
        require_staff_management(request, management_scope(request), staff)
        payload = StaffProfileUpdateSerializer(data=request.data, partial=True, context={"staff": staff})
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        if "email" in data:
            if data["email"] != staff.user.email and staff.user.must_change_password:
                staff.user.credential_digest = None
                staff.user.credential_expires_at = None
                staff.user.credential_purpose = ""
                staff.user.credential_attempts = 0
                staff.user.save(update_fields=["credential_digest", "credential_expires_at",
                                               "credential_purpose", "credential_attempts"])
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


class EmailConfirmationSerializer(serializers.Serializer):
    email_confirmed = serializers.BooleanField()
    identity_verified = serializers.BooleanField(required=False, default=False)


def issue_staff_email(request, user, staff, purpose):
    token = issue_password_credential(user, purpose)
    delivery = StaffEmailDelivery.objects.create(user=user, purpose=purpose)
    queue_staff_email(user=user, staff=staff, purpose=purpose, credential=token,
                      delivery=delivery, actor=request.user)
    return delivery


def delivery_response(delivery, staff, user):
    delivery.refresh_from_db()
    return {"staff_code": staff.staff_code, "username": user.username,
            "delivery_id": str(delivery.pk), "delivery_status": delivery.status}


def staff_delivery_status(user):
    delivery = user.staff_email_deliveries.first()
    if not user.is_active:
        state = "suspended"
    elif delivery and delivery.status == "failed":
        state = "email_delivery_failed"
    elif user.must_change_password and user.credential_expires_at and user.credential_expires_at <= timezone.now():
        state = "invitation_expired" if user.credential_purpose == "invite" else "password_setup_required"
    elif user.must_change_password:
        state = "pending_activation" if user.credential_purpose == "invite" else "password_setup_required"
    else:
        state = "active"
    return {"account_state": state, "delivery_status": delivery.status if delivery else None,
            "delivery_id": str(delivery.pk) if delivery else None,
            "delivery_purpose": delivery.purpose if delivery else None,
            "resend_available_at": (delivery.created_at + timedelta(
                seconds=settings.STAFF_RESEND_COOLDOWN_SECONDS)).isoformat() if delivery else None}


def confirm_email_request(request, *, reset=False):
    payload = EmailConfirmationSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    if not payload.validated_data["email_confirmed"] or (reset and not payload.validated_data["identity_verified"]):
        raise serializers.ValidationError({"detail": "Confirm the work email and, for recovery, verify the staff identity."})


def enforce_resend_cooldown(user):
    last = user.staff_email_deliveries.first()
    remaining = (ceil((last.created_at + timedelta(seconds=settings.STAFF_RESEND_COOLDOWN_SECONDS)
                       - timezone.now()).total_seconds()) if last else 0)
    if remaining > 0:
        from rest_framework.exceptions import Throttled
        error = Throttled(wait=remaining)
        error.detail = {"detail": "Please wait before sending another staff email.", "retry_after": remaining}
        raise error


def manageable_staff(request, staff_code):
    facility = facility_for_request(request)
    if facility is None:
        raise AuthenticationFailed("Select an authorized facility.")
    staff = get_object_or_404(
        StaffProfile.objects.select_for_update(of=("self",)).select_related("user", "department"),
        facility=facility, staff_code=staff_code, user__isnull=False)
    # Serialize issuance with redemption and other resend/reset operations.
    staff.user = User.objects.select_for_update().get(pk=staff.user_id)
    require_staff_management(request, management_scope(request), staff)
    if not staff.user.is_active or staff.status != StaffProfile.Status.ACTIVE or not account_eligible(staff.user, "staff"):
        raise serializers.ValidationError({"detail": "An active staff account is required."})
    if not staff.email or staff.email != staff.user.email:
        raise serializers.ValidationError({"detail": "Confirm the staff work email before sending."})
    return staff


@extend_schema(request=EmailConfirmationSerializer, responses=shapes.StaffDelivery)
@api_view(["POST"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def resend_staff_setup_link(request, staff_code):
    with transaction.atomic():
        staff = manageable_staff(request, staff_code)
        confirm_email_request(request)
        if not staff.user.must_change_password:
            raise serializers.ValidationError({"detail": "Use password recovery for an active account."})
        latest = staff.user.staff_email_deliveries.first()
        if latest and latest.purpose == "reset":
            raise serializers.ValidationError({"detail": "Use password recovery to reissue a reset."})
        enforce_resend_cooldown(staff.user)
        delivery = issue_staff_email(request, staff.user, staff, "invite")
        record_security_event(request=request, actor=request.user, facility=staff.facility,
            action="staff.password_setup_link.issued", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={})
    return Response(delivery_response(delivery, staff, staff.user))


@extend_schema(request=EmailConfirmationSerializer, responses=shapes.StaffDelivery)
@api_view(["POST"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def create_staff_password_reset_link(request, staff_code):
    with transaction.atomic():
        staff = manageable_staff(request, staff_code)
        from .delegation import role_is_delegatable
        assignments = RoleAssignment.objects.filter(user=staff.user, revoked_at__isnull=True).filter(
            models.Q(valid_to__isnull=True) | models.Q(valid_to__gte=timezone.localdate()))
        if (staff.user.is_superuser or staff.user.user_permissions.exists() or
                staff.user.groups.filter(permissions__isnull=False).exists() or staff.user_id == request.user.pk or
                any(not role_is_delegatable(name) for name in assignments.values_list("group__name", flat=True))):
            raise PermissionDenied("Protected accounts require separate system recovery.")
        confirm_email_request(request, reset=True)
        enforce_resend_cooldown(staff.user)
        latest = staff.user.staff_email_deliveries.first()
        if staff.user.must_change_password and not (latest and latest.purpose == "reset"):
            raise serializers.ValidationError({"detail": "Use invitation resend for a pending account."})
        staff.user.must_change_password = True
        staff.user.set_unusable_password()
        staff.user.save(update_fields=["must_change_password", "password"])
        delivery = issue_staff_email(request, staff.user, staff, "reset")
        record_security_event(request=request, actor=request.user, facility=staff.facility,
            action="staff.password_reset_link.issued", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={"identity_verified": True})
    return Response(delivery_response(delivery, staff, staff.user))


@extend_schema(request=PasswordSetupSerializer, responses={200: PasswordSetupSessionSerializer, 204: None})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([])
@throttle_classes([PasswordCredentialThrottle])
def setup_password(request):
    payload = PasswordSetupSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    token = payload.validated_data["token"]
    def invalid():
        return Response({"detail": "The password setup link is invalid or expired."}, status=401)
    if len(token) > 128 or token.partition(".")[0] not in ("setup", "reset"):
        return invalid()
    with transaction.atomic():
        user = User.objects.select_for_update().filter(
            credential_digest=credential_hash(token), is_active=True,
            credential_purpose=token.partition(".")[0], credential_expires_at__gt=timezone.now(),
        ).first()
        if user is None or not user.must_change_password:
            return invalid()
        from .sessions import account_eligible
        if not account_eligible(user, "staff"):
            return invalid()
        staff = StaffProfile.objects.filter(user=user).select_related("facility").first()
        if payload.validated_data["sign_in"] and (not staff or not staff.facility.is_active):
            return invalid()
        try:
            from django.contrib.auth.password_validation import validate_password
            validate_password(payload.validated_data["password"], user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        user.set_password(payload.validated_data["password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
        record_security_event(request=request, actor=user, facility=staff.facility if staff else None,
            action="auth.password.reset" if token.startswith("reset.") else "auth.password.setup",
            result="success", resource_type="user", resource_id=user.pk, metadata={})
        if payload.validated_data["sign_in"]:
            from .sessions import issue_tokens
            refresh = issue_tokens(user, "staff")
            record_security_event(request=request, actor=user, facility=staff.facility,
                action="auth.login.succeeded", result="success", resource_type="user", resource_id=user.pk, metadata={})
            response = Response({"access": str(refresh.access_token), "refresh": str(refresh),
                                 "facility": staff.facility.code})
            response["Cache-Control"] = "no-store"
            return response
    return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(request=PasswordChangeSerializer, responses={204: None})
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def change_password(request):
    payload = PasswordChangeSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=request.user.pk)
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


@extend_schema(request=None, responses={204: None})
@api_view(["POST"])
@permission_classes([require_module("admin"), require_permission("admin.write")])
def revoke_staff_sessions(request, staff_code):
    facility = facility_for_request(request)
    with transaction.atomic():
        staff = get_object_or_404(
            StaffProfile.objects.select_for_update(of=("self",)).select_related("user", "department"),
            facility=facility, staff_code=staff_code, user__isnull=False,
        )
        require_staff_management(request, management_scope(request), staff)
        revoke_user_sessions(staff.user_id)
        record_security_event(request=request, actor=request.user, facility=facility,
            action="auth.session.revoked", result="success", resource_type="staff",
            resource_id=staff.staff_code, metadata={"reason": "administrative"})
    return Response(status=status.HTTP_204_NO_CONTENT)
