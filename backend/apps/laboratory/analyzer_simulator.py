"""Loopback-only client for the public synthetic analyzer intake contract."""
from http.client import HTTPConnection, HTTPException
import json
import re
from secrets import token_hex

from .analyzer_transport import MAX_BYTES, TOKEN, validate_payload
from .specimen_models import BARCODE_PATTERN

ENDPOINT = "/api/v1/laboratory/device/inbox/"
HOSTS = {"127.0.0.1", "::1"}
SCENARIOS = (
    "valid", "duplicate", "conflict", "unknown-barcode", "invalid-unit", "unmapped-code",
    "stale-profile", "suspended", "revoked",
)


class SimulationError(Exception):
    pass


def _encode(message):
    payload = json.dumps(message, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    if len(payload) > MAX_BYTES or validate_payload(payload)[1]:
        raise SimulationError("Supply observations and identifiers that conform to the synthetic v1 contract.")
    return payload


def _changed(original, alternative, fallback):
    return fallback if original == alternative else alternative


def messages(scenario, barcode, observations, message_id=None):
    if scenario not in SCENARIOS:
        raise SimulationError("Unknown simulation scenario.")
    if scenario == "unknown-barcode":
        barcode = token_hex(12).upper()
    if not barcode or not re.fullmatch(BARCODE_PATTERN, barcode):
        raise SimulationError("Supply the exact uppercase 24-character barcode of a synthetic specimen.")
    rows = [dict(zip(("test_code", "value", "unit"), row, strict=True)) for row in observations]
    if not rows:
        raise SimulationError("Supply at least one synthetic observation.")
    if scenario == "invalid-unit":
        rows[0]["unit"] = _changed(rows[0]["unit"], "SIM_BAD_UNIT", "SIM_WRONG_UNIT")
    if scenario == "unmapped-code":
        rows[0]["test_code"] = _changed(rows[0]["test_code"], "SIM_UNMAPPED", "SIM_UNKNOWN_CODE")
    envelope = {
        "schema_version": 1, "message_id": message_id or f"SIM-{token_hex(12)}",
        "specimen_reference": f"SIM-{barcode}", "observations": rows,
    }
    first = _encode(envelope)
    if scenario == "duplicate":
        return [(first, {200, 202}), (first, {200})]
    if scenario == "conflict":
        rows[0]["value"] = _changed(rows[0]["value"], "9.99", "9.98")
        return [(first, {200, 202}), (_encode(envelope), {409})]
    return [(first, {401} if scenario in {"suspended", "revoked"} else {200, 202})]


def deliver(host, port, authorization, deliveries):
    if host not in HOSTS or type(port) is not int or not 1 <= port <= 65535:
        raise SimulationError("Use a literal loopback address and a valid port.")
    if not TOKEN.fullmatch(authorization):
        raise SimulationError("A valid device authorization value is required.")
    safe_fields = {"receipt_id", "status", "reason", "replayed", "received_at"}
    for body, expected in deliveries:
        connection = HTTPConnection(host, port, timeout=5)
        try:
            connection.request("POST", ENDPOINT, body, {
                "Authorization": authorization, "Content-Type": "application/json", "Accept": "application/json",
            })
            response = connection.getresponse()
            data = response.read(4097)
        except (OSError, HTTPException, ValueError) as error:
            raise SimulationError("Could not complete the loopback intake request.") from error
        finally:
            connection.close()
        if response.status not in expected:
            raise SimulationError(f"Unexpected intake HTTP status {response.status}.")
        result = {"http_status": response.status}
        if response.status != 401:
            if len(data) > 4096:
                raise SimulationError("The receipt response exceeded the expected size.")
            try:
                receipt = json.loads(data)
            except (UnicodeError, ValueError) as error:
                raise SimulationError("Intake did not return a JSON receipt.") from error
            if not isinstance(receipt, dict) or not safe_fields <= receipt.keys():
                raise SimulationError("Intake did not return the expected receipt fields.")
            result.update({key: receipt[key] for key in sorted(safe_fields)})
        yield result
