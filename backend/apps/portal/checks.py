"""Deployment checks for portal configuration. Messages never contain secrets."""
import re

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register
from django.db import DatabaseError
from django.utils.module_loading import import_string


@register(Tags.security, deploy=True)
def portal_deployment_checks(app_configs, **kwargs):
    findings = []
    if not settings.PORTAL_FACILITY_CODE:
        findings.append(Warning("Patient portal facility is not configured.", id="portal.W001"))
    if settings.HMS_ENVIRONMENT == "production" and settings.PORTAL_DEMO_CONFIRMATION_ENABLED:
        findings.append(Error("Demo confirmation must be disabled in production.", id="portal.E001"))
    if settings.PORTAL_OTP_PROVIDER or settings.PORTAL_FACILITY_CODE:
        if not settings.PORTAL_OTP_PROVIDER or len(settings.PORTAL_OTP_HMAC_KEY) < 32:
            findings.append(Warning("Patient mobile verification is not configured.", id="portal.W002"))
        elif settings.PORTAL_OTP_PROVIDER:
            from .sms import SMSProvider
            from .local_sms import LocalDevelopmentSMSProvider, local_otp_configuration_valid
            try:
                provider = import_string(settings.PORTAL_OTP_PROVIDER)
                valid = (isinstance(provider, type) and issubclass(provider, SMSProvider)
                         and (not provider.is_test_provider or
                              (provider is LocalDevelopmentSMSProvider and local_otp_configuration_valid())))
            except (ImportError, AttributeError, ValueError):
                valid = False
            if not valid:
                findings.append(Error("Patient mobile verification provider is invalid.", id="portal.E002"))
    for name in ("portal_capabilities", "portal_patient", "portal_patient_ip",
                 "portal_availability", "portal_booking", "portal_cancel",
                 "portal_payment", "portal_share_read"):
        rate = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].get(name, "")
        if not re.fullmatch(r"[1-9][0-9]*/(?:s|sec|second|m|min|minute|h|hour|d|day)", rate):
            findings.append(Error("A patient portal throttle rate is invalid.", id="portal.E003"))
            break
    if settings.HMS_ENVIRONMENT == "production" and not getattr(settings, "REDIS_URL", ""):
        findings.append(Warning("Configure a shared cache for production request throttling.", id="portal.W003"))
    # Database checks are opt-in through Django's --database flag.
    for alias in kwargs.get("databases") or ():
        if not settings.PORTAL_FACILITY_CODE:
            continue
        from apps.core.models import Facility, FacilityModule
        try:
            facility = Facility.objects.using(alias).filter(code=settings.PORTAL_FACILITY_CODE).first()
            if facility is None or not facility.is_active:
                findings.append(Error("Configured patient portal facility is unavailable.", id="portal.E004"))
                continue
            enabled = set(FacilityModule.objects.using(alias).filter(
                facility_id=facility.pk, is_enabled=True).values_list("module_id", flat=True))
            for module in ("portal", "registration", "appointments"):
                if module not in enabled:
                    findings.append(Warning(f"Patient portal dependency is disabled: {module}.", id="portal.W004"))
        except DatabaseError:
            findings.append(Warning("Patient portal facility configuration could not be checked.", id="portal.W005"))
    return findings
