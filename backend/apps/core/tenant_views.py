from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from .audit import record_security_event
from .models import SubscriptionPlan, Tenant, TenantModuleEntitlement
from .tenants import onboard_tenant, sync_subscription_plans, sync_tenant_entitlements


class IsPlatformSuperuser(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_superuser)


class SubscriptionPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubscriptionPlan
        fields = ["code", "name", "max_facilities", "max_staff", "allowed_phases", "is_active"]


class TenantSerializer(serializers.ModelSerializer):
    plan = serializers.SlugRelatedField(slug_field="code", read_only=True)
    facility_count = serializers.IntegerField(source="facilities.count", read_only=True)
    entitled_modules = serializers.SerializerMethodField()

    class Meta:
        model = Tenant
        fields = [
            "id",
            "slug",
            "name",
            "plan",
            "status",
            "default_group_code",
            "country_settings",
            "facility_count",
            "entitled_modules",
            "created_at",
        ]

    def get_entitled_modules(self, obj):
        return list(
            TenantModuleEntitlement.objects.filter(tenant=obj, is_entitled=True)
            .values_list("module_id", flat=True)
            .order_by("module__sort_order")
        )


class CreateTenantSerializer(serializers.Serializer):
    slug = serializers.SlugField(max_length=60)
    name = serializers.CharField(max_length=200)
    plan = serializers.CharField(max_length=32, default="starter")
    facility_code = serializers.CharField(max_length=10)
    facility_name = serializers.CharField(max_length=200)
    group_code = serializers.CharField(max_length=10, required=False, allow_blank=True)


class UpdateTenantSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200, required=False)
    plan = serializers.CharField(max_length=32, required=False)
    status = serializers.ChoiceField(choices=Tenant.Status.choices, required=False)


@extend_schema(responses=SubscriptionPlanSerializer(many=True))
@api_view(["GET"])
@permission_classes([IsPlatformSuperuser])
def list_plans(request):
    sync_subscription_plans()
    plans = SubscriptionPlan.objects.filter(is_active=True).order_by("max_facilities", "code")
    return Response(SubscriptionPlanSerializer(plans, many=True).data)


@extend_schema(responses=TenantSerializer(many=True))
@api_view(["GET", "POST"])
@permission_classes([IsPlatformSuperuser])
def platform_tenants(request):
    if request.method == "GET":
        tenants = Tenant.objects.select_related("plan").prefetch_related("facilities").order_by("slug")
        return Response(TenantSerializer(tenants, many=True).data)
    serializer = CreateTenantSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    try:
        tenant, facility = onboard_tenant(
            slug=data["slug"],
            name=data["name"],
            plan_code=data["plan"],
            facility_code=data["facility_code"],
            facility_name=data["facility_name"],
            group_code=data.get("group_code") or None,
        )
    except SubscriptionPlan.DoesNotExist:
        return Response({"plan": ["Unknown subscription plan."]}, status=status.HTTP_400_BAD_REQUEST)
    except (IntegrityError, DjangoValidationError) as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    record_security_event(
        request=request,
        actor=request.user,
        facility=facility,
        action="platform.tenant.created",
        result="success",
        resource_type="tenant",
        resource_id=tenant.slug,
        metadata={"plan": tenant.plan.code if tenant.plan else None, "facility": facility.code},
    )
    return Response(TenantSerializer(tenant).data, status=status.HTTP_201_CREATED)


@extend_schema(request=UpdateTenantSerializer, responses=TenantSerializer)
@api_view(["PATCH"])
@permission_classes([IsPlatformSuperuser])
def platform_tenant_detail(request, slug):
    tenant = Tenant.objects.select_related("plan").filter(slug=slug).first()
    if tenant is None:
        return Response({"detail": f"Unknown tenant '{slug}'."}, status=status.HTTP_404_NOT_FOUND)
    serializer = UpdateTenantSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    updated_fields = []
    if "name" in data:
        tenant.name = data["name"].strip()
        updated_fields.append("name")
    if "status" in data:
        tenant.status = data["status"]
        updated_fields.append("status")
    if "plan" in data:
        plan = SubscriptionPlan.objects.filter(code=data["plan"], is_active=True).first()
        if plan is None:
            return Response({"plan": ["Unknown subscription plan."]}, status=status.HTTP_400_BAD_REQUEST)
        tenant.plan = plan
        updated_fields.append("plan")
    if updated_fields:
        tenant.save(update_fields=[*updated_fields, "updated_at"])
    if "plan" in data:
        sync_tenant_entitlements(tenant)
    record_security_event(
        request=request,
        actor=request.user,
        action="platform.tenant.updated",
        result="success",
        resource_type="tenant",
        resource_id=tenant.slug,
        metadata={"updated": updated_fields},
    )
    return Response(TenantSerializer(tenant).data)
