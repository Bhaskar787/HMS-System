"""Tests for Slice 4.4 Governed AI Pilots."""
from decimal import Decimal

from django.utils import timezone

from apps.billing.models import Invoice, InvoiceLine, Payer, ServiceItem
from apps.charges.services import capture_charge
from apps.core.errors import AppendOnlyError, ModuleLockedError
from apps.core.modules import set_module_enabled
from apps.emr import services as emr
from apps.emr.models import ClinicalNote, DiagnosisCode
from apps.patients.merge_services import inspect_pair
from apps.stores.models import InventoryItem, StockBatch, StockLedger, Store
from apps.platform_ops.models import AiAuditLog, AiSuggestion
from apps.platform_ops.tests_base import PlatformBaseTestCase


class AiPilotsTests(PlatformBaseTestCase):
    def test_opt_in_consent_all_four_pilots_review_and_audit(self):
        doc_client, headers = self.client_for(self.doctor_user)
        ha_client, _ = self.client_for(self.hosp_admin)
        enc = self.open_direct_encounter(self.patient)
        emr.record_vitals(enc.pk, values={"pulse": 92, "spo2": 97}, recorded_by=self.nurse_user, taken_at=timezone.now())

        # 1. Blocked until facility opts in
        denied_resp = doc_client.post(
            "/api/v1/ai/suggestions/",
            {"pilot_type": "consultation_note", "encounter_id": enc.pk, "complaint": "Fever and cough"},
            format="json",
            **headers,
        )
        self.assertEqual(denied_resp.status_code, 400)
        self.assertEqual(AiAuditLog.objects.filter(facility=self.facility, human_decision="denied").count(), 1)

        # Doctor lacks ai_pilots.configure -> 403
        self.assertEqual(
            doc_client.put(
                "/api/v1/ai/config/",
                {
                    "pilots_enabled": True,
                    "enabled_pilots": ["consultation_note", "icd_coding", "claim_scrub", "demand_forecast"],
                },
                format="json",
                **headers,
            ).status_code,
            403,
        )

        # Hospital admin opts in for all 4 pilots
        cfg_resp = ha_client.put(
            "/api/v1/ai/config/",
            {
                "pilots_enabled": True,
                "enabled_pilots": ["consultation_note", "icd_coding", "claim_scrub", "demand_forecast"],
                "forecast_window_days": 30,
                "forecast_horizon_days": 14,
            },
            format="json",
            **headers,
        )
        self.assertEqual(cfg_resp.status_code, 200, cfg_resp.content)

        # 2. Patient-scoped draft blocked until per-patient AiConsent is granted
        no_consent = doc_client.post(
            "/api/v1/ai/suggestions/",
            {"pilot_type": "consultation_note", "encounter_id": enc.pk, "complaint": "Fever and cough"},
            format="json",
            **headers,
        )
        self.assertEqual(no_consent.status_code, 400)

        # Grant patient consent
        consent_resp = doc_client.post(
            "/api/v1/ai/consents/",
            {"patient_id": str(self.patient.pk), "is_granted": True, "note": "Signed OPD AI consent"},
            format="json",
            **headers,
        )
        self.assertEqual(consent_resp.status_code, 200)
        self.assertTrue(consent_resp.data["is_granted"])

        # Pilot 1: Consultation SOAP draft (never auto-creates ClinicalNote)
        soap_resp = doc_client.post(
            "/api/v1/ai/suggestions/",
            {"pilot_type": "consultation_note", "encounter_id": enc.pk, "complaint": "Fever and cough"},
            format="json",
            **headers,
        )
        self.assertEqual(soap_resp.status_code, 201, soap_resp.content)
        self.assertTrue(soap_resp.data["requires_human_signoff"])
        self.assertEqual(soap_resp.data["status"], AiSuggestion.Status.PENDING_REVIEW)
        self.assertIn("Pulse 92 bpm", soap_resp.data["suggested_payload"]["soap"]["objective"])
        self.assertFalse(ClinicalNote.objects.filter(encounter=enc).exists())

        # Pilot 2: ICD coding suggestion strictly from emr.DiagnosisCode
        dx_code = DiagnosisCode.objects.create(
            system=DiagnosisCode.System.ICD10,
            code="J06.9",
            title="Acute upper respiratory infection, unspecified",
            source=DiagnosisCode.Source.DEMO,
        )
        icd_resp = doc_client.post(
            "/api/v1/ai/suggestions/",
            {"pilot_type": "icd_coding", "encounter_id": enc.pk, "query_text": "Acute respiratory infection"},
            format="json",
            **headers,
        )
        self.assertEqual(icd_resp.status_code, 201, icd_resp.content)
        matches = icd_resp.data["suggested_payload"]["matches"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["code"], dx_code.code)

        # Pilot 3: Claim-scrubbing pre-check
        payer = Payer.objects.create(
            tenant=self.tenant, facility=self.facility, code="HIB", name="Health Insurance Board", kind=Payer.Kind.GOVERNMENT
        )
        charge = capture_charge(
            facility=self.facility,
            patient=self.patient,
            source_module="emr",
            source_type="encounter",
            source_id=enc.pk,
            service_code="OPD-CON",
            description="OPD Consultation",
        )
        invoice = Invoice.objects.create(
            tenant=self.tenant,
            facility=self.facility,
            patient=self.patient,
            payer=payer,
            kind=Invoice.Kind.OP,
            status=Invoice.Status.DRAFT,
        )
        InvoiceLine.objects.create(
            tenant=self.tenant,
            facility=self.facility,
            invoice=invoice,
            charge=charge,
            position=1,
            code="OPD-CON",
            description="OPD Consultation",
            head=ServiceItem.Head.CONSULTATION,
            quantity=Decimal("1.00"),
            unit_price=None,
            problem="Price missing",
        )
        scrub_resp = doc_client.post(
            "/api/v1/ai/suggestions/",
            {"pilot_type": "claim_scrub", "invoice_id": str(invoice.pk)},
            format="json",
            **headers,
        )
        self.assertEqual(scrub_resp.status_code, 201, scrub_resp.content)
        self.assertFalse(scrub_resp.data["suggested_payload"]["ready_for_claim"])
        issue_codes = {i["code"] for i in scrub_resp.data["suggested_payload"]["issues"]}
        self.assertIn("unpriced_or_blocked_lines", issue_codes)
        self.assertIn("missing_coded_diagnosis", issue_codes)

        # Pilot 4: Demand forecast from stores.StockLedger
        store = Store.objects.create(facility=self.facility, code="PH1", name="Main Pharmacy", kind="pharmacy")
        item = InventoryItem.objects.create(
            facility=self.facility,
            sku="AMX-500",
            name="Amoxicillin 500mg",
            category=InventoryItem.Category.DRUG,
            reorder_level=Decimal("25.00"),
        )
        batch = StockBatch.objects.create(facility=self.facility, item=item, batch_no="B1")
        StockLedger.objects.create(
            facility=self.facility, store=store, item=item, batch=batch,
            movement_type=StockLedger.MovementType.GRN, qty_delta=Decimal("50.00"),
            reference_type="grn", reference_id="GRN-1",
        )
        StockLedger.objects.create(
            facility=self.facility, store=store, item=item, batch=batch,
            movement_type=StockLedger.MovementType.DISPENSE, qty_delta=Decimal("-30.00"),
            reference_type="dispense", reference_id="DSP-1",
        )
        forecast_resp = doc_client.post(
            "/api/v1/ai/suggestions/",
            {"pilot_type": "demand_forecast"},
            format="json",
            **headers,
        )
        self.assertEqual(forecast_resp.status_code, 201, forecast_resp.content)
        self.assertEqual(forecast_resp.data["suggested_payload"]["flagged_count"], 1)
        self.assertTrue(forecast_resp.data["suggested_payload"]["items"][0]["needs_reorder"])

        # Module switch-off & patient merge blocked while suggestions are pending_review
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "ai_pilots", False)
        canonical = self.patient.__class__.objects.create(
            uhid="P01-0000098",
            tenant=self.tenant,
            registered_facility=self.facility,
            name="Canonical Asha",
            sex=self.patient.sex,
            dob=self.patient.dob,
        )
        _, summary = inspect_pair(self.patient, canonical, self.facility)
        self.assertTrue(any("ai" in b.lower() for b in summary["blockers"]))

        # Review suggestions (edit_and_accept, accept, reject)
        r_edit = doc_client.post(
            f"/api/v1/ai/suggestions/{soap_resp.data['id']}/review/",
            {"decision": "edited_and_accepted", "edited_payload": {"subjective": "Edited fever 2d"}, "decision_note": "Clinician edited"},
            format="json",
            **headers,
        )
        self.assertEqual(r_edit.status_code, 200)
        self.assertEqual(r_edit.data["status"], AiSuggestion.Status.EDITED_AND_ACCEPTED)

        # Double review refused
        self.assertEqual(
            doc_client.post(
                f"/api/v1/ai/suggestions/{soap_resp.data['id']}/review/",
                {"decision": "accepted"},
                format="json",
                **headers,
            ).status_code,
            400,
        )

        # Review remaining pending suggestions so module can disable
        for sid in (icd_resp.data["id"], scrub_resp.data["id"]):
            self.assertEqual(
                ha_client.post(
                    f"/api/v1/ai/suggestions/{sid}/review/",
                    {"decision": "rejected", "decision_note": "Reviewed"},
                    format="json",
                    **headers,
                ).status_code,
                200,
            )
        self.assertEqual(
            ha_client.post(
                f"/api/v1/ai/suggestions/{forecast_resp.data['id']}/review/",
                {"decision": "accepted"},
                format="json",
                **headers,
            ).status_code,
            200,
        )

        # Audit log is immutable
        log = AiAuditLog.objects.filter(facility=self.facility).first()
        self.assertIsNotNone(log)
        with self.assertRaises(AppendOnlyError):
            log.delete()

        set_module_enabled(self.facility, "ai_pilots", False)
        self.assertEqual(doc_client.get("/api/v1/ai/suggestions/", **headers).status_code, 403)
