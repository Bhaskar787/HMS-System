"""Post-commit staff credential delivery. Message bodies never enter audit records."""
import json
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit, quote

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from apps.core import crypto
from apps.core.audit import record_security_event
from .models import StaffEmailDelivery
from .sessions import credential_hash, invitation_hash


class StaffEmailUnavailable(Exception):
    pass


def trusted_login_url():
    value = settings.STAFF_LOGIN_URL
    parsed = urlsplit(value)
    local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path != "/login" or not (parsed.scheme == "https" or (
                parsed.scheme == "http" and local and settings.HMS_ENVIRONMENT == "development" and settings.DEBUG))):
        raise StaffEmailUnavailable()
    return value


@contextmanager
def local_mail_directory():
    db = settings.DATABASES.get("default", {})
    if not (settings.HMS_ENVIRONMENT == "development" and settings.DEBUG
            and db.get("ENGINE") == "django.db.backends.postgresql"
            and db.get("HOST") in ("localhost", "127.0.0.1", "::1")
            and re.fullmatch(r"(?:hms_db|(?:test_)?hms_otp_dev_[a-z0-9_]+)", str(db.get("NAME", "")))
            and not db.get("OPTIONS") and not os.environ.get("PGHOSTADDR") and not os.environ.get("PGSERVICE")):
        raise StaffEmailUnavailable()
    path = Path(settings.STAFF_EMAIL_OUTBOX)
    if not path.is_absolute() or path.resolve() != path or path.is_relative_to(Path(settings.BASE_DIR).parent):
        raise StaffEmailUnavailable()
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise StaffEmailUnavailable()
        yield fd
    finally:
        os.close(fd)


def deliver_message(delivery_id, recipient, subject, body, html_body):
    if not settings.STAFF_EMAIL_FROM:
        raise StaffEmailUnavailable()
    if settings.STAFF_EMAIL_MODE == "local":
        if not recipient.lower().endswith("@example.test"):
            raise StaffEmailUnavailable()
        with local_mail_directory() as fd:
            handle = os.open(str(delivery_id) + ".mail", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=fd)
            with os.fdopen(handle, "w") as stream:
                stream.write(crypto.encrypt(json.dumps({"subject": subject, "body": body,
                    "html_body": html_body, "recipient": recipient})))
    elif settings.STAFF_EMAIL_MODE == "smtp":
        if not settings.EMAIL_HOST or not settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL:
            raise StaffEmailUnavailable()
        connection = get_connection("django.core.mail.backends.smtp.EmailBackend", host=settings.EMAIL_HOST,
            port=settings.EMAIL_PORT, username=settings.EMAIL_HOST_USER, password=settings.EMAIL_HOST_PASSWORD,
            use_tls=True, timeout=10)
        message = EmailMultiAlternatives(subject, body, settings.STAFF_EMAIL_FROM, [recipient], connection=connection)
        message.attach_alternative(html_body, "text/html")
        if message.send() != 1:
            raise StaffEmailUnavailable()
    else:
        raise StaffEmailUnavailable()


def queue_staff_email(*, user, staff, purpose, credential, delivery, actor):
    """Called in the account transaction. Retries issue a new credential."""
    expected_digest = invitation_hash(user.pk, credential) if purpose == "invite" else credential_hash(credential)
    user_id, staff_code, facility_id = user.pk, staff.staff_code, staff.facility_id
    recipient, name, username = user.email, staff.full_name, user.username
    delivery_id = delivery.pk
    expires = user.credential_expires_at

    def send_after_commit():
        from django.contrib.auth import get_user_model
        current = get_user_model().objects.filter(pk=user_id).values("credential_digest", "is_active", "email").first()
        if not current or not current["is_active"] or current["credential_digest"] != expected_digest or current["email"] != recipient:
            StaffEmailDelivery.objects.filter(pk=delivery_id).update(status="cancelled")
            return
        success = False
        try:
            url = trusted_login_url()
            if not recipient or not settings.STAFF_EMAIL_FROM:
                raise StaffEmailUnavailable()
            action_url = url
            if purpose == "invite":
                subject = "Your HMS staff invitation"
                instructions = f"Sign in with your username and this one-time 8-digit code.\nTemporary code: {credential}\nThen choose a new password."
            else:
                subject = "HMS password reset"
                link = url + "/setup-password#token=" + quote(credential, safe="")
                action_url = link
                instructions = f"Open this one-time password reset link to choose a new password.\n{link}"
            body = (f"Hello {name},\n\nUsername: {username}\nHMS login: {url}\n{instructions}\n"
                    f"Expires: {expires.isoformat()}\nSupport: {settings.STAFF_SUPPORT_CONTACT}\n")
            html_body = render_to_string("identity/staff_email.html", {
                "name": name, "username": username, "purpose": purpose, "action_url": action_url,
                "code": credential if purpose == "invite" else None,
                "expires": expires.isoformat(), "support": settings.STAFF_SUPPORT_CONTACT,
            })
            deliver_message(delivery_id, recipient, subject, body, html_body)
            success = True
        except Exception:
            # Transport exceptions may contain addresses, credentials or message bodies.
            pass
        StaffEmailDelivery.objects.filter(pk=delivery_id).update(
            status="sent" if success else "failed", sent_at=timezone.now() if success else None)
        from apps.core.models import Facility
        record_security_event(request=None, actor=actor, facility=Facility.objects.get(pk=facility_id),
            action="staff.email.sent" if success else "staff.email.failed", result="success" if success else "failure",
            resource_type="staff", resource_id=staff_code, metadata={"purpose": purpose})

    transaction.on_commit(send_after_commit)
