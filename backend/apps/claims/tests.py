from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.billing import pricing
from apps.billing.models import Payer
from apps.billing.tests_base import BillingBase, D
from apps.claims import services, urls
from apps.claims.models import (
    ClaimEvent,
    EligibilityCheck,
    InsuranceClaim,
    InsuranceScheme,
    PatientPolicy,
    PreAuthorisation,
    RemittanceAdvice,
)
from apps.core.errors import AppendOnlyError, ModuleLockedError
from apps.core.models import Facility
from apps.core.modules import ensure_facility_modules, set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.patients import merge_services


class ClaimsBase(BillingBase):
    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "claims", True)
        self.insurance_officer = self.staff("ins1", "Insurance officer")
        self.payer = pricing.save_payer(
            facility=self.facility, code="HIB", name="Health Insurance Board", kind="government", user=self.admin
        )
        self.scheme = services.save_scheme(
            facility=self.facility,
            payer_id=self.payer.pk,
            code="HIB-STD",
            name="HIB Standard",
            scheme_type="hib",
            annual_cap=D("100000.00"),
            copay_percent=D("10.00"),
            waiting_period_days=0,
            requires_preauth=False,
            required_documents=["claim_form"],
            user=self.admin,
        )
        today = timezone.localdate()
        self.policy = services.enroll_policy(
            facility=self.facility,
            patient_id=self.who.pk,
            scheme_id=self.scheme.pk,
            policy_number="POL-1001",
            member_id="MEM-1001",
            valid_from=today - timedelta(days=30),
            valid_to=today + timedelta(days=335),
            user=self.insurance_officer,
        )


