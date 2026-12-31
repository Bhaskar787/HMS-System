from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta
from decimal import Decimal
from threading import Barrier

from django.contrib.auth.models import Group
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.errors import AppendOnlyError
from apps.core.models import Department
from apps.core.modules import ModuleLockedError, set_module_enabled
from apps.core.tenant_context import tenant_context
from apps.core.tenants import onboard_tenant
from apps.identity.lifecycle_services import preview as lifecycle_preview
from apps.identity.models import RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac

from .models import AttendanceLog, ClinicalPrivilege, CredentialRecord, PayRun, Payslip, ShiftTemplate
from .services import (
    assign_duty_roster,
    calculate_payrun,
    create_payrun,
    finalise_payrun,
    grant_privilege,
    initiate_clearance,
    revoke_privilege,
    save_pay_structure,
    save_payroll_config,
)


def _setup_hr_hospital(slug="hr-hosp", code="H01"):
    sync_rbac()
    tenant, facility = onboard_tenant(
        slug=slug,
        name=f"Hospital {slug}",
        plan_code="enterprise",
        facility_code=code,
        facility_name=f"Campus {code}",
    )
    set_module_enabled(facility, "hr", True)
    dept = Department.objects.create(facility=facility, code="MED", name="Medicine")
    return tenant, facility, dept


def _make_staff_user(facility, dept, username, role_name=None):
    user = User.objects.create_user(username, f"{username}@hr.local", "Pass12345!")
    staff = StaffProfile.objects.create(
        staff_code=username.upper(), full_name=username.title(), user=user, facility=facility, department=dept
    )
    if role_name:
        RoleAssignment.objects.create(
            user=user,
            group=Group.objects.get(name=role_name),
            facility=facility,
            valid_from=date(2026, 1, 1),
        )
    return user, staff


