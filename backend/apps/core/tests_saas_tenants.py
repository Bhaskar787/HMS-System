from datetime import date

from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.errors import ModuleLockedError
from apps.core.models import Facility, SubscriptionPlan, Tenant
from apps.core.modules import is_module_enabled, set_module_enabled
from apps.core.tenant_context import tenant_context
from apps.core.tenants import get_default_tenant, onboard_tenant, sync_subscription_plans
from apps.identity.models import RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient


class SaaSTenantAndRLSTests(TestCase):
    def setUp(self):
        sync_rbac()
        sync_subscription_plans()
        self.default_tenant = get_default_tenant()

    def test_starter_plan_locks_later_phase_modules(self):
        tenant_a, fac_a = onboard_tenant(
            slug="clinic-alpha",
            name="Clinic Alpha",
            plan_code="starter",
            facility_code="B01",
            facility_name="Alpha Main",
        )
        self.assertEqual(tenant_a.plan.code, "starter")
        self.assertTrue(is_module_enabled(fac_a, "registration"))
        self.assertFalse(is_module_enabled(fac_a, "ipd"))
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(fac_a, "ipd", True)

    def test_postgresql_rls_isolates_tenant_rows(self):
        tenant_a, fac_a = onboard_tenant(
            slug="hospital-a",
            name="Hospital A",
            plan_code="growth",
            facility_code="C01",
            facility_name="Branch C01",
        )
        tenant_b, fac_b = onboard_tenant(
            slug="hospital-b",
            name="Hospital B",
            plan_code="enterprise",
            facility_code="D01",
            facility_name="Branch D01",
        )
        StaffProfile.objects.create(
            staff_code="STF-C1", full_name="Alice A", facility=fac_a
        )
        StaffProfile.objects.create(
            staff_code="STF-D1", full_name="Bob B", facility=fac_b
        )
        Patient.objects.create(
            uhid="C01-0000001-0",
            registered_facility=fac_a,
            name="Patient Alpha",
            sex="F",
            dob=date(1995, 1, 1),
        )
        Patient.objects.create(
            uhid="D01-0000001-0",
            registered_facility=fac_b,
            name="Patient Beta",
            sex="M",
            dob=date(1992, 5, 10),
        )

        with tenant_context(tenant_a):
            self.assertEqual(list(Facility.objects.values_list("code", flat=True)), ["C01"])
            self.assertEqual(list(StaffProfile.objects.values_list("staff_code", flat=True)), ["STF-C1"])
            self.assertEqual(list(Patient.objects.values_list("uhid", flat=True)), ["C01-0000001-0"])

        with tenant_context(tenant_b):
            self.assertEqual(list(Facility.objects.values_list("code", flat=True)), ["D01"])
            self.assertEqual(list(StaffProfile.objects.values_list("staff_code", flat=True)), ["STF-D1"])
            self.assertEqual(list(Patient.objects.values_list("uhid", flat=True)), ["D01-0000001-0"])

        # Verify database-level PostgreSQL RLS under a NOSUPERUSER / NOBYPASSRLS role.
        from django.db import connection, transaction
        if connection.vendor == "postgresql":
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'hms_rls_verify') "
                        "THEN CREATE ROLE hms_rls_verify NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;"
                    )
                    cursor.execute("GRANT USAGE ON SCHEMA public TO hms_rls_verify;")
                    cursor.execute("GRANT SELECT ON core_facility, patients_patient TO hms_rls_verify;")
                    cursor.execute("SET LOCAL ROLE hms_rls_verify;")
                    cursor.execute("SELECT set_config('app.current_tenant_id', %s, true);", [str(tenant_a.pk)])
                    cursor.execute("SELECT code FROM core_facility ORDER BY code;")
                    self.assertEqual([r[0] for r in cursor.fetchall()], ["C01"])
                    cursor.execute("SELECT uhid FROM patients_patient ORDER BY uhid;")
                    self.assertEqual([r[0] for r in cursor.fetchall()], ["C01-0000001-0"])

    def test_platform_api_cross_tenant_block_and_plan_upgrade(self):
        super_user = User.objects.create_superuser("platform_root", "root@hms.local", "Pass12345!")
        admin_client = APIClient()
        admin_client.force_authenticate(user=super_user)

        plans_resp = admin_client.get("/api/v1/platform/plans/")
        self.assertEqual(plans_resp.status_code, 200)
        self.assertEqual({p["code"] for p in plans_resp.data}, {"starter", "growth", "enterprise"})

        create_resp = admin_client.post(
            "/api/v1/platform/tenants/",
            {
                "slug": "acme-care",
                "name": "Acme Care Hospital",
                "plan": "starter",
                "facility_code": "E01",
                "facility_name": "Acme Main",
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, 201, create_resp.content)
        self.assertEqual(create_resp.data["plan"], "starter")
        self.assertNotIn("ipd", create_resp.data["entitled_modules"])

        upgrade_resp = admin_client.patch(
            "/api/v1/platform/tenants/acme-care/",
            {"plan": "growth"},
            format="json",
        )
        self.assertEqual(upgrade_resp.status_code, 200)
        self.assertIn("ipd", upgrade_resp.data["entitled_modules"])

        # Staff user inside acme-care cannot access default tenant via X-Tenant-Slug.
        fac_e01 = Facility.objects.get(code="E01")
        staff_user = User.objects.create_user("acme_nurse", "n@acme.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="ACME-1", full_name="Acme Nurse", user=staff_user, facility=fac_e01)
        nurse_group = Group.objects.get(name="Nurse")
        RoleAssignment.objects.create(
            user=staff_user, group=nurse_group, facility=fac_e01, valid_from=date(2026, 1, 1)
        )

        staff_client = APIClient()
        login = staff_client.post("/api/v1/auth/login/", {"username": "acme_nurse", "password": "Pass12345!"}, format="json")
        self.assertEqual(login.status_code, 200)
        staff_client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")

        me_ok = staff_client.get("/api/v1/auth/me/")
        self.assertEqual(me_ok.status_code, 200)
        self.assertEqual(me_ok.data["tenant"]["slug"], "acme-care")
        self.assertEqual(me_ok.data["facility"], "E01")

        cross_tenant = staff_client.get("/api/v1/auth/me/", HTTP_X_TENANT_SLUG="default")
        self.assertEqual(cross_tenant.status_code, 403)

        # Suspend tenant -> blocked on operational endpoints.
        suspend_resp = admin_client.patch(
            "/api/v1/platform/tenants/acme-care/",
            {"status": Tenant.Status.SUSPENDED},
            format="json",
        )
        self.assertEqual(suspend_resp.status_code, 200)
        blocked = staff_client.get("/api/v1/auth/me/", HTTP_X_TENANT_SLUG="acme-care")
        self.assertEqual(blocked.status_code, 403)

    def test_module_rbac_matrix_and_tenant_role_override_isolation(self):
        tenant_a, fac_a = onboard_tenant(
            slug="tenant-rbac-a",
            name="Tenant RBAC A",
            plan_code="enterprise",
            facility_code="F01",
            facility_name="Branch F01",
        )
        tenant_b, fac_b = onboard_tenant(
            slug="tenant-rbac-b",
            name="Tenant RBAC B",
            plan_code="enterprise",
            facility_code="G01",
            facility_name="Branch G01",
        )
        admin_group = Group.objects.get(name="Hospital administrator")
        user_a = User.objects.create_user("admin_a", "a@t.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="TA-1", full_name="Admin A", user=user_a, facility=fac_a)
        RoleAssignment.objects.create(user=user_a, group=admin_group, facility=fac_a, valid_from=date(2026, 1, 1))

        nurse_b = User.objects.create_user("nurse_b", "nb@t.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="TB-1", full_name="Nurse B", user=nurse_b, facility=fac_b)
        RoleAssignment.objects.create(
            user=nurse_b, group=Group.objects.get(name="Nurse"), facility=fac_b, valid_from=date(2026, 1, 1)
        )

        client_a = APIClient()
        client_a.force_authenticate(user=user_a)
        # Module-first RBAC matrix lists module actions and grants.
        mod_resp = client_a.get("/api/v1/rbac/modules/", HTTP_X_TENANT_SLUG="tenant-rbac-a")
        self.assertEqual(mod_resp.status_code, 200)
        lab_entry = next(row for row in mod_resp.data if row["code"] == "laboratory")
        self.assertIn("laboratory.result_verify", [p["code"] for p in lab_entry["permissions"]])

        # Tenant A customizes Nurse to only hold registration.read -> Tenant B Nurse stays untouched!
        put_resp = client_a.put(
            "/api/v1/rbac/tenant/roles/Nurse/permissions/",
            {"permissions": ["registration.read"]},
            format="json",
            HTTP_X_TENANT_SLUG="tenant-rbac-a",
        )
        self.assertEqual(put_resp.status_code, 200, put_resp.content)

        from apps.identity.access import user_has_permission
        nurse_a = User.objects.create_user("nurse_a", "na@t.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="TA-2", full_name="Nurse A", user=nurse_a, facility=fac_a)
        RoleAssignment.objects.create(
            user=nurse_a, group=Group.objects.get(name="Nurse"), facility=fac_a, valid_from=date(2026, 1, 1)
        )
        self.assertFalse(user_has_permission(nurse_a, "emr.read", facility=fac_a))
        self.assertTrue(user_has_permission(nurse_a, "registration.read", facility=fac_a))
        # Tenant B retains baseline Nurse grants!
        self.assertTrue(user_has_permission(nurse_b, "emr.read", facility=fac_b))


class EnabledModuleCodesTests(TestCase):
    """The bulk lookup must always agree with the single-module check."""

    def assert_same(self, facility):
        from apps.core.catalog import MODULES
        from apps.core.modules import enabled_module_codes

        facility = Facility.objects.get(pk=facility.pk)
        expected = {row[0] for row in MODULES if is_module_enabled(facility, row[0])}
        self.assertEqual(enabled_module_codes(facility), expected)
        return expected

    def test_matches_single_check_for_plans_flags_and_missing_rows(self):
        from apps.core.models import FacilityModule, TenantModuleEntitlement
        from apps.core.modules import enabled_module_codes

        self.assertEqual(enabled_module_codes(None), set())
        for index, plan in enumerate(("starter", "growth", "enterprise")):
            tenant, facility = onboard_tenant(
                slug=f"bulk-{plan}", name=plan, plan_code=plan, facility_code=f"B0{index}", facility_name=plan)
            self.assert_same(facility)
            # A flag left on after a downgrade must not re-open an unentitled module.
            FacilityModule.objects.filter(facility=facility).update(is_enabled=True)
            self.assertEqual("ipd" in self.assert_same(facility), plan != "starter")
            FacilityModule.objects.filter(facility=facility).update(is_enabled=False)
            self.assertEqual(self.assert_same(facility), {"admin"})
            FacilityModule.objects.filter(facility=facility).update(is_enabled=True)
            TenantModuleEntitlement.objects.filter(tenant=tenant, module_id__in=["ipd", "emr", "admin"]).delete()
            self.assert_same(facility)
            FacilityModule.objects.filter(facility=facility, module_id__in=["emr", "admin"]).delete()
            self.assertNotIn("emr", self.assert_same(facility))
