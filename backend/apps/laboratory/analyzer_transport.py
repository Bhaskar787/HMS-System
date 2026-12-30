"""Bounded synthetic wire contract and machine-only authentication."""
import json
import re
from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
from uuid import UUID

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import APIException, AuthenticationFailed, ParseError, UnsupportedMediaType
from rest_framework.throttling import SimpleRateThrottle

from .analyzer_access import require_analyzer_environment
from .models import LabInstrumentCredential

MAX_BYTES = 16_384
MIN_PROFILE_BYTES = 512
TOKEN = re.compile(r"Analyzer ([0-9a-f]{32})\.([A-Za-z0-9_-]{43})")
MESSAGE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")
SPECIMEN = re.compile(r"SIM-[A-Z0-9][A-Z0-9_-]{0,47}")
TEST_CODE = re.compile(r"[A-Z][A-Z0-9_-]{0,31}")
WIRE_FIELDS = {"schema_version", "message_id", "specimen_reference", "observations"}
OBSERVATION_FIELDS = {"test_code", "value", "unit"}


class PayloadTooLarge(APIException):
    status_code = 413
    default_detail = "Analyzer payload exceeds the configured limit."
    default_code = "payload_too_large"


def digest_secret(secret):
    # The credential is a uniformly random 256-bit secret. Store only its digest.
    return sha256(secret.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class MachinePrincipal:
    instrument_id: UUID
    is_authenticated = True


class AnalyzerAuthentication(BaseAuthentication):
    def authenticate(self, request):
        require_analyzer_environment(request)
        if request.query_params or any(key in request.headers for key in ("X-Facility-Code", "X-Department-Code")):
            raise AuthenticationFailed("Invalid analyzer credential.")
        match = TOKEN.fullmatch(request.headers.get("Authorization", ""))
        if match is None:
            raise AuthenticationFailed("Invalid analyzer credential.")
        credential = LabInstrumentCredential.objects.filter(
            pk=match[1], revoked_at__isnull=True,
        ).first()
        if not compare_digest(digest_secret(match[2]), credential.secret_digest if credential else "0" * 64) or not credential:
            raise AuthenticationFailed("Invalid analyzer credential.")
        return MachinePrincipal(credential.instrument_id), credential.pk

    def authenticate_header(self, request):
        return "Analyzer"


class AnalyzerIPThrottle(SimpleRateThrottle):
    scope = "analyzer_intake_ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class AnalyzerDeviceThrottle(SimpleRateThrottle):
    scope = "analyzer_intake_device"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": request.user.instrument_id}


def read_payload(request, maximum):
    if request.content_type.lower() not in {"application/json", "application/json; charset=utf-8"}:
        raise UnsupportedMediaType("expected application/json")
    if request.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise UnsupportedMediaType("expected identity content encoding")
    length = request.META.get("CONTENT_LENGTH", "")
    if not isinstance(length, str) or not re.fullmatch(r"[0-9]{1,10}", length):
        raise ParseError("A bounded content length is required.")
    if int(length) > maximum:
        raise PayloadTooLarge()
    data = request.stream.read(maximum + 1) if request.stream else b""
    if len(data) > maximum:
        raise PayloadTooLarge()
    if not data or len(data) != int(length):
        raise ParseError("Invalid analyzer body framing.")
    return data


def _unique_object(pairs):
    parsed = {}
    for key, value in pairs:
        if key in parsed:
            raise ValueError
        parsed[key] = value
    return parsed


def _reject_constant(_value):
    raise ValueError


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _measurement(value):
    return isinstance(value, str) and 1 <= len(value) <= 64 and value.isascii() and value.isprintable()


def _observation(value):
    return (isinstance(value, dict) and value.keys() == OBSERVATION_FIELDS
            and _matches(TEST_CODE, value["test_code"]) and _measurement(value["value"])
            and isinstance(value["unit"], str) and len(value["unit"]) <= 24
            and (not value["unit"] or _measurement(value["unit"])))


def validate_payload(data):
    """Return a safe external ID and reason without echoing any payload values."""
    try:
        payload = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (UnicodeError, ValueError, RecursionError):
        return None, "invalid_json"
    if not isinstance(payload, dict):
        return None, "invalid_contract"
    identifier = payload.get("message_id")
    identifier = identifier if _matches(MESSAGE_ID, identifier) else None
    if payload.keys() != WIRE_FIELDS or not identifier:
        return identifier, "invalid_contract"
    if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
        return identifier, "unsupported_version"
    observations = payload["observations"]
    if (not _matches(SPECIMEN, payload["specimen_reference"]) or not isinstance(observations, list)
            or not 1 <= len(observations) <= 48 or not all(_observation(value) for value in observations)):
        return identifier, "invalid_contract"
    return identifier, ""
