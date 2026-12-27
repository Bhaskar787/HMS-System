"""Purpose-bound OTP challenges with database-serialized abuse counters."""
import hashlib
import hmac
import json
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core import crypto
from apps.core.audit import record_security_event
from apps.patients.normalize import normalize_contact
from .models import OTPAbuseBucket, OTPChallenge
from .sms import DeliveryUnavailable, sms_provider


def _local_delivery_allowed(request):
    from .local_sms import LOCAL_PROVIDER, local_otp_configuration_valid, local_request_allowed
    return (settings.PORTAL_OTP_PROVIDER != LOCAL_PROVIDER
            or (local_otp_configuration_valid() and local_request_allowed(request)))


class OTPError(Exception):
    def __init__(self, message="Unable to verify this request. Please try again.", status=400, retry_after=0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def mobile_number(value):
    phone = normalize_contact("mobile", value)
    if not re.fullmatch(r"9[78][0-9]{8}", phone):
        raise OTPError("Enter a valid Nepal mobile number.")
    return phone


def keyed(domain, value):
    return hmac.new(settings.PORTAL_OTP_HMAC_KEY.encode(),
                    f"{domain}:{value}".encode(), hashlib.sha256).hexdigest()


def _bucket(key, now):
    bucket, _ = OTPAbuseBucket.objects.get_or_create(key=key, defaults={"window_start": now})
    bucket = OTPAbuseBucket.objects.select_for_update().get(pk=bucket.pk)
    if now >= bucket.window_start + timedelta(seconds=settings.PORTAL_OTP_WINDOW_SECONDS):
        bucket.window_start = now
        bucket.count = 0
    return bucket


def _audit(request, action, result):
    record_security_event(request=request, action=f"portal.otp.{action}", result=result,
                          resource_type="otp_challenge")


def start_challenge(*, purpose, phone, payload, deliverable, request):
    # Check configuration before accepting any request, including decoy requests.
    try:
        provider = sms_provider()
        from .local_sms import LocalDevelopmentSMSProvider, allowed_phone
        if isinstance(provider, LocalDevelopmentSMSProvider) and (
            not _local_delivery_allowed(request) or not allowed_phone(phone)
        ):
            raise DeliveryUnavailable()
    except DeliveryUnavailable:
        _audit(request, "delivery", "unavailable")
        raise OTPError("Mobile verification is temporarily unavailable.", 503)
    now = timezone.now()
    contact_key = keyed("contact", phone)
    ip_key = keyed("send-ip", request.META.get("REMOTE_ADDR", "unknown"))
    with transaction.atomic():
        buckets = {key: _bucket(key, now) for key in sorted([contact_key, ip_key])}
        contact, ip = buckets[contact_key], buckets[ip_key]
        cooldown = settings.PORTAL_OTP_RESEND_SECONDS
        if contact.last_request:
            remaining = cooldown - int((now - contact.last_request).total_seconds())
            if remaining > 0:
                raise OTPError("Please wait before requesting another code.", 429, remaining)
        if contact.count >= settings.PORTAL_OTP_CONTACT_SEND_LIMIT or ip.count >= settings.PORTAL_OTP_IP_SEND_LIMIT:
            raise OTPError("Too many requests. Please try again later.", 429, settings.PORTAL_OTP_WINDOW_SECONDS)
        for bucket in buckets.values():
            bucket.count += 1
            bucket.last_request = now if bucket is contact else bucket.last_request
            bucket.save()
        OTPChallenge.objects.filter(contact_key=contact_key, purpose=purpose, consumed_at__isnull=True).update(consumed_at=now)
        challenge = OTPChallenge(purpose=purpose, contact_key=contact_key, created_at=now,
                                 expires_at=now + timedelta(seconds=settings.PORTAL_OTP_TTL_SECONDS),
                                 deliverable=deliverable)
        code = f"{secrets.randbelow(1_000_000):06d}"
        challenge.code_digest = keyed("code", f"{challenge.pk}:{purpose}:{phone}:{code}")
        from .local_sms import local_provider_enabled
        payload = {**payload, "_delivery_scope": "local" if local_provider_enabled() else "trusted"}
        challenge.payload = crypto.encrypt(json.dumps(payload, default=str))
        challenge.save()
        _audit(request, "requested", "success")
    if deliverable:
        try:
            provider.send_code(phone, code)
        except Exception:
            OTPChallenge.objects.filter(pk=challenge.pk).update(consumed_at=timezone.now())
            _audit(request, "delivery", "failure")
            raise OTPError("Mobile verification is temporarily unavailable.", 503) from None
    return {"challenge_id": str(challenge.pk), "expires_in": settings.PORTAL_OTP_TTL_SECONDS,
            "resend_after": settings.PORTAL_OTP_RESEND_SECONDS}


def consume_challenge(*, challenge_id, purpose, code, request, complete):
    """Run completion and consumption together. Failed attempts commit independently."""
    if not _local_delivery_allowed(request) or len(settings.PORTAL_OTP_HMAC_KEY) < 32:
        raise OTPError("Mobile verification is temporarily unavailable.", 503)
    now = timezone.now()
    error = None
    result = None
    with transaction.atomic():
        challenge = OTPChallenge.objects.select_for_update().filter(pk=challenge_id, purpose=purpose).first()
        if challenge is None:
            error = OTPError()
        else:
            keys = sorted([keyed("verify-contact", challenge.contact_key),
                           keyed("verify-ip", request.META.get("REMOTE_ADDR", "unknown"))])
            buckets = [_bucket(key, now) for key in keys]
            now = timezone.now()
            if any(b.count >= limit for b, limit in zip(buckets, [
                # Limits are selected by key, independently of lock order.
                settings.PORTAL_OTP_CONTACT_VERIFY_LIMIT if key == keyed("verify-contact", challenge.contact_key)
                else settings.PORTAL_OTP_IP_VERIFY_LIMIT for key in keys
            ])):
                error = OTPError("Too many attempts. Please try again later.", 429, settings.PORTAL_OTP_WINDOW_SECONDS)
            else:
                for bucket in buckets:
                    bucket.count += 1
                    bucket.save()
                if challenge.consumed_at:
                    error = OTPError()
                elif challenge.expires_at <= now:
                    _audit(request, "expired", "failure")
                    error = OTPError("This code has expired. Request a new code.")
                elif challenge.attempts >= settings.PORTAL_OTP_MAX_ATTEMPTS:
                    error = OTPError("Too many attempts. Request a new code later.", 429)
                else:
                    challenge.attempts += 1
                    challenge.save(update_fields=["attempts"])
                    payload = json.loads(crypto.decrypt(challenge.payload))
                    from .local_sms import local_provider_enabled
                    scope = "local" if local_provider_enabled() else "trusted"
                    expected = keyed("code", f"{challenge.pk}:{purpose}:{payload['phone']}:{code}")
                    if (payload.get("_delivery_scope") != scope or not challenge.deliverable
                            or not hmac.compare_digest(challenge.code_digest, expected)):
                        _audit(request, "verification", "failure")
                        if challenge.attempts >= settings.PORTAL_OTP_MAX_ATTEMPTS:
                            _audit(request, "exhausted", "failure")
                            error = OTPError("Too many attempts. Request a new code later.", 429)
                        else:
                            error = OTPError()
                    else:
                        try:
                            with transaction.atomic():
                                result = complete(payload)
                        except OTPError as exc:
                            error = exc
                            _audit(request, "completion", "failure")
                        else:
                            challenge.consumed_at = now
                            challenge.payload = ""
                            challenge.code_digest = ""
                            challenge.save(update_fields=["consumed_at", "payload", "code_digest"])
                            _audit(request, "verification", "success")
    if error:
        raise error
    return result
