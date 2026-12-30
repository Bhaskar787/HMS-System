"""The simulator exercises the machine HTTP boundary without exposing secrets."""
from io import StringIO
from json import loads
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from rest_framework.exceptions import PermissionDenied

from .analyzer_simulator import ENDPOINT, SimulationError, deliver, messages

BARCODE = "A" * 24
AUTHORIZATION = "Analyzer " + "a" * 32 + "." + "b" * 43
OBSERVATIONS = [("SIM_A", "1.10", ""), ("SIM_B", "2.25", "WIRE_U")]


class AnalyzerSimulatorTests(SimpleTestCase):
    def test_duplicate_reuses_exact_bytes_and_conflict_keeps_identifier(self):
        first, second = messages("duplicate", BARCODE, OBSERVATIONS, "SIM-ID")
        self.assertEqual(first[0], second[0])
        first, second = messages("conflict", BARCODE, OBSERVATIONS, "SIM-ID")
        a, b = loads(first[0]), loads(second[0])
        self.assertEqual(a["message_id"], b["message_id"])
        self.assertNotEqual(a["observations"][0]["value"], b["observations"][0]["value"])
        self.assertEqual(second[1], {409})
        self.assertEqual(len(a["observations"]), 2)

    def test_situations_keep_a_valid_synthetic_envelope(self):
        for scenario in ("unknown-barcode", "invalid-unit", "unmapped-code", "stale-profile", "revoked", "suspended"):
            [(body, expected)] = messages(scenario, BARCODE, OBSERVATIONS)
            parsed = loads(body)
            self.assertEqual(parsed["schema_version"], 1)
            if scenario in {"revoked", "suspended"}:
                self.assertEqual(expected, {401})
            if scenario == "unknown-barcode":
                self.assertNotEqual(parsed["specimen_reference"], "SIM-" + BARCODE)

    def test_only_loopback_and_machine_credentials_are_accepted(self):
        fixture = messages("valid", BARCODE, OBSERVATIONS)
        with patch("apps.laboratory.analyzer_simulator.HTTPConnection") as connect:
            for host, port, credential in (("example.test", 8011, AUTHORIZATION), ("127.0.0.1", 0, AUTHORIZATION),
                                            ("127.0.0.1", 8011, "Bearer staff")):
                with self.assertRaises(SimulationError):
                    list(deliver(host, port, credential, fixture))
            connect.assert_not_called()

    def test_http_delivery_uses_the_receipt_contract_and_never_follows_redirects(self):
        fixture = messages("valid", BARCODE, OBSERVATIONS)
        with patch("apps.laboratory.analyzer_simulator.HTTPConnection") as connect:
            transport = connect.return_value
            reply = transport.getresponse.return_value
            reply.status = 202
            reply.read.return_value = (b'{"receipt_id":"opaque","status":"received","reason":"",'
                                       b'"received_at":"2026-12-29T10:00:00Z","replayed":false,"raw":"hidden"}')
            outcome = list(deliver("127.0.0.1", 8011, AUTHORIZATION, fixture))[0]
            self.assertNotIn("raw", outcome)
            self.assertNotIn(AUTHORIZATION, str(outcome))
            self.assertEqual(transport.request.call_args.args[:3], ("POST", ENDPOINT, fixture[0][0]))
            self.assertEqual(transport.request.call_args.args[3]["Authorization"], AUTHORIZATION)
            transport.reset_mock()
            reply.status = 307
            with self.assertRaisesRegex(SimulationError, "307"):
                list(deliver("127.0.0.1", 8011, AUTHORIZATION, fixture))
            transport.request.assert_called_once()
            transport.close.assert_called_once()

    @override_settings(ANALYZER_SYNTHETIC_INTAKE_ENABLED=True)
    def test_command_refuses_non_disposable_database_before_sending(self):
        prefix = "apps.laboratory.management.commands.simulate_analyzer."
        with patch(prefix + "require_synthetic_database", side_effect=PermissionDenied), patch(prefix + "deliver") as send:
            with self.assertRaisesRegex(CommandError, "isolated"):
                call_command("simulate_analyzer", "--port", "8011", "--barcode", BARCODE,
                             "--observation", "SIM_A", "1.10", "", stdout=StringIO())
            send.assert_not_called()