class ClaimsTests(ClaimsBase, TestCase):
    def endpoints(self):
        x = uuid4()
        return [
            ("get", "payers/", self.insurance_officer, self.nurse),
            ("get", "schemes/", self.insurance_officer, self.nurse),
            ("post", "schemes/", self.admin, self.insurance_officer),
            ("patch", f"schemes/{x}/", self.admin, self.insurance_officer),
            ("get", "policies/", self.insurance_officer, self.nurse),
            ("post", "policies/", self.insurance_officer, self.nurse),
            ("get", f"policies/{x}/", self.insurance_officer, self.nurse),
            ("patch", f"policies/{x}/", self.insurance_officer, self.nurse),
            ("get", f"policies/{x}/eligibility/", self.insurance_officer, self.nurse),
            ("post", f"policies/{x}/eligibility/", self.insurance_officer, self.nurse),
            ("get", "preauths/", self.insurance_officer, self.nurse),
            ("post", "preauths/", self.insurance_officer, self.nurse),
            ("post", f"preauths/{x}/decision/", self.insurance_officer, self.nurse),
            ("get", "eligible-invoices/", self.insurance_officer, self.nurse),
            ("get", "claims/", self.insurance_officer, self.nurse),
            ("post", "claims/", self.insurance_officer, self.nurse),
            ("get", f"claims/{x}/", self.insurance_officer, self.nurse),
            ("post", f"claims/{x}/documents/", self.insurance_officer, self.nurse),
            ("post", f"claims/{x}/submit/", self.insurance_officer, self.nurse),
            ("post", f"claims/{x}/adjudicate/", self.insurance_officer, self.nurse),
            ("post", f"claims/{x}/appeal/", self.insurance_officer, self.nurse),
            ("get", "remittances/", self.insurance_officer, self.nurse),
            ("post", "remittances/", self.insurance_officer, self.nurse),
            ("get", "ageing/", self.insurance_officer, self.nurse),
        ]

    def test_every_endpoint_permission_and_module_off(self):
        rows = self.endpoints()
        views = [
            (route, method)
            for route in urls.urlpatterns
            for method in ("get", "post", "put", "patch", "delete")
            if hasattr(route.callback.view_class, method)
            and method in route.callback.view_class.http_method_names
        ]
        self.assertEqual(len(rows), len(views))
        for method, path, allowed, denied in rows:
            with self.subTest(f"{method} {path}"):
                r_den = getattr(self.client_for(denied), method)(f"/api/v1/claims/{path}", {} if method != "get" else None, format="json")
                self.assertEqual(r_den.status_code, 403)
                r_ok = getattr(self.client_for(allowed), method)(f"/api/v1/claims/{path}", {} if method != "get" else None, format="json")
                self.assertNotIn(r_ok.status_code, (401, 403, 405, 500))

        set_module_enabled(self.facility, "claims", False)
        for method, path, allowed, _ in rows:
            r_off = getattr(self.client_for(allowed), method)(f"/api/v1/claims/{path}", {} if method != "get" else None, format="json")
            self.assertEqual(r_off.status_code, 403)

    def test_full_claims_lifecycle_remittance_ageing_and_rules(self):
        # Eligibility simulated check
        elig = self.api(
            self.insurance_officer,
            "post",
            f"claims/policies/{self.policy.pk}/eligibility/",
            {"source": "simulated_check"},
            expect=201,
        )
        self.assertEqual(elig["status"], "eligible")

        # Require preauth when scheme requires it
        self.api(
            self.admin,
            "patch",
            f"claims/schemes/{self.scheme.pk}/",
            {"requires_preauth": True},
        )
        inv = self.invoice("1000")
        self.api(
            self.insurance_officer,
            "post",
            "claims/claims/",
            {"patient_id": str(self.who.pk), "policy_id": str(self.policy.pk), "invoice_ids": [str(inv.pk)]},
            expect=400,
        )

        # Request & approve pre-auth
        pa = self.api(
            self.insurance_officer,
            "post",
            "claims/preauths/",
            {
                "patient_id": str(self.who.pk),
                "policy_id": str(self.policy.pk),
                "requested_amount": "900.00",
                "diagnosis_summary": "Acute pneumonia",
                "justification": "Requires inpatient monitoring",
            },
            expect=201,
        )
        self.assertTrue(pa["number"].startswith("PA/"))
        pa_app = self.api(
            self.insurance_officer,
            "post",
            f"claims/preauths/{pa['id']}/decision/",
            {"decision": "approved", "approved_amount": "900.00", "reference_number": "HIB-PA-88"},
        )
        self.assertEqual(pa_app["status"], "approved")

        # Build claim draft -> co-pay 10% of 1000 = 100, claimed = 900
        claim = self.api(
            self.insurance_officer,
            "post",
            "claims/claims/",
            {
                "patient_id": str(self.who.pk),
                "policy_id": str(self.policy.pk),
                "invoice_ids": [str(inv.pk)],
                "pre_authorisation_id": pa["id"],
            },
            expect=201,
        )
        self.assertEqual(claim["copay_amount"], "100.00")
        self.assertEqual(claim["claimed_amount"], "900.00")

        # Missing required document blocks submission
        self.api(self.insurance_officer, "post", f"claims/claims/{claim['id']}/submit/", {"note": "go"}, expect=400)
        self.api(
            self.insurance_officer,
            "post",
            f"claims/claims/{claim['id']}/documents/",
            {"document_type": "claim_form", "title": "Signed HIB form", "reference": "DOC-1"},
            expect=201,
        )
        submitted = self.api(self.insurance_officer, "post", f"claims/claims/{claim['id']}/submit/", {"note": "Submitted"})
        self.assertEqual(submitted["status"], "submitted")
        self.assertTrue(submitted["number"].startswith("CLM/"))

        # Partially approve -> appeal -> resubmit -> approve -> remit
        part = self.api(
            self.insurance_officer,
            "post",
            f"claims/claims/{claim['id']}/adjudicate/",
            {"decision": "partially_approved", "approved_amount": "700.00", "payer_reference": "ADJ-1", "note": "Lab cap"},
        )
        self.assertEqual(part["disallowed_amount"], "200.00")
        appealed = self.api(
            self.insurance_officer,
            "post",
            f"claims/claims/{claim['id']}/appeal/",
            {"note": "Attach lab justification"},
        )
        self.assertEqual(appealed["status"], "appealed")
        resub = self.api(self.insurance_officer, "post", f"claims/claims/{claim['id']}/submit/", {"note": "Resubmit"})
        self.assertEqual(resub["status"], "submitted")
        app = self.api(
            self.insurance_officer,
            "post",
            f"claims/claims/{claim['id']}/adjudicate/",
            {"decision": "approved", "payer_reference": "ADJ-2"},
        )
        self.assertEqual(app["approved_amount"], "900.00")

        # Ageing shows 900.00 in 0_30 bucket before remittance
        ageing = self.api(self.insurance_officer, "get", "claims/ageing/")
        self.assertEqual(ageing["totals"]["0_30"], "900.00")

        # Record remittance with TDS withheld -> reconciles billing invoice balance!
        remit = self.api(
            self.insurance_officer,
            "post",
            "claims/remittances/",
            {
                "payer_id": str(self.payer.pk),
                "reference_number": "EFT-9901",
                "received_date": timezone.localdate().isoformat(),
                "allocations": [
                    {
                        "claim_id": claim["id"],
                        "invoice_id": str(inv.pk),
                        "settled_amount": "900.00",
                        "disallowed_amount": "0.00",
                        "tds_withheld": "90.00",
                    }
                ],
            },
            expect=201,
        )
        self.assertEqual(remit["net_received"], "810.00")
        self.assertEqual(self.balance(inv), D("190.00"))  # 1000 - 810 net bank payment
        detail = self.api(self.insurance_officer, "get", f"claims/claims/{claim['id']}/")
        self.assertEqual(detail["status"], "settled")
        self.assertGreaterEqual(len(detail["events"]), 5)

        # ClaimEvent and RemittanceAdvice are append-only
        with self.assertRaises(AppendOnlyError):
            ClaimEvent.objects.first().save()
        with self.assertRaises(AppendOnlyError):
            RemittanceAdvice.objects.first().delete()

    def test_module_blocker_and_patient_merge_blockers(self):
        inv = self.invoice("400")
        pa = services.request_preauth(
            facility=self.facility,
            patient_id=self.who.pk,
            policy_id=self.policy.pk,
            requested_amount=D("400"),
            diagnosis_summary="Fever",
            justification="Observation",
            user=self.insurance_officer,
        )
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "claims", False)

        # Patient merge blocked by active policy and open pre-auth
        target = self.patient("Canonical Patient")
        _, summary = merge_services.inspect_pair(self.who, target, self.facility)
        self.assertIn("An active insurance policy exists. Deactivate or close it first.", summary["blockers"])
        self.assertIn("An open insurance pre-authorisation exists. Decide or close it first.", summary["blockers"])

        services.decide_preauth(
            facility=self.facility,
            preauth_id=pa.pk,
            decision="rejected",
            decision_note="Not required",
            user=self.insurance_officer,
        )
        claim = services.create_claim(
            facility=self.facility,
            patient_id=self.who.pk,
            policy_id=self.policy.pk,
            invoice_ids=[inv.pk],
            documents=[{"document_type": "claim_form", "title": "Form"}],
            user=self.insurance_officer,
        )
        _, summary2 = merge_services.inspect_pair(self.who, target, self.facility)
        self.assertIn("An open insurance claim exists. Settle or close it first.", summary2["blockers"])

        # Settle/reject claim and deactivate policy -> blockers clear
        services.submit_claim(facility=self.facility, claim_id=claim.pk, user=self.insurance_officer)
        services.adjudicate_claim(
            facility=self.facility, claim_id=claim.pk, decision="rejected", note="Closed", user=self.insurance_officer
        )
        services.enroll_policy(
            facility=self.facility,
            policy_id=self.policy.pk,
            patient_id=self.who.pk,
            scheme_id=self.scheme.pk,
            policy_number=self.policy.policy_number,
            member_id=self.policy.member_id,
            valid_from=self.policy.valid_from,
            valid_to=self.policy.valid_to,
            is_active=False,
            user=self.insurance_officer,
        )
        _, summary3 = merge_services.inspect_pair(self.who, target, self.facility)
        self.assertFalse(any("insurance" in b.lower() for b in summary3["blockers"]))
        set_module_enabled(self.facility, "claims", False)

    def test_cross_facility_and_tenant_isolation(self):
        inv = self.invoice("500")
        claim = services.create_claim(
            facility=self.facility,
            patient_id=self.who.pk,
            policy_id=self.policy.pk,
            invoice_ids=[inv.pk],
            user=self.insurance_officer,
        )
        other_fac = Facility.objects.create(tenant=self.tenant, code="CF2", group_code="C02", name="Claims Fac 2")
        ensure_facility_modules(other_fac)
        set_module_enabled(other_fac, "claims", True)
        other_ins = self.staff("ins-f2", "Insurance officer", other_fac)
        self.assertEqual(self.api(other_ins, "get", "claims/claims/", facility=other_fac), [])
        self.api(other_ins, "get", f"claims/claims/{claim.pk}/", facility=other_fac, expect=404)

        t2, f2 = onboard_tenant(slug="t2-clm", name="Tenant 2", facility_code="C03", facility_name="T2 Claims")
        with connection.cursor() as cur:
            cur.execute("SET LOCAL app.current_tenant_id = %s", [str(t2.pk)])
            self.assertEqual(InsuranceScheme.objects.count(), 0)
            self.assertEqual(PatientPolicy.objects.count(), 0)
            self.assertEqual(InsuranceClaim.objects.count(), 0)
        self.assertEqual(len(list(apps.get_app_config("claims").get_models())), 10)


