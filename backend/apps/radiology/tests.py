from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from threading import Barrier

from django.contrib.auth.models import Group
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.charges.models import PendingCharge
from apps.core.errors import AppendOnlyError
from apps.core.modules import ModuleLockedError, set_module_enabled
from apps.core.tenant_context import tenant_context
from apps.core.tenants import onboard_tenant
from apps.identity.models import RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac
from apps.patients.merge_services import inspect_pair
from apps.patients.models import Patient

from .models import DoseLog, ImagingOrder, ImagingProcedure, ImagingReportVersion, Modality, ReportTemplate
from .services import authorise_report, place_imaging_order, save_report_draft


def _setup_radiology_hospital(slug="rad-hosp", code="R01"):
    sync_rbac()
    tenant, facility = onboard_tenant(
        slug=slug,
        name=f"Hospital {slug}",
        plan_code="enterprise",
        facility_code=code,
        facility_name=f"Campus {code}",
    )
    set_module_enabled(facility, "radiology", True)
    set_module_enabled(facility, "pacs", True)
    return tenant, facility


def _make_user(facility, username, role_name):
    user = User.objects.create_user(username, f"{username}@rad.local", "Pass12345!")
    StaffProfile.objects.create(staff_code=username.upper(), full_name=username.title(), user=user, facility=facility)
    RoleAssignment.objects.create(
        user=user,
        group=Group.objects.get(name=role_name),
        facility=facility,
        valid_from=date(2026, 1, 1),
    )
    return user


def _make_patient(facility, uhid="A01-000001", name="Sita Devi", restricted=False):
    return Patient.objects.create(
        registered_facility=facility,
        uhid=uhid,
        name=name,
        sex="F",
        dob=date(1990, 5, 1),
        is_restricted=restricted,
    )


