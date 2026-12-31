"""Tests for Slice 4.3 FHIR R4 Facade."""
from django.utils import timezone

from apps.core.modules import set_module_enabled
from apps.emr import services as emr
from apps.emr.models import PrescriptionItem
from apps.platform_ops.tests_base import PlatformBaseTestCase


class FhirR4Tests(PlatformBaseTestCase):
    def test_capability_statement_and_both_mount_paths(self):
        doc_client, headers = self.client_for(self.doctor_user)
        for url in ("/api/v1/fhir/r4/metadata", "/fhir/r4/metadata"):
            resp = doc_client.get(url, **headers)
            self.assertEqual(resp.status_code, 200, resp.content)
            self.assertEqual(resp.data["resourceType"], "CapabilityStatement")
            self.assertEqual(resp.data["fhirVersion"], "4.0.1")
            types = {r["type"] for r in resp.data["rest"][0]["resource"]}
            self.assertEqual(
                types,
                {
                    "Patient",
                    "Practitioner",
                    "Encounter",
                    "ServiceRequest",
                    "Observation",
                    "DiagnosticReport",
                    "MedicationRequest",
                    "Claim",
                },
            )

    def test_resources_visibility_restricted_and_cross_tenant_isolation(self):
        doc_client, headers = self.client_for(self.doctor_user)
        it_client, _ = self.client_for(self.it_admin)
        foreign_client, f_headers = self.client_for(
            self.foreign_doctor, tenant_slug="foreign-hosp", facility_code="F01"
        )

        # Create encounter, vitals, and prescription for visible patient + restricted patient
        enc = self.open_direct_encounter(self.patient)
        emr.record_vitals(
            enc.pk,
            values={"bp_systolic": 118, "bp_diastolic": 76, "pulse": 72},
            recorded_by=self.nurse_user,
            taken_at=timezone.now(),
        )
        emr.issue_prescription(
            enc.pk,
            practitioner_id=self.doctor.pk,
            items=[
                {
                    "drug_name": "Paracetamol",
                    "strength": "500 mg",
                    "form": PrescriptionItem.Form.TABLET,
                    "dose": "1 tab",
                    "route": PrescriptionItem.Route.ORAL,
                    "frequency": PrescriptionItem.Frequency.TDS,
                    "duration_days": 3,
                    "quantity": 9,
                }
            ],
            user=self.doctor_user,
        )
        restricted_enc = self.open_direct_encounter(self.restricted_patient)

        # Patient search hides restricted and foreign patients
        p_resp = doc_client.get("/api/v1/fhir/r4/Patient/", **headers)
        self.assertEqual(p_resp.status_code, 200)
        self.assertEqual(p_resp.data["resourceType"], "Bundle")
        returned_ids = {e["resource"]["id"] for e in p_resp.data["entry"]}
        self.assertIn(str(self.patient.pk), returned_ids)
        self.assertNotIn(str(self.restricted_patient.pk), returned_ids)
        self.assertNotIn(str(self.foreign_patient.pk), returned_ids)

        # Direct read of restricted or foreign patient returns 404 OperationOutcome
        r_read = doc_client.get(f"/api/v1/fhir/r4/Patient/{self.restricted_patient.pk}/", **headers)
        self.assertEqual(r_read.status_code, 404)
        self.assertEqual(r_read.data["resourceType"], "OperationOutcome")
        self.assertEqual(
            foreign_client.get(f"/api/v1/fhir/r4/Patient/{self.patient.pk}/", **f_headers).status_code,
            404,
        )

        # IT admin has fhir.read but NO registration.read -> sees 0 patients via authorized_patients
        it_patients = it_client.get("/api/v1/fhir/r4/Patient/", **headers)
        self.assertEqual(it_patients.status_code, 200)
        self.assertEqual(it_patients.data["total"], 0)

        # Practitioner, Encounter, Observation (vitals), MedicationRequest, ServiceRequest, DiagnosticReport, Claim
        prac_resp = doc_client.get("/api/v1/fhir/r4/Practitioner/", **headers)
        self.assertEqual(prac_resp.status_code, 200)
        self.assertEqual(prac_resp.data["total"], 1)

        enc_resp = doc_client.get(f"/api/v1/fhir/r4/Encounter/?patient={self.patient.pk}", **headers)
        self.assertEqual(enc_resp.status_code, 200)
        self.assertEqual(enc_resp.data["total"], 1)
        self.assertEqual(
            doc_client.get(f"/api/v1/fhir/r4/Encounter/{restricted_enc.pk}/", **headers).status_code,
            404,
        )

        obs_resp = doc_client.get("/fhir/r4/Observation/?category=vital-signs", **headers)
        self.assertEqual(obs_resp.status_code, 200)
        self.assertEqual(obs_resp.data["total"], 3)

        med_resp = doc_client.get("/api/v1/fhir/r4/MedicationRequest/", **headers)
        self.assertEqual(med_resp.status_code, 200)
        self.assertEqual(med_resp.data["total"], 1)

        sr_resp = doc_client.get("/api/v1/fhir/r4/ServiceRequest/", **headers)
        self.assertEqual(sr_resp.status_code, 200)
        self.assertEqual(sr_resp.data["total"], 0)

        dr_resp = doc_client.get("/api/v1/fhir/r4/DiagnosticReport/", **headers)
        self.assertEqual(dr_resp.status_code, 200)
        self.assertEqual(dr_resp.data["total"], 0)

        claim_resp = doc_client.get("/api/v1/fhir/r4/Claim/", **headers)
        self.assertEqual(claim_resp.status_code, 200)
        self.assertEqual(claim_resp.data["total"], 0)

        # Unsupported resource returns 400 OperationOutcome
        bad_resp = doc_client.get("/api/v1/fhir/r4/UnknownResource/", **headers)
        self.assertEqual(bad_resp.status_code, 400)
        self.assertEqual(bad_resp.data["resourceType"], "OperationOutcome")

    def test_permission_denial_and_module_off(self):
        # Storekeeper lacks fhir.read -> 403
        sk = self._make_staff("sk_fhir", "Storekeeper / purchase", self.facility)
        sk_client, headers = self.client_for(sk)
        self.assertEqual(sk_client.get("/api/v1/fhir/r4/metadata", **headers).status_code, 403)

        doc_client, _ = self.client_for(self.doctor_user)
        set_module_enabled(self.facility, "fhir", False)
        self.assertEqual(doc_client.get("/api/v1/fhir/r4/Patient/", **headers).status_code, 403)
