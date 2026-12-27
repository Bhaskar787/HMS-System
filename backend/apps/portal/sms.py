"""SMS delivery interface. No gateway is enabled by default."""
from django.conf import settings
from django.utils.module_loading import import_string


class DeliveryUnavailable(Exception):
    pass


class SMSProvider:
    """Implement send_code using a securely configured gateway."""
    is_test_provider = False

    def send_code(self, mobile: str, code: str) -> None:
        raise NotImplementedError


def sms_provider():
    if not settings.PORTAL_OTP_PROVIDER or len(settings.PORTAL_OTP_HMAC_KEY) < 32:
        raise DeliveryUnavailable()
    try:
        provider_class = import_string(settings.PORTAL_OTP_PROVIDER)
        from .local_sms import LOCAL_PROVIDER, LocalDevelopmentSMSProvider, local_otp_configuration_valid, private_outbox
        if not isinstance(provider_class, type) or not issubclass(provider_class, SMSProvider):
            raise DeliveryUnavailable()
        if provider_class is LocalDevelopmentSMSProvider:
            if settings.PORTAL_OTP_PROVIDER != LOCAL_PROVIDER or not local_otp_configuration_valid():
                raise DeliveryUnavailable()
            with private_outbox():
                pass
        elif provider_class.is_test_provider:
            raise DeliveryUnavailable()
        return provider_class()
    except Exception as exc:
        raise DeliveryUnavailable() from exc
