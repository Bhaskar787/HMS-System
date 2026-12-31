from django.db import transaction

from .catalog import MODULES
from .errors import ModuleDisabledError, ModuleLockedError
from .models import Facility, FacilityModule, Module, TenantModuleEntitlement
from .tenants import is_tenant_entitled, sync_tenant_entitlements


def sync_module_catalog():
    """Create or update Module rows from the code catalog. Safe to re-run."""
    fields = ("name", "domain", "phase", "always_on", "sort_order")
    current = {row["code"]: row for row in Module.objects.values("code", *fields)}
    for index, (code, *values) in enumerate(MODULES):
        wanted = dict(zip(fields, (*values, index)))
        if current.get(code) != {"code": code, **wanted}:
            Module.objects.update_or_create(code=code, defaults=wanted)


def default_enabled(module: Module) -> bool:
    return module.always_on or module.phase == "P1"


@transaction.atomic
def ensure_facility_modules(facility: Facility):
    """Give a facility a flag row for every catalogued module."""
    sync_module_catalog()
    if facility.tenant_id:
        sync_tenant_entitlements(facility.tenant)
    existing = set(
        FacilityModule.objects.filter(facility=facility).values_list("module_id", flat=True)
    )
    to_create = []
    for module in Module.objects.all():
        if module.code in existing:
            continue
        entitled = is_tenant_entitled(facility.tenant, module.code) if facility.tenant_id else True
        to_create.append(
            FacilityModule(
                facility=facility,
                module=module,
                is_enabled=entitled and default_enabled(module),
            )
        )
    if to_create:
        FacilityModule.objects.bulk_create(to_create)
    # always_on modules cannot stay off
    FacilityModule.objects.filter(facility=facility, module__always_on=True, is_enabled=False).update(
        is_enabled=True
    )


def is_module_enabled(facility: Facility | None, module_code: str) -> bool:
    if facility is None:
        return False
    if facility.tenant_id and not is_tenant_entitled(facility.tenant, module_code):
        return False
    flag = (
        FacilityModule.objects.filter(facility=facility, module_id=module_code)
        .select_related("module")
        .first()
    )
    if flag is None:
        return False
    return flag.is_enabled or flag.module.always_on


def enabled_module_codes(facility: Facility | None) -> set[str]:
    """Every module code for which is_module_enabled() is true, in a fixed number of queries."""
    if facility is None:
        return set()
    entitled = {}
    phases = None
    if facility.tenant_id:
        entitled = dict(TenantModuleEntitlement.objects.filter(tenant_id=facility.tenant_id)
                        .values_list("module_id", "is_entitled"))
        plan = facility.tenant.plan
        phases = set(plan.allowed_phases) if plan else {"P1", "P2", "P3", "P4"}
    return {
        code
        for code, phase, always_on, is_enabled in FacilityModule.objects.filter(facility=facility)
        .values_list("module_id", "module__phase", "module__always_on", "is_enabled")
        if always_on or (is_enabled and (phases is None or entitled.get(code, phase in phases)))
    }


@transaction.atomic
def set_module_enabled(facility: Facility, module_code: str, is_enabled: bool) -> FacilityModule:
    ensure_facility_modules(facility)
    flag = FacilityModule.objects.select_for_update().select_related("module").get(facility=facility, module_id=module_code)
    if flag.module.always_on and not is_enabled:
        raise ModuleLockedError("The admin module cannot be turned off.")
    if is_enabled and facility.tenant_id and not is_tenant_entitled(facility.tenant, module_code):
        raise ModuleLockedError("This module is not included in the tenant subscription plan.")
    if module_code == "emr" and not is_enabled:
        from apps.emr.selectors import active_encounter_count
        count = active_encounter_count(facility)
        if count:
            raise ModuleLockedError(f"EMR cannot be disabled while {count} encounters are active.")
    if module_code == "emergency" and not is_enabled:
        from apps.emergency.selectors import open_visit_count
        count = open_visit_count(facility)
        if count:
            raise ModuleLockedError(f"Emergency cannot be disabled while {count} patients are still in the ER.")
    if module_code in ("ipd", "nursing") and not is_enabled:
        from apps.ipd.selectors import module_blocker
        blocker = module_blocker(facility, module_code)
        if blocker:
            raise ModuleLockedError(blocker)
    if module_code in ("billing", "cashier", "deposits") and not is_enabled:
        from apps.billing.selectors import module_blocker as money_blocker
        blocker = money_blocker(facility, module_code)
        if blocker:
            raise ModuleLockedError(blocker)
    if module_code in ("ot", "icu", "microbiology", "call_centre", "claims", "finance", "reports", "radiology", "blood_bank", "hr") and not is_enabled:
        from importlib import import_module
        blocker = import_module(f"apps.{module_code}.selectors").module_blocker(facility)
        if blocker:
            raise ModuleLockedError(blocker)
    if module_code in ("cssd", "dietary", "housekeeping", "ambulance", "biomedical", "mrd", "feedback") and not is_enabled:
        from apps.support.selectors import module_blocker as support_blocker
        blocker = support_blocker(facility, module_code)
        if blocker:
            raise ModuleLockedError(blocker)
    if module_code in ("edge", "ai_pilots") and not is_enabled:
        from apps.platform_ops.selectors import module_blocker as platform_blocker
        blocker = platform_blocker(facility, module_code)
        if blocker:
            raise ModuleLockedError(blocker)
    flag.is_enabled = is_enabled
    flag.save(update_fields=["is_enabled", "updated_at"])
    return flag


def require_module(facility: Facility | None, module_code: str):
    if not is_module_enabled(facility, module_code):
        raise ModuleDisabledError(module_code)
