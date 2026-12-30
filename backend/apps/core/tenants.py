from django.db import transaction

from .catalog import MODULES
from .models import Facility, Module, SubscriptionPlan, Tenant, TenantModuleEntitlement
from .tenant_context import get_current_tenant_id

DEFAULT_PLANS = [
    {
        "code": "starter",
        "name": "Starter (Outpatient Core)",
        "max_facilities": 1,
        "max_staff": 40,
        "allowed_phases": ["P1"],
    },
    {
        "code": "growth",
        "name": "Growth (Outpatient + Inpatient)",
        "max_facilities": 3,
        "max_staff": 250,
        "allowed_phases": ["P1", "P2"],
    },
    {
        "code": "enterprise",
        "name": "Enterprise (Full Hospital Suite)",
        "max_facilities": 25,
        "max_staff": 5000,
        "allowed_phases": ["P1", "P2", "P3", "P4"],
    },
]

DEFAULT_TENANT_SLUG = "default"


def sync_subscription_plans() -> None:
    for item in DEFAULT_PLANS:
        SubscriptionPlan.objects.update_or_create(
            code=item["code"],
            defaults={
                "name": item["name"],
                "max_facilities": item["max_facilities"],
                "max_staff": item["max_staff"],
                "allowed_phases": list(item["allowed_phases"]),
                "is_active": True,
            },
        )


def get_default_tenant() -> Tenant:
    sync_subscription_plans()
    enterprise = SubscriptionPlan.objects.get(code="enterprise")
    tenant, created = Tenant.objects.get_or_create(
        slug=DEFAULT_TENANT_SLUG,
        defaults={
            "name": "Default Hospital Group",
            "plan": enterprise,
            "status": Tenant.Status.ACTIVE,
            "default_group_code": "A01",
            "country_settings": {
                "currency": "NPR",
                "calendar": "BS/AD",
                "fiscal_year_start_month": 4,
                "timezone": "Asia/Kathmandu",
            },
        },
    )
    if created or tenant.plan_id is None:
        if tenant.plan_id is None:
            tenant.plan = enterprise
            tenant.save(update_fields=["plan", "updated_at"])
        sync_tenant_entitlements(tenant)
    return tenant


@transaction.atomic
def sync_tenant_entitlements(tenant: Tenant) -> None:
    from .modules import sync_module_catalog

    sync_module_catalog()
    allowed_phases = set(tenant.plan.allowed_phases) if tenant.plan_id else {"P1", "P2", "P3", "P4"}
    existing = {
        row.module_id: row
        for row in TenantModuleEntitlement.objects.filter(tenant=tenant)
    }
    to_create = []
    for code, _name, _domain, phase, always_on in MODULES:
        entitled = bool(always_on or phase in allowed_phases)
        row = existing.get(code)
        if row is None:
            to_create.append(
                TenantModuleEntitlement(tenant=tenant, module_id=code, is_entitled=entitled)
            )
        elif row.is_entitled != entitled:
            row.is_entitled = entitled
            row.save(update_fields=["is_entitled", "updated_at"])
    if to_create:
        TenantModuleEntitlement.objects.bulk_create(to_create)


def is_tenant_entitled(tenant: Tenant | None, module_code: str) -> bool:
    if tenant is None:
        return True
    row = (
        TenantModuleEntitlement.objects.filter(tenant=tenant, module_id=module_code)
        .select_related("module")
        .first()
    )
    if row is None:
        mod = Module.objects.filter(code=module_code).first()
        if mod is None:
            return False
        if mod.always_on:
            return True
        allowed_phases = set(tenant.plan.allowed_phases) if tenant.plan_id else {"P1", "P2", "P3", "P4"}
        return mod.phase in allowed_phases
    return row.is_entitled or row.module.always_on


def active_tenant_from_context() -> Tenant | None:
    tenant_id = get_current_tenant_id()
    if not tenant_id:
        return None
    return Tenant.objects.filter(pk=tenant_id).select_related("plan").first()


@transaction.atomic
def onboard_tenant(
    *,
    slug: str,
    name: str,
    plan_code: str = "starter",
    facility_code: str,
    facility_name: str,
    group_code: str | None = None,
) -> tuple[Tenant, Facility]:
    from .modules import ensure_facility_modules

    sync_subscription_plans()
    plan = SubscriptionPlan.objects.get(code=plan_code, is_active=True)
    effective_group = (group_code or facility_code).upper()
    tenant = Tenant.objects.create(
        slug=slug.lower().strip(),
        name=name.strip(),
        plan=plan,
        status=Tenant.Status.ACTIVE,
        default_group_code=effective_group,
        country_settings={
            "currency": "NPR",
            "calendar": "BS/AD",
            "fiscal_year_start_month": 4,
            "timezone": "Asia/Kathmandu",
        },
    )
    sync_tenant_entitlements(tenant)
    facility = Facility.objects.create(
        tenant=tenant,
        code=facility_code.upper().strip(),
        name=facility_name.strip(),
        group_code=effective_group,
        is_active=True,
    )
    ensure_facility_modules(facility)
    return tenant, facility