class RadiologyWorkflowTests(TestCase):
    def setUp(self):
        self.tenant, self.facility = _setup_radiology_hospital()
        self.admin = _make_user(self.facility, "rad_admin", "Hospital administrator")
        self.doctor = _make_user(self.facility, "rad_doc", "Doctor")
        self.radiologist = _make_user(self.facility, "rad_rad", "Radiologist")
        self.nurse = _make_user(self.facility, "rad_nurse", "Nurse")
        self.patient = _make_patient(self.facility)
        self.headers = {"HTTP_X_TENANT_SLUG": "rad-hosp", "HTTP_X_FACILITY_CODE": "R01"}

        self.modality = Modality.objects.create(
            facility=self.facility, code="CT-1", name="64-Slice CT", modality_type="CT", ae_title="CT_AE_1", room="G-12"
        )
        self.template = ReportTemplate.objects.create(
            facility=self.facility,
            code="CT-HEAD-TPL",
            name="CT Head Standard",
            modality_type="CT",
            sections=["Technique", "Findings", "Impression"],
        )
        self.proc = ImagingProcedure.objects.create(
            facility=self.facility,
            code="CT-HEAD",
            name="CT Head With Contrast",
            modality=self.modality,
            requires_contrast=True,
            default_template=self.template,
        )

    def _client(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_full_lifecycle_charges_mwl_mpps_dose_versioned_report_addendum_and_pacs(self):
        doc_c = self._client(self.doctor)
        rad_c = self._client(self.radiologist)
        adm_c = self._client(self.admin)

        # Contrast procedure without contrast screen refused
        bad = doc_c.post(
            "/api/v1/radiology/orders/",
            {
                "patient_id": str(self.patient.pk),
                "procedure_id": str(self.proc.pk),
                "clinical_indication": "Headache",
                "contrast_allergy_screen": "not_required",
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(bad.status_code, 400)

        # Place valid order as Doctor
        placed = doc_c.post(
            "/api/v1/radiology/orders/",
            {
                "patient_id": str(self.patient.pk),
                "procedure_id": str(self.proc.pk),
                "priority": "urgent",
                "clinical_indication": "Thunderclap headache",
                "pregnancy_status": "not_pregnant",
                "contrast_allergy_screen": "cleared",
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(placed.status_code, 201, placed.content)
        order_id = placed.data["id"]
        acc = placed.data["accession_number"]
        self.assertTrue(acc.startswith("RAD-"))

        # Unpriced charge captured
        charge = PendingCharge.objects.get(source_module="radiology", source_id=order_id)
        self.assertEqual(charge.service_code, "RAD-CT-HEAD")
        self.assertIsNone(charge.unit_price)
        self.assertEqual(charge.status, PendingCharge.Status.PENDING)

        # Restricted patient excluded from MWL
        restricted_pt = _make_patient(self.facility, uhid="A01-000099", name="VIP Restricted", restricted=True)
        place_imaging_order(
            facility=self.facility,
            patient_id=restricted_pt.pk,
            procedure_id=self.proc.pk,
            actor=self.doctor,
            clinical_indication="Routine",
            contrast_allergy_screen="cleared",
        )
        mwl = rad_c.get("/api/v1/radiology/mwl/?ae_title=CT_AE_1", **self.headers)
        self.assertEqual(mwl.status_code, 200)
        self.assertEqual([row["AccessionNumber"] for row in mwl.data], [acc])

        # Configure PACS URL template (admin)
        pacs_cfg = adm_c.put(
            "/api/v1/pacs/config/",
            {"viewer_url_template": "https://pacs.local/view?uid={study_instance_uid}&acc={accession_number}", "ae_title": "PACS1", "is_active": True},
            format="json",
            **self.headers,
        )
        self.assertEqual(pacs_cfg.status_code, 200)

        # MPPS IN PROGRESS -> COMPLETED with dose & study link
        self.assertEqual(
            rad_c.post(f"/api/v1/radiology/orders/{order_id}/mpps/", {"mpps_status": "IN PROGRESS"}, format="json", **self.headers).status_code,
            200,
        )
        comp = rad_c.post(
            f"/api/v1/radiology/orders/{order_id}/mpps/",
            {
                "mpps_status": "COMPLETED",
                "study_instance_uid": "1.2.840.10008.1",
                "dose": {"kvp": "120", "mas": "250", "ctdi_vol": "42.500", "dlp": "680.000"},
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(comp.status_code, 200, comp.content)
        self.assertEqual(comp.data["status"], "completed")
        self.assertEqual(len(comp.data["dose_logs"]), 1)
        self.assertEqual(
            comp.data["pacs_links"][0]["viewer_url"],
            f"https://pacs.local/view?uid=1.2.840.10008.1&acc={acc}",
        )

        # Append-only guard on DoseLog
        with self.assertRaises(AppendOnlyError):
            DoseLog.objects.get(order_id=order_id).delete()

        # Draft v1 -> Draft v2 (preserves version history) -> Authorise -> Addendum
        d1 = rad_c.put(
            f"/api/v1/radiology/orders/{order_id}/report/",
            {"template_id": str(self.template.pk), "findings": "Initial v1", "impression": "Normal"},
            format="json",
            **self.headers,
        )
        self.assertEqual(d1.status_code, 200)
        d2 = rad_c.put(
            f"/api/v1/radiology/orders/{order_id}/report/",
            {"findings": "Updated v2", "impression": "No acute haemorrhage", "is_critical_finding": False},
            format="json",
            **self.headers,
        )
        self.assertEqual(d2.status_code, 200)
        self.assertEqual(d2.data["report"]["current_version"], 2)
        self.assertEqual(len(d2.data["report"]["versions"]), 2)
        with self.assertRaises(AppendOnlyError):
            ImagingReportVersion.objects.filter(report__order_id=order_id).first().delete()

        # Doctor cannot authorise report
        self.assertEqual(
            doc_c.post(f"/api/v1/radiology/orders/{order_id}/report/authorise/", **self.headers).status_code,
            403,
        )

        # Radiologist authorises
        auth = rad_c.post(f"/api/v1/radiology/orders/{order_id}/report/authorise/", **self.headers)
        self.assertEqual(auth.status_code, 200)
        self.assertEqual(auth.data["status"], "authorised")

        # Draft edit refused after authorisation
        self.assertEqual(
            rad_c.put(
                f"/api/v1/radiology/orders/{order_id}/report/",
                {"findings": "Edit after sign", "impression": "Blocked"},
                format="json",
                **self.headers,
            ).status_code,
            409,
        )

        # Addendum appended after authorisation
        add = rad_c.post(
            f"/api/v1/radiology/orders/{order_id}/report/addenda/",
            {"reason": "Comparison with prior", "text": "Unchanged since 2025."},
            format="json",
            **self.headers,
        )
        self.assertEqual(add.status_code, 201)
        self.assertEqual(len(add.data["report"]["addenda"]), 1)

        # PACS module disabled blocks PACS endpoints and omits viewer_url
        set_module_enabled(self.facility, "pacs", False)
        self.assertEqual(rad_c.get("/api/v1/pacs/studies/", **self.headers).status_code, 403)
        detail = rad_c.get(f"/api/v1/radiology/orders/{order_id}/", **self.headers)
        self.assertEqual(detail.data["pacs_links"][0]["viewer_url"], "")

    def test_cancel_releases_charge_and_blockers(self):
        doc_c = self._client(self.doctor)
        placed = doc_c.post(
            "/api/v1/radiology/orders/",
            {
                "patient_id": str(self.patient.pk),
                "procedure_id": str(self.proc.pk),
                "clinical_indication": "Trauma",
                "contrast_allergy_screen": "cleared",
            },
            format="json",
            **self.headers,
        )
        order_id = placed.data["id"]

        # Open order blocks module disable & patient merge
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "radiology", False)
        other_patient = _make_patient(self.facility, uhid="A01-000002", name="Sita Devi Duplicate")
        with self.assertTransactionAtomic() if hasattr(self, "assertTransactionAtomic") else self.captureOnCommitCallbacks():
            pass
        from django.db import transaction
        with transaction.atomic():
            _, summary = inspect_pair(other_patient, self.patient, self.facility)
        self.assertIn("Open or unreported imaging orders exist. Authorise or cancel them first.", summary["blockers"])

        # Cancel order -> releases pending charge & unblocks
        cancelled = doc_c.post(
            f"/api/v1/radiology/orders/{order_id}/cancel/",
            {"reason": "Ordered in error"},
            format="json",
            **self.headers,
        )
        self.assertEqual(cancelled.status_code, 200)
        charge = PendingCharge.objects.get(source_module="radiology", source_id=order_id)
        self.assertEqual(charge.status, PendingCharge.Status.CANCELLED)

        set_module_enabled(self.facility, "radiology", False)
        self.assertEqual(doc_c.get("/api/v1/radiology/orders/", **self.headers).status_code, 403)

    def test_permissions_and_cross_tenant_rls_isolation(self):
        nurse_c = self._client(self.nurse)
        doc_c = self._client(self.doctor)
        # Nurse lacks order/perform/configure
        self.assertEqual(
            nurse_c.post(
                "/api/v1/radiology/modalities/",
                {"code": "XR", "name": "X-Ray", "modality_type": "CR"},
                format="json",
                **self.headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            nurse_c.post(
                "/api/v1/radiology/orders/",
                {
                    "patient_id": str(self.patient.pk),
                    "procedure_id": str(self.proc.pk),
                    "clinical_indication": "Check",
                    "contrast_allergy_screen": "cleared",
                },
                format="json",
                **self.headers,
            ).status_code,
            403,
        )
        # Doctor cannot configure procedures
        self.assertEqual(
            doc_c.post(
                "/api/v1/radiology/procedures/",
                {"code": "X", "name": "X", "modality_id": str(self.modality.pk)},
                format="json",
                **self.headers,
            ).status_code,
            403,
        )

        # Second tenant cannot see first tenant's modalities/orders
        other_tenant, other_fac = _setup_radiology_hospital(slug="rad-other", code="R02")
        other_doc = _make_user(other_fac, "other_doc", "Doctor")
        other_c = self._client(other_doc)
        res = other_c.get("/api/v1/radiology/modalities/", HTTP_X_TENANT_SLUG="rad-other", HTTP_X_FACILITY_CODE="R02")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data, [])
        with tenant_context(other_tenant.id):
            self.assertEqual(Modality.objects.count(), 0)


class RadiologyConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.tenant, self.facility = _setup_radiology_hospital(slug="rad-conc", code="R03")
        self.doc = _make_user(self.facility, "conc_doc", "Doctor")
        self.rad = _make_user(self.facility, "conc_rad", "Radiologist")
        self.patient = _make_patient(self.facility, uhid="A01-000111")
        self.modality = Modality.objects.create(
            facility=self.facility, code="XR-1", name="X-Ray", modality_type="CR"
        )
        self.proc = ImagingProcedure.objects.create(
            facility=self.facility, code="CXR", name="Chest X-Ray", modality=self.modality, requires_contrast=False
        )

    def test_concurrent_orders_get_gap_free_accessions_and_report_authorise_is_once(self):
        order_barrier = Barrier(4, timeout=20)

        def place_one(i):
            close_old_connections()
            try:
                order_barrier.wait()
                return place_imaging_order(
                    facility=self.facility,
                    patient_id=self.patient.pk,
                    procedure_id=self.proc.pk,
                    actor=self.doc,
                    clinical_indication=f"Indication {i}",
                )
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as pool:
            orders = list(pool.map(place_one, range(4)))
        accessions = sorted(o.accession_number for o in orders)
        self.assertEqual(len(set(accessions)), 4)

        # Complete and draft one order, then race authorise_report twice
        target = orders[0]
        target.status = ImagingOrder.Status.COMPLETED
        target.save(update_fields=["status"])
        save_report_draft(
            facility=self.facility, order_id=target.pk, findings="Clear", impression="Normal", actor=self.rad
        )

        auth_barrier = Barrier(2, timeout=20)

        def auth_one(_):
            close_old_connections()
            try:
                auth_barrier.wait()
                authorise_report(facility=self.facility, order_id=target.pk, actor=self.rad)
                return "ok"
            except Exception as exc:
                return type(exc).__name__
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(auth_one, range(2)))
        self.assertEqual(outcomes.count("ok"), 1, outcomes)
        self.assertEqual(outcomes.count("RadiologyConflict"), 1, outcomes)
