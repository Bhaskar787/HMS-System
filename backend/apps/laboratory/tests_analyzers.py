"""Analyzer permissions, private receipts and transactional concurrency."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
import json
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core import crypto
from apps.core.models import Department, Facility, SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.identity.models import PractitionerProfile, RoleAssignment, RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac

from .models import LabAnalyzerIntakeEvent, LabAnalyzerMessage, LabInstrument, LabInstrumentCredential, LabInstrumentProfile, LabResultSet
from .tests import client_for, staff
from .tests_orders import ORDER_SETTINGS

ROOT = "/api/v1/laboratory/"
DEVICES = ROOT + "instruments/"
INBOX = ROOT + "device/inbox/"
SETTINGS = {**ORDER_SETTINGS, "ANALYZER_SYNTHETIC_INTAKE_ENABLED": True}


def message(identifier="SYN-001", **fields):
    return json.dumps({
        "schema_version": 1, "message_id": identifier, "specimen_reference": "SIM-PROBE-42",
        "observations": [{"test_code": "SIM_TEST", "value": "4.700", "unit": "SIM_UNIT"}], **fields,
    }).encode()


class AnalyzerFixtures:
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", group_code="A01", name="Synthetic facility")
        self.lab = Department.objects.create(facility=self.facility, code="LAB", name="Synthetic lab", is_clinical=True)
        self.alt = Department.objects.create(facility=self.facility, code="ALT", name="Alternate lab", is_clinical=True)
        set_module_enabled(self.facility, "analyzers", True)
        self.manager = staff(self.facility, "Hospital administrator", "synth-analyzer-admin")
        self.pathologist = staff(self.facility, "Pathologist", "synth-analyzer-path", clinical=True)

    def call(self, actor, path, data=None, *, expected=200, department="LAB", no_store=True):
        client = client_for(actor)
        context = {"HTTP_HOST": "localhost", "HTTP_X_DEPARTMENT_CODE": department}
        response = client.get(path, **context) if data is None else client.post(path, data, format="json", **context)
        self.assertEqual(response.status_code, expected, response.data)
        if no_store:
            self.assertEqual(response["Cache-Control"], "private, no-store")
        return response.data

    def register(self, code="SYNTH-1", **kwargs):
        return self.call(self.manager, DEVICES, {"code": code, "name": "Synthetic analyzer"}, expected=201, **kwargs)

    def profile(self, device, latest=0, maximum=16384, actor=None):
        return self.call(actor or self.manager, DEVICES + f"{device['id']}/profiles/", {
            "expected_latest": latest, "interface": "synthetic_json", "message_version": 1, "max_payload_bytes": maximum,
        }, expected=201)

    def activate(self, device, profile, actor=None, expected=200):
        return self.call(actor or self.pathologist, DEVICES + f"{device['id']}/profiles/{profile['id']}/activate/", {},
                         expected=expected)

    def rotate(self, device, latest=None, expected=201):
        return self.call(self.manager, DEVICES + f"{device['id']}/credentials/rotate/", {
            "expected_latest_credential": latest,
        }, expected=expected)

    def enabled(self, code="SYNTH-1", maximum=16384):
        device = self.register(code)
        profile = self.profile(device, maximum=maximum)
        self.assertTrue(self.activate(device, profile)["approved"])
        return device, profile, self.rotate(device)

    def post(self, token, payload, **headers):
        return APIClient().post(INBOX, payload, content_type="application/json", HTTP_HOST="localhost",
                                HTTP_AUTHORIZATION=token, **headers)

    def receipt(self, key, payload=None, expected=202, **headers):
        response = self.post(key, message() if payload is None else payload, **headers)
        self.assertEqual(response.status_code, expected, getattr(response, "data", None))
        self.assertEqual(response["Cache-Control"], "private, no-store")
        return response.data


@override_settings(**SETTINGS)
class AnalyzerTests(AnalyzerFixtures, TestCase):
    def test_machine_payload_is_private_and_independent_of_clinical_results(self):
        device, profile, key = self.enabled()
        payload = message()
        receipt = self.receipt(key["authorization"], payload)
        row = LabAnalyzerMessage.objects.get(pk=receipt["receipt_id"])
        self.assertEqual(str(row.profile_id), profile["id"])
        self.assertEqual(str(row.instrument_id), str(device["id"]))
        self.assertEqual(row.content_hash, sha256(payload).hexdigest())
        self.assertEqual(b64decode(crypto.decrypt(row.encrypted_payload)), payload)
        self.assertNotIn("SIM-PROBE-42", row.encrypted_payload)
        self.assertEqual(list(row.events.values_list("kind", flat=True)), ["received", "validated"])
        self.assertFalse(LabResultSet.objects.exists())
        detail = self.call(self.manager, DEVICES + f"{device['id']}/")
        self.assertEqual(detail["latest_credential"]["id"], key["id"])
        self.assertNotIn("authorization", detail["latest_credential"])
        self.assertNotIn("secret_digest", detail["latest_credential"])
        self.assertNotIn("payload", receipt)
        self.assertNotIn(key["authorization"].split(".")[-1], str(list(SecurityAuditEvent.objects.values_list("metadata", flat=True))))
        self.assertNotIn("SIM-PROBE-42", str(list(SecurityAuditEvent.objects.values_list("metadata", flat=True))))

    def test_lost_ack_replay_and_changed_bytes_are_retained_once(self):
        _, _, key = self.enabled()
        token = key["authorization"]
        first = self.receipt(token)
        replay = self.receipt(token, expected=200)
        self.assertEqual(replay["receipt_id"], first["receipt_id"])
        self.assertTrue(replay["replayed"])
        changed = message() + b" "
        conflict = self.receipt(token, changed, expected=409)
        self.assertEqual(conflict["reason"], "identifier_conflict")
        self.assertEqual(self.receipt(token, changed, expected=409)["receipt_id"], conflict["receipt_id"])
        self.assertEqual(str(LabAnalyzerMessage.objects.get(pk=conflict["receipt_id"]).conflicts_with_id), first["receipt_id"])
        self.assertEqual(LabAnalyzerMessage.objects.count(), 2)
        self.assertEqual(LabAnalyzerIntakeEvent.objects.count(), 4)

    def test_malformed_and_invalid_envelopes_are_quarantined(self):
        _, _, key = self.enabled(maximum=512)
        token = key["authorization"]
        for payload, reason in (
            (b"not JSON", "invalid_json"),
            (b'{"message_id":"A","message_id":"B"}', "invalid_json"),
            (b"\xff", "invalid_json"),
            (message("OLD", schema_version=2), "unsupported_version"),
            (message("EXTRA", unexpected=True), "invalid_contract"),
            (message("WRONG", specimen_reference="real-looking"), "invalid_contract"),
        ):
            with self.subTest(reason=reason):
                ret = self.receipt(token, payload)
                self.assertEqual((ret["status"], ret["reason"]), ("quarantined", reason))
                self.assertEqual(self.receipt(token, payload, expected=200)["receipt_id"], ret["receipt_id"])
        self.receipt(token, b" " * 513, expected=413)
        self.receipt(token, b"", expected=400)
        self.assertEqual(LabAnalyzerMessage.objects.count(), 6)

    def test_credentials_are_dedicated_rotated_and_revoked(self):
        device, _, first = self.enabled()
        self.receipt("Bearer " + first["authorization"].split()[1], expected=401)
        self.receipt("", expected=401)
        self.receipt(first["authorization"][:-1], expected=401)
        self.receipt(first["authorization"], expected=401, HTTP_X_DEPARTMENT_CODE="ALT")
        self.receipt(first["authorization"], expected=401, HTTP_X_FACILITY_CODE="Z01")
        staff_token = client_for(self.manager)._credentials["HTTP_AUTHORIZATION"]
        self.receipt(staff_token, expected=401)
        result = APIClient().get(DEVICES, HTTP_HOST="localhost", HTTP_AUTHORIZATION=first["authorization"])
        self.assertEqual(result.status_code, 401)
        second = self.rotate(device, first["id"])
        self.rotate(device, first["id"], expected=409)
        self.receipt(first["authorization"], expected=401)
        self.receipt(second["authorization"])
        route = DEVICES + f"{device['id']}/credentials/{second['id']}/revoke/"
        self.assertIsNotNone(self.call(self.manager, route, {})["revoked_at"])
        self.call(self.manager, route, {})
        self.receipt(second["authorization"], expected=401)
        self.assertEqual(LabInstrumentCredential.objects.filter(revoked_at__isnull=False).count(), 2)

    def test_approval_is_independent_and_modifications_need_fresh_approval(self):
        device = self.register()
        self.rotate(device, expected=409)
        draft = self.profile(device)
        RoleAssignment.objects.create(user=self.manager, group=Group.objects.get(name="Pathologist"),
                                      facility=self.facility, valid_from=timezone.localdate())
        PractitionerProfile.objects.create(staff=self.manager.staff_profile, council="NMC", registration_no="SYNTH-NMC")
        self.activate(device, draft, actor=self.manager, expected=409)
        self.activate(device, draft)
        key = self.rotate(device)
        next_draft = self.profile(device, latest=1, maximum=512)
        prior = self.receipt(key["authorization"], message("PRIOR"))
        self.assertEqual(str(LabAnalyzerMessage.objects.get(pk=prior["receipt_id"]).profile_id), draft["id"])
        self.activate(device, draft, expected=409)
        self.activate(device, next_draft)
        fresh = self.receipt(key["authorization"], message("FRESH"))
        self.assertEqual(str(LabAnalyzerMessage.objects.get(pk=fresh["receipt_id"]).profile_id), next_draft["id"])
        self.assertEqual(str(LabInstrument.objects.get().active_profile_id), next_draft["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabInstrumentProfile.objects.filter(pk=draft["id"]).update(max_payload_bytes=512)

    def test_contributors_roll_forward_through_unapproved_edits(self):
        device = self.register()
        self.profile(device)
        RoleAssignment.objects.create(user=self.pathologist, group=Group.objects.get(name="Hospital administrator"),
                                      facility=self.facility, valid_from=timezone.localdate())
        edited = self.profile(device, latest=1, actor=self.pathologist)
        self.activate(device, edited, expected=409)
        independent = staff(self.facility, "Pathologist", "synth-anlz-second", clinical=True)
        self.activate(device, edited, actor=independent)

    def test_scope_and_professional_eligibility(self):
        device, profile, key = self.enabled()
        self.call(self.manager, DEVICES + f"{device['id']}/", expected=404, department="ALT")
        self.call(self.manager, DEVICES, {"code": "LABONLY", "name": "No scope"}, expected=403, department="OPD")
        other = Facility.objects.create(code="Z01", group_code="Z01", name="Other synthetic facility")
        Department.objects.create(facility=other, code="LAB", name="Other lab", is_clinical=True)
        set_module_enabled(other, "analyzers", True)
        outsider = staff(other, "Hospital administrator", "synth-anlz-outside")
        self.call(outsider, DEVICES + f"{device['id']}/", expected=404)
        broad = staff(self.facility, "Lab technologist", "synth-analyzer-tech", superuser=True)
        self.call(broad, DEVICES, expected=403)
        fresh = self.profile(device, latest=1)
        PractitionerProfile.objects.filter(staff=self.pathologist.staff_profile).update(
            valid_until=timezone.localdate() - timedelta(days=1),
        )
        self.activate(device, fresh, expected=403)
        set_module_enabled(self.facility, "analyzers", False)
        self.receipt(key["authorization"], expected=403)
        self.assertEqual(str(LabInstrument.objects.get().active_profile_id), profile["id"])

    def test_device_scope_and_credentials_cannot_be_rebound(self):
        device, _, key = self.enabled()
        second_device, _, second = self.enabled(code="SYNTH-2")
        self.call(self.manager, DEVICES + f"{second_device['id']}/credentials/{key['id']}/revoke/", {}, expected=404)
        self.receipt(key["authorization"])
        self.receipt(second["authorization"])
        self.assertEqual(LabAnalyzerMessage.objects.filter(external_id="SYN-001").count(), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabInstrument.objects.filter(pk=device["id"]).update(department=self.alt)

    def test_suspend_revokes_credential_and_cannot_restart_by_rotation(self):
        device, _, key = self.enabled()
        self.call(self.manager, DEVICES + f"{device['id']}/suspend/", {})
        self.receipt(key["authorization"], expected=401)
        self.rotate(device, key["id"], expected=409)
        self.assertIsNotNone(LabInstrumentCredential.objects.get().revoked_at)
        with self.settings(ANALYZER_SYNTHETIC_INTAKE_ENABLED=False):
            self.call(self.manager, DEVICES, expected=403)

    def test_audit_failure_rolls_back_receipt_and_events(self):
        _, _, key = self.enabled()
        with patch("apps.laboratory.analyzer_services.record_security_event", side_effect=RuntimeError):
            self.receipt(key["authorization"], expected=503)
        self.assertFalse(LabAnalyzerMessage.objects.exists())
        self.assertFalse(LabAnalyzerIntakeEvent.objects.exists())
        self.receipt(key["authorization"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabAnalyzerMessage.objects.all().update(encrypted_payload="changed")

    def test_explicit_default_grants_preserve_customized_roles(self):
        for role, expected in (("Hospital administrator", ["analyzers.configure"]),
                               ("Pathologist", ["analyzers.approve_profile", "analyzers.review"]), ("Lab technologist", ["analyzers.review"])):
            grants = RolePermission.objects.filter(group__name=role, permission__code__in=[
                "analyzers.configure", "analyzers.approve_profile", "analyzers.review",
            ])
            self.assertEqual(sorted(grants.values_list("permission__code", flat=True)), expected)
        group = Group.objects.get(name="Hospital administrator")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.manager)
        RolePermission.objects.filter(group=group, permission__code="analyzers.configure").delete()
        sync_rbac()
        self.call(self.manager, DEVICES, expected=403)


@override_settings(**SETTINGS)
class AnalyzerConcurrencyTests(AnalyzerFixtures, TransactionTestCase):
    def race(self, *actions):
        barrier = Barrier(len(actions), timeout=15)

        def worker(action):
            close_old_connections()
            try:
                barrier.wait()
                return action()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            tasks = [pool.submit(worker, action) for action in actions]
            return [task.result(timeout=25) for task in tasks]

    def test_two_deliveries_commit_one_receipt(self):
        _, _, key = self.enabled()
        post = lambda: self.post(key["authorization"], message())
        responses = self.race(post, post)
        self.assertEqual(sorted(response.status_code for response in responses), [200, 202])
        self.assertEqual(len({response.data["receipt_id"] for response in responses}), 1)
        self.assertEqual(LabAnalyzerMessage.objects.count(), 1)
        self.assertEqual(LabAnalyzerIntakeEvent.objects.count(), 2)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="analyzers.intake_received").count(), 1)

    def test_rotation_linearizes_with_intake(self):
        device, _, first = self.enabled()
        delivered, rotated = self.race(lambda: self.post(first["authorization"], message()),
                                       lambda: self.rotate(device, first["id"]))
        self.assertIn(delivered.status_code, (202, 401))
        self.receipt(first["authorization"], expected=401)
        self.receipt(rotated["authorization"], message("FRESH"))
        self.assertEqual(LabInstrumentCredential.objects.filter(revoked_at__isnull=True).count(), 1)
