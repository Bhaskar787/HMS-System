"""Opt-in local delivery for isolated synthetic development databases only."""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import DisallowedHost

from .sms import DeliveryUnavailable, SMSProvider

LOCAL_PROVIDER = "apps.portal.local_sms.LocalDevelopmentSMSProvider"
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
PHONE = re.compile(r"9800000[0-9]{3}")
ENTRY = re.compile(r"[0-9a-f]{64}\.otp")
CLAIM = re.compile(r"[0-9a-f]{64}\.claim\.[0-9a-f]{32}")


def local_otp_configuration_valid():
    db = settings.DATABASES.get("default", {})
    phones = settings.PORTAL_DEV_OTP_PHONES
    return bool(
        settings.HMS_ENVIRONMENT == "development" and settings.DEBUG
        and db.get("ENGINE") == "django.db.backends.postgresql"
        and db.get("HOST") in LOOPBACK
        and (
            (settings.PORTAL_DEV_OTP_ISOLATED and
             re.fullmatch(r"(?:test_)?hms_otp_dev_[a-z0-9_]+", str(db.get("NAME", ""))))
            or (getattr(settings, "PORTAL_DEV_OTP_ALLOW_HMS_DB", False)
                and db.get("NAME") == "hms_db" and str(db.get("PORT", "")) == "5433"
                and not db.get("OPTIONS") and not os.environ.get("PGHOSTADDR")
                and not os.environ.get("PGSERVICE"))
        )
        and settings.ALLOWED_HOSTS and set(settings.ALLOWED_HOSTS) <= LOOPBACK
        and phones and all(PHONE.fullmatch(p) for p in phones)
        and len(settings.PORTAL_OTP_HMAC_KEY) >= 32
        and settings.PORTAL_DEV_OTP_OUTBOX
    )


def local_provider_enabled():
    return settings.PORTAL_OTP_PROVIDER == LOCAL_PROVIDER


def local_request_allowed(request):
    try:
        remote = ipaddress.ip_address(request.META.get("REMOTE_ADDR", ""))
        host = urlsplit("//" + request.get_host()).hostname
        return remote.is_loopback and host in LOOPBACK
    except (ValueError, DisallowedHost):
        return False


def allowed_phone(phone):
    return bool(PHONE.fullmatch(phone) and phone in settings.PORTAL_DEV_OTP_PHONES)


@contextmanager
def private_outbox():
    if not local_otp_configuration_valid():
        raise DeliveryUnavailable()
    path = Path(settings.PORTAL_DEV_OTP_OUTBOX)
    try:
        # Require an existing private directory outside the repository.
        if not path.is_absolute() or path.resolve() != path or path.is_relative_to(Path(settings.BASE_DIR).parent):
            raise DeliveryUnavailable()
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise DeliveryUnavailable()
            yield fd
        finally:
            os.close(fd)
    except (OSError, ValueError) as exc:
        raise DeliveryUnavailable() from exc


def _key(domain, value):
    return hmac.new(settings.PORTAL_OTP_HMAC_KEY.encode(),
                    (domain + ":" + value).encode(), hashlib.sha256).digest()


def _cipher():
    return Fernet(base64.urlsafe_b64encode(_key("local-outbox-encryption", "v1")))


def _name(phone):
    return _key("local-outbox-phone", phone).hex() + ".otp"


def _read(fd, name):
    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    with os.fdopen(handle, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > 4096):
            raise DeliveryUnavailable()
        return json.loads(_cipher().decrypt(stream.read()))


def purge_expired(fd):
    removed = 0
    for name in os.listdir(fd):
        if not (ENTRY.fullmatch(name) or CLAIM.fullmatch(name)):
            continue
        try:
            entry = _read(fd, name)
            if entry["expires_at"] > time.time():
                continue
        except (OSError, ValueError, KeyError, TypeError, InvalidToken, DeliveryUnavailable):
            continue
        try:
            os.unlink(name, dir_fd=fd)
            removed += 1
        except FileNotFoundError:
            pass
    return removed


class LocalDevelopmentSMSProvider(SMSProvider):
    is_test_provider = True

    def send_code(self, mobile, code):
        if not allowed_phone(mobile) or not re.fullmatch(r"[0-9]{6}", code):
            raise DeliveryUnavailable()
        with private_outbox() as fd:
            purge_expired(fd)
            expiry = time.time() + min(120, settings.PORTAL_OTP_TTL_SECONDS)
            data = _cipher().encrypt(json.dumps({"code": code, "expires_at": expiry}).encode())
            tmp = _name(mobile)[:64] + ".claim." + secrets.token_hex(16)
            handle = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            try:
                with os.fdopen(handle, "wb") as stream:
                    stream.write(data)
                os.replace(tmp, _name(mobile), src_dir_fd=fd, dst_dir_fd=fd)
            finally:
                try:
                    os.unlink(tmp, dir_fd=fd)
                except FileNotFoundError:
                    pass


def retrieve_local_code(phone):
    if settings.PORTAL_OTP_PROVIDER != LOCAL_PROVIDER or not allowed_phone(phone):
        raise DeliveryUnavailable()
    with private_outbox() as fd:
        purge_expired(fd)
        name = _name(phone)
        claim = name[:64] + ".claim." + secrets.token_hex(16)
        try:
            os.rename(name, claim, src_dir_fd=fd, dst_dir_fd=fd)
        except FileNotFoundError:
            raise DeliveryUnavailable() from None
        try:
            entry = _read(fd, claim)
            if entry["expires_at"] <= time.time():
                raise DeliveryUnavailable()
            return entry["code"]
        except (OSError, ValueError, KeyError, TypeError, InvalidToken):
            raise DeliveryUnavailable() from None
        finally:
            os.unlink(claim, dir_fd=fd)