class HrRosterPayrollAndClearanceTests(TestCase):
    def setUp(self):
        self.tenant, self.facility, self.dept = _setup_hr_hospital()
        self.admin, self.admin_staff = _make_staff_user(self.facility, self.dept, "hr_admin", "Hospital administrator")
        self.accounts, self.acc_staff = _make_staff_user(self.facility, self.dept, "hr_acc", "Accounts manager")
        self.doctor, self.doc_staff = _make_staff_user(self.facility, self.dept, "hr_doc", "Doctor")
        self.headers = {"HTTP_X_TENANT_SLUG": "hr-hosp", "HTTP_X_FACILITY_CODE": "H01"}

    def _client(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_credentials_expiry_alerts_privileges_and_departure_blocker(self):
        adm_c = self._client(self.admin)
        today = timezone.localdate()
        # 20-day expiry -> days_30 bucket; 75-day -> days_90 bucket
        c1 = adm_c.post(
            "/api/v1/hr/credentials/",
            {
                "staff_id": self.doc_staff.pk,
                "council": "NMC",
                "registration_number": "NMC-12345",
                "issued_date": str(today - timedelta(days=365)),
                "expiry_date": str(today + timedelta(days=20)),
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(c1.status_code, 201)
        self.assertEqual(
            adm_c.post(
                f"/api/v1/hr/credentials/{c1.data['id']}/verify/",
                {"verification_status": "verified"},
                format="json",
                **self.headers,
            ).status_code,
            200,
        )
        alerts = adm_c.get("/api/v1/hr/credentials/alerts/", **self.headers)
        self.assertEqual(len(alerts.data["days_30"]), 1)

        # Grant active privilege + start clearance -> blocks identity staff departure & clearance completion
        priv = adm_c.post(
            "/api/v1/hr/privileges/",
            {
                "staff_id": self.doc_staff.pk,
                "privilege_code": "ICU",
                "scope": "ICU attending",
                "valid_from": str(today),
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(priv.status_code, 201)

        clr = adm_c.post(
            "/api/v1/hr/clearances/",
            {"staff_id": self.doc_staff.pk, "notes": "Resigned"},
            format="json",
            **self.headers,
        )
        self.assertEqual(clr.status_code, 201)

        # Identity departure preview sees HR blocker
        from django.test import RequestFactory
        req = RequestFactory().post("/api/v1/staff/accounts/HR_DOC/lifecycle/depart/")
        req.user = self.admin
        req.META["HTTP_X_FACILITY_CODE"] = self.facility.code
        preview_data = lifecycle_preview(req, "staff", self.doc_staff.pk, "depart")
        self.assertTrue(any("hr offboarding" in b.lower() for b in preview_data["blockers"]))

        # Cannot complete clearance while privilege is active
        self.assertEqual(
            adm_c.post(f"/api/v1/hr/clearances/{clr.data['id']}/complete/", **self.headers).status_code,
            409,
        )

        # Revoke privilege, tick checklist, complete clearance
        self.assertEqual(
            adm_c.post(
                f"/api/v1/hr/privileges/{priv.data['id']}/revoke/",
                {"reason": "Staff departing"},
                format="json",
                **self.headers,
            ).status_code,
            200,
        )
        self.assertEqual(
            adm_c.patch(
                f"/api/v1/hr/clearances/{clr.data['id']}/",
                {"privileges_revoked": True, "handover_completed": True, "assets_returned": True, "accounts_settled": True},
                format="json",
                **self.headers,
            ).status_code,
            200,
        )
        self.assertEqual(
            adm_c.post(f"/api/v1/hr/clearances/{clr.data['id']}/complete/", **self.headers).status_code,
            200,
        )

    def test_shift_roster_overnight_overlap_and_idempotent_attendance(self):
        adm_c = self._client(self.admin)
        night = adm_c.post(
            "/api/v1/hr/shifts/",
            {"code": "NIGHT", "name": "Night Shift", "start_time": "20:00:00", "end_time": "08:00:00"},
            format="json",
            **self.headers,
        )
        self.assertEqual(night.status_code, 201)
        morning = adm_c.post(
            "/api/v1/hr/shifts/",
            {"code": "MORN", "name": "Morning Shift", "start_time": "07:00:00", "end_time": "14:00:00"},
            format="json",
            **self.headers,
        )
        self.assertEqual(morning.status_code, 201)

        # Assign Night shift on 2026-06-01 (ends 2026-06-02 08:00)
        r1 = adm_c.post(
            "/api/v1/hr/rosters/",
            {
                "staff_id": self.doc_staff.pk,
                "department_id": self.dept.pk,
                "shift_id": night.data["id"],
                "roster_date": "2026-06-01",
                "on_call": True,
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(r1.status_code, 201)

        # Morning shift on 2026-06-02 (07:00-14:00) overlaps Night shift -> 409
        r2 = adm_c.post(
            "/api/v1/hr/rosters/",
            {
                "staff_id": self.doc_staff.pk,
                "department_id": self.dept.pk,
                "shift_id": morning.data["id"],
                "roster_date": "2026-06-02",
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(r2.status_code, 409)

        # Idempotent attendance punch ingestion
        punch = {
            "staff_code": "HR_DOC",
            "biometric_id": "BIO-101",
            "punch_at": "2026-06-01T20:01:00Z",
            "direction": "in",
            "source_device": "GATE-01",
            "idempotency_key": "GATE01-101-1",
        }
        p1 = adm_c.post("/api/v1/hr/attendance/", punch, format="json", **self.headers)
        p2 = adm_c.post("/api/v1/hr/attendance/", punch, format="json", **self.headers)
        self.assertEqual(p1.status_code, 201)
        self.assertEqual(p2.status_code, 200)
        self.assertEqual(p1.data["id"], p2.data["id"])
        self.assertEqual(AttendanceLog.objects.count(), 1)

    def test_facility_configured_decimal_payroll_sod_and_immutability(self):
        adm_c = self._client(self.admin)
        acc_c = self._client(self.accounts)

        # Configure facility payroll rules (no hardcoded statutory rates)
        cfg = adm_c.put(
            "/api/v1/hr/payroll/config/",
            {
                "currency": "NPR",
                "ssf_base": "basic",
                "ssf_employee_percent": "11.000",
                "ssf_employer_percent": "20.000",
                "tax_brackets": [
                    {"up_to": "50000.00", "rate_percent": "1.0"},
                    {"up_to": None, "rate_percent": "10.0"},
                ],
                "allowance_components": [{"code": "HRA", "name": "House Rent"}],
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(cfg.status_code, 200)

        # Pay structure: basic 50000 + HRA 10000 = gross 60000; ssf_emp = 5500; taxable = 54500
        # tax = 50000*1% (500) + 4500*10% (450) = 950; other ded = 500 -> total ded = 6950; net = 53050
        st = adm_c.post(
            "/api/v1/hr/payroll/structures/",
            {
                "staff_id": self.doc_staff.pk,
                "effective_from": "2026-01-01",
                "basic_salary": "50000.00",
                "allowances": {"HRA": "10000.00"},
                "deductions": {"CANTEEN": "500.00"},
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(st.status_code, 201)

        run = adm_c.post(
            "/api/v1/hr/payroll/runs/",
            {"period_year": 2026, "period_month": 6},
            format="json",
            **self.headers,
        )
        self.assertEqual(run.status_code, 201)
        run_id = run.data["id"]

        calc = adm_c.post(f"/api/v1/hr/payroll/runs/{run_id}/calculate/", **self.headers)
        self.assertEqual(calc.status_code, 200)
        slip = calc.data["payslips"][0]
        self.assertEqual(slip["gross_pay"], "60000.00")
        self.assertEqual(slip["ssf_employee"], "5500.00")
        self.assertEqual(slip["ssf_employer"], "10000.00")
        self.assertEqual(slip["income_tax"], "950.00")
        self.assertEqual(slip["total_deductions"], "6950.00")
        self.assertEqual(slip["net_pay"], "53050.00")

        # Open payrun blocks disabling hr module
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "hr", False)

        # SoD: calculator (admin) cannot approve/finalise their own payrun
        self.assertEqual(adm_c.post(f"/api/v1/hr/payroll/runs/{run_id}/approve/", **self.headers).status_code, 409)

        # Accounts manager approves & finalises
        self.assertEqual(acc_c.post(f"/api/v1/hr/payroll/runs/{run_id}/approve/", **self.headers).status_code, 200)
        fin = acc_c.post(f"/api/v1/hr/payroll/runs/{run_id}/finalise/", **self.headers)
        self.assertEqual(fin.status_code, 200)
        self.assertEqual(fin.data["status"], "finalised")

        # Finalised PayRun & Payslip are immutable
        with self.assertRaises(AppendOnlyError):
            PayRun.objects.get(pk=run_id).save()
        with self.assertRaises(AppendOnlyError):
            Payslip.objects.get(payrun_id=run_id).delete()

        # Now HR module can be disabled
        set_module_enabled(self.facility, "hr", False)

    def test_permissions_and_cross_tenant_rls_isolation(self):
        doc_c = self._client(self.doctor)
        self.assertEqual(doc_c.get("/api/v1/hr/credentials/", **self.headers).status_code, 403)
        self.assertEqual(
            self._client(self.accounts).post(
                "/api/v1/hr/shifts/",
                {"code": "D", "name": "Day", "start_time": "08:00:00", "end_time": "16:00:00"},
                format="json",
                **self.headers,
            ).status_code,
            403,
        )

        other_tenant, other_fac, _ = _setup_hr_hospital(slug="hr-other", code="H02")
        other_adm, _ = _make_staff_user(other_fac, None, "hr_other_adm", "Hospital administrator")
        res = self._client(other_adm).get(
            "/api/v1/hr/payroll/runs/", HTTP_X_TENANT_SLUG="hr-other", HTTP_X_FACILITY_CODE="H02"
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data, [])
        with tenant_context(other_tenant.id):
            self.assertEqual(PayRun.objects.count(), 0)


class HrConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.tenant, self.facility, self.dept = _setup_hr_hospital(slug="hr-conc", code="H03")
        self.admin, _ = _make_staff_user(self.facility, self.dept, "hc_admin", "Hospital administrator")
        self.acc, _ = _make_staff_user(self.facility, self.dept, "hc_acc", "Accounts manager")
        self.doc, self.doc_staff = _make_staff_user(self.facility, self.dept, "hc_doc", "Doctor")
        self.shift = ShiftTemplate.objects.create(
            facility=self.facility, code="DAY", name="Day", start_time=time(8, 0), end_time=time(16, 0)
        )

    def test_concurrent_roster_booking_and_payrun_finalisation(self):
        book_barrier = Barrier(2, timeout=20)

        def book(_):
            close_old_connections()
            try:
                book_barrier.wait()
                assign_duty_roster(
                    facility=self.facility,
                    staff_id=self.doc_staff.pk,
                    department_id=self.dept.pk,
                    shift_id=self.shift.pk,
                    roster_date=date(2026, 7, 1),
                )
                return "ok"
            except Exception as exc:
                return type(exc).__name__
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            res = list(pool.map(book, range(2)))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(res.count("HrConflict"), 1, res)

        # Concurrent payrun finalisation
        save_payroll_config(facility=self.facility)
        save_pay_structure(
            facility=self.facility,
            staff_id=self.doc_staff.pk,
            effective_from=date(2026, 1, 1),
            basic_salary=Decimal("30000.00"),
        )
        run = create_payrun(facility=self.facility, period_year=2026, period_month=7, actor=self.admin)
        calculate_payrun(facility=self.facility, payrun_id=run.pk, actor=self.admin)

        fin_barrier = Barrier(2, timeout=20)

        def finalise(_):
            close_old_connections()
            try:
                fin_barrier.wait()
                finalise_payrun(facility=self.facility, payrun_id=run.pk, actor=self.acc)
                return "ok"
            except Exception as exc:
                return type(exc).__name__
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            fin_res = list(pool.map(finalise, range(2)))
        self.assertEqual(fin_res.count("ok"), 1, fin_res)
        self.assertEqual(fin_res.count("HrConflict"), 1, fin_res)