class ClaimsConcurrencyTests(ClaimsBase, TransactionTestCase):
    def race(self, *functions):
        barrier = Barrier(len(functions), timeout=20)

        def run(fn):
            close_old_connections()
            try:
                barrier.wait()
                return fn()
            except (ValidationError, ModuleLockedError) as err:
                return err
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return [r for r in pool.map(run, functions) if not isinstance(r, Exception)]

    def test_concurrent_claim_submission_gap_free_numbers_and_single_submit(self):
        claims_list = []
        for idx in range(3):
            inv = self.invoice("500")
            c = services.create_claim(
                facility=self.facility,
                patient_id=self.who.pk,
                policy_id=self.policy.pk,
                invoice_ids=[inv.pk],
                documents=[{"document_type": "claim_form", "title": f"Doc {idx}"}],
                user=self.insurance_officer,
            )
            claims_list.append(c)

        done = self.race(*[
            lambda cid=c.pk: services.submit_claim(facility=self.facility, claim_id=cid, user=self.insurance_officer)
            for c in claims_list
            for _ in range(2)
        ])
        self.assertEqual(len(done), 3)
        nums = sorted(int(c.number[-5:]) for c in InsuranceClaim.objects.all())
        self.assertEqual(nums, [1, 2, 3])

    def test_concurrent_claim_creation_never_double_claims_same_invoice(self):
        inv = self.invoice("500")
        done = self.race(*[
            lambda: services.create_claim(
                facility=self.facility,
                patient_id=self.who.pk,
                policy_id=self.policy.pk,
                invoice_ids=[inv.pk],
                user=self.insurance_officer,
            )
            for _ in range(4)
        ])
        self.assertEqual(len(done), 1)
        self.assertEqual(InsuranceClaim.objects.count(), 1)
