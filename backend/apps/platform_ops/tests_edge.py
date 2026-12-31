"""Tests for Slice 4.2 On-Site Edge Node & Downtime Pack."""
from datetime import timedelta

from django.utils import timezone

from apps.core.errors import ModuleLockedError
from apps.core.modules import set_module_enabled
from apps.emr.models import Vitals
from apps.emr.services import record_vitals
from apps.patients.merge_services import inspect_pair
from apps.platform_ops.models import DowntimeBackEntry, EdgeNode
from apps.platform_ops.tests_base import PlatformBaseTestCase


class EdgeAndDowntimeTests(PlatformBaseTestCase):
    def test_node_heartbeat_zpl_escaping_and_analyzer_queue_idempotency(self):
        it_client, headers = self.client_for(self.it_admin)
        nurse_client, _ = self.client_for(self.nurse_user)

        # Nurse cannot configure edge nodes -> 403
        self.assertEqual(
            nurse_client.post(
                "/api/v1/edge/nodes/",
                {"code": "EDGE-1", "name": "Lab Edge", "key_material": "k1"},
                format="json",
                **headers,
            ).status_code,
            403,
        )

        # Register node
        node_resp = it_client.post(
            "/api/v1/edge/nodes/",
            {
                "code": "edge-01",
                "name": "Main Edge Box",
                "key_material": "edge-hmac-material",
                "software_version": "1.2.0",
                "capabilities": ["zpl_print", "analyzer_queue"],
            },
            format="json",
            **headers,
        )
        self.assertEqual(node_resp.status_code, 201, node_resp.content)
        self.assertEqual(node_resp.data["code"], "EDGE-01")

        # Heartbeat
        hb = nurse_client.post(
            "/api/v1/edge/heartbeat/",
            {"node_code": "EDGE-01", "software_version": "1.2.1"},
            format="json",
            **headers,
        )
        self.assertEqual(hb.status_code, 200)
        self.assertIsNotNone(hb.data["last_heartbeat_at"])

        # Suspended node refuses heartbeat & batch ingest
        EdgeNode.objects.filter(pk=node_resp.data["id"]).update(status=EdgeNode.Status.SUSPENDED)
        self.assertEqual(
            nurse_client.post("/api/v1/edge/heartbeat/", {"node_code": "EDGE-01"}, format="json", **headers).status_code,
            400,
        )
        EdgeNode.objects.filter(pk=node_resp.data["id"]).update(status=EdgeNode.Status.ACTIVE)

        # ZPL template & safe escaping (strips ^ and ~ injection)
        tpl_resp = it_client.post(
            "/api/v1/edge/zpl-templates/",
            {
                "code": "WRIST-1",
                "name": "Adult Wristband",
                "kind": "wristband",
                "template_body": "^XA^FO20,20^FD{{patient_name}} ({{uhid}})^FS^XZ",
            },
            format="json",
            **headers,
        )
        self.assertEqual(tpl_resp.status_code, 201, tpl_resp.content)
        render_resp = nurse_client.post(
            f"/api/v1/edge/zpl-templates/{tpl_resp.data['id']}/render/",
            {"context": {"patient_name": "Asha^FDHACK~JR", "uhid": "P01-0000001"}},
            format="json",
            **headers,
        )
        self.assertEqual(render_resp.status_code, 200)
        self.assertNotIn("^FDHACK", render_resp.data["zpl"])
        self.assertNotIn("~JR", render_resp.data["zpl"])
        self.assertIn("Asha FDHACK JR (P01-0000001)", render_resp.data["zpl"])

        # Analyzer queue idempotency
        batch_payload = {
            "node_code": "EDGE-01",
            "client_batch_id": "BATCH-2026-001",
            "source_type": "analyzer",
            "payload": {"specimen_reference": "SIM-1", "observations": [{"test_code": "HB", "value": "13.2"}]},
        }
        q1 = nurse_client.post("/api/v1/edge/queue/ingest/", batch_payload, format="json", **headers)
        self.assertEqual(q1.status_code, 201)
        self.assertFalse(q1.data["duplicate"])
        q2 = nurse_client.post("/api/v1/edge/queue/ingest/", batch_payload, format="json", **headers)
        self.assertEqual(q2.status_code, 200)
        self.assertTrue(q2.data["duplicate"])

        # Same batch id with different payload -> 400
        q3 = nurse_client.post(
            "/api/v1/edge/queue/ingest/",
            {**batch_payload, "payload": {"specimen_reference": "SIM-2", "observations": [{"test_code": "HB", "value": "9.1"}]}},
            format="json",
            **headers,
        )
        self.assertEqual(q3.status_code, 400)

    def test_downtime_snapshot_excludes_restricted_and_back_entry_conflict_reconciliation(self):
        nurse_client, headers = self.client_for(self.nurse_user)
        doc_client, _ = self.client_for(self.doctor_user)
        enc = self.open_direct_encounter(self.patient)

        # Downtime snapshot exports signed envelope and never leaks restricted patients
        snap = nurse_client.post("/api/v1/edge/downtime/snapshots/", {}, format="json", **headers)
        self.assertEqual(snap.status_code, 201, snap.content)
        self.assertTrue(snap.data["signature_metadata"]["signature"])
        uhids_in_snap = {row["uhid"] for row in snap.data["payload"]["ipd_census"]}
        self.assertNotIn(self.restricted_patient.uhid, uhids_in_snap)

        # Record online vitals now so offline back-entry triggers conflict detection
        t_online = timezone.now()
        record_vitals(enc.pk, values={"pulse": 78}, recorded_by=self.nurse_user, taken_at=t_online, now=t_online)

        # Upload downtime back-entry dated 5 minutes earlier (before online vitals -> conflict_detected=True)
        entry_resp = nurse_client.post(
            "/api/v1/edge/downtime/back-entries/",
            {
                "client_entry_id": "OFFLINE-V-1",
                "patient_id": str(self.patient.pk),
                "encounter_id": enc.pk,
                "entry_kind": "vitals",
                "recorded_at": (t_online - timedelta(minutes=2)).isoformat(),
                "payload": {"pulse": 84, "spo2": 98},
            },
            format="json",
            **headers,
        )
        self.assertEqual(entry_resp.status_code, 201, entry_resp.content)
        self.assertTrue(entry_resp.data["entry"]["conflict_detected"])
        entry_id = entry_resp.data["entry"]["id"]

        # Module switch-off blocked while back-entry is pending review
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "edge", False)

        # Patient merge blocked while back-entry is pending review
        canonical = self.patient.__class__.objects.create(
            uhid="P01-0000099",
            tenant=self.tenant,
            registered_facility=self.facility,
            name="Canonical Asha",
            sex=self.patient.sex,
            dob=self.patient.dob,
        )
        _, summary = inspect_pair(self.patient, canonical, self.facility)
        self.assertTrue(any("downtime" in b.lower() for b in summary["blockers"]))

        # Nurse lacks edge.reconcile -> 403
        self.assertEqual(
            nurse_client.post(
                f"/api/v1/edge/downtime/back-entries/{entry_id}/review/",
                {"decision": "commit", "review_note": "Verified offline sheet"},
                format="json",
                **headers,
            ).status_code,
            403,
        )

        # Conflict commit without review note -> 400
        self.assertEqual(
            doc_client.post(
                f"/api/v1/edge/downtime/back-entries/{entry_id}/review/",
                {"decision": "commit", "review_note": ""},
                format="json",
                **headers,
            ).status_code,
            400,
        )

        # Doctor commits with review note -> creates EMR vitals
        rev = doc_client.post(
            f"/api/v1/edge/downtime/back-entries/{entry_id}/review/",
            {"decision": "commit", "review_note": "Confirmed against bedside chart"},
            format="json",
            **headers,
        )
        self.assertEqual(rev.status_code, 200, rev.content)
        self.assertEqual(rev.data["status"], DowntimeBackEntry.Status.COMMITTED)
        self.assertTrue(rev.data["committed_record_ref"].startswith("emr.vitals:"))
        self.assertEqual(Vitals.objects.filter(encounter=enc).count(), 2)

        # Now edge module can be disabled cleanly
        set_module_enabled(self.facility, "edge", False)
        self.assertEqual(nurse_client.get("/api/v1/edge/nodes/", **headers).status_code, 403)
