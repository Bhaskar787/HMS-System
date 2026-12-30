"""Synthetic catalogue fixtures. Values are structural test data for fictitious assays."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility, FacilityModule, SecurityAuditEvent
from apps.identity.models import (
    ModulePermission, PractitionerProfile, RoleAssignment, RolePermission,
    RolePermissionCustomization, StaffProfile,
)
from apps.identity.rbac import sync_rbac
from apps.identity.sessions import issue_tokens

from .models import LabCategory, LabPanelMember, LabParameter, LabReferenceRule, LabTest, LabTestVersion

URL = "/api/v1/laboratory/catalogue/"
LAB_CONFIGURATION = ["SYNTH:LAB", "SYNTH:OTHER", "REMOTE:LAB"]


def staff(facility, role, login, *, scope=None, home=None, clinical=False, superuser=False):
    user = get_user_model().objects.create_user(username=login, is_superuser=superuser)
    profile = StaffProfile.objects.create(user=user, facility=facility, department=home,
                                          staff_code=login, full_name=f"Synthetic {login}")
    if role:
        RoleAssignment.objects.create(user=user, facility=facility, department=scope,
                                      group=Group.objects.get(name=role), valid_from=timezone.localdate())
    if clinical:
        PractitionerProfile.objects.create(staff=profile, council=PractitionerProfile.Council.NMC,
                                           registration_no=f"SYNTH-{login}")
    return user


def client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {issue_tokens(user, 'staff').access_token}",
                       HTTP_X_FACILITY_CODE=user.staff_profile.facility.code)
    return client


def setup_lab():
    facility = Facility.objects.create(code="SYNTH", name="Synthetic hospital", group_code="S01")
    lab = Department.objects.create(facility=facility, code="LAB", name="Synthetic lab", is_clinical=True)
    other = Department.objects.create(facility=facility, code="OTHER", name="Synthetic lab 2", is_clinical=True)
    sync_rbac()
    manager = staff(facility, "Hospital administrator", "manager", home=other)
    approver = staff(facility, "Pathologist", "approver", clinical=True)
    return facility, lab, other, manager, approver


def definition(category, department, unit=None):
    return {
        "name": "Synthetic assay",
        "category_id": str(category),
        "department_id": department,
        "method": "SYNTH",
        "parameters": [{"code": "MOCK", "name": "Synthetic parameter", "position": 1,
                        "value_type": "decimal", "unit_id": str(unit) if unit else None, "precision": 2}],
        "specimen_requirements": [{"code": "MOCK", "specimen_type": "SIM", "container_type": "SIM_VIAL"}],
    }


@override_settings(LABORATORY_PERFORMING_DEPARTMENTS=LAB_CONFIGURATION)
class CatalogueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.facility, cls.lab, cls.other, cls.manager, cls.approver = setup_lab()
        cls.remote = Facility.objects.create(code="REMOTE", name="Synthetic remote hospital", group_code="R01")
        cls.remote_lab = Department.objects.create(facility=cls.remote, code="LAB", name="Synthetic remote lab",
                                                   is_clinical=True)

    def setUp(self):
        self.manage = client_for(self.manager)
        self.approve = client_for(self.approver)
        category = self.manage.post(URL + "categories/", {"code": " synth ", "name": "Synthetic category"}, format="json")
        self.assertEqual(category.status_code, 201, category.data)
        self.category = category.data["id"]
        unit = self.manage.post(URL + "units/", {"code": "synth_u", "symbol": "su", "standard_code": "synthetic"},
                                format="json")
        self.assertEqual(unit.status_code, 201, unit.data)
        self.unit = unit.data["id"]
        self.today = timezone.localdate()
        self.source = definition(self.category, self.lab.pk, self.unit)

    def create(self, *, code="synth-test", draft=None, kind="single", client=None, expected=201):
        response = (client or self.manage).post(URL + "tests/", {
            "code": code, "kind": kind, "draft": self.source if draft is None else draft,
        }, format="json")
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def action(self, action, row, *, client=None, expected=200, **fields):
        response = (client or self.approve).post(URL + f"versions/{row['id']}/{action}/",
                                               {"expected_revision": row["revision"], **fields}, format="json")
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def publish(self, row, *, start=None, until=None, client=None, expected=200):
        return self.action("publish", row, client=client, expected=expected,
                           effective_from=start or self.today, effective_until=until)

    def retire(self, row, *, until=None, expected=200):
        return self.action("retire", row, expected=expected, effective_until=until or self.today, reason="superseded")

    def panel(self, code, members, expected=201):
        draft = {
            "name": "Synthetic panel", "category_id": self.category, "department_id": self.lab.pk,
            "members": [{"member_version_id": row["id"], "position": index, "required": index == 0}
                        for index, row in enumerate(members)],
        }
        return self.create(code=code, draft=draft, kind="panel", expected=expected)

    def test_normalized_stable_codes_and_individual_definition(self):
        self.assertEqual(LabCategory.objects.get(pk=self.category).code, "SYNTH")
        response = self.manage.post(URL + "categories/", {"code": "SyNtH", "name": "Duplicate"}, format="json")
        self.assertEqual(response.status_code, 409)
        response = self.manage.post(URL + "units/", {"code": " SYNTH_U ", "symbol": "dup"}, format="json")
        self.assertEqual(response.status_code, 409)
        self.create(code="sy nth", expected=400)
        row = self.create(code=" synth-test ")
        self.assertEqual(row["code"], "SYNTH-TEST")
        self.assertEqual(row["parameters"][0]["unit_id"], self.unit)
        self.assertEqual(row["specimen_requirements"][0]["method"], "SYNTH")
        self.create(code="SYNTH-test", expected=409)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabTest.objects.create(code="wrong_case", facility=self.facility, kind="single")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabCategory.objects.filter(pk=self.category).update(name="Changed meaning")

    def test_master_edits_require_fresh_revisions_and_no_references(self):
        endpoint = URL + f"categories/{self.category}/"
        reply = self.manage.patch(endpoint, {"expected_revision": 1, "name": "Synthetic renamed"}, format="json")
        self.assertEqual(reply.status_code, 200, reply.data)
        self.assertEqual(reply.data["revision"], 2)
        self.assertEqual(self.manage.patch(endpoint, {"expected_revision": 1, "name": "Stale"}, format="json").status_code, 409)
        self.create()
        self.assertEqual(self.manage.patch(endpoint, {"expected_revision": 2, "name": "Used"}, format="json").status_code, 409)
        endpoint = URL + f"units/{self.unit}/"
        self.assertEqual(self.manage.patch(endpoint, {"expected_revision": 1, "symbol": "xx"}, format="json").status_code, 409)

    def test_cross_facility_and_unapproved_routes(self):
        remote = LabCategory.objects.create(facility=self.remote, code="REMOTE", name="Synthetic remote")
        source = {**self.source, "category_id": str(remote.pk)}
        self.create(draft=source, expected=400)
        self.create(draft={**self.source, "department_id": self.remote_lab.pk}, expected=400)
        self.create(draft={**self.source, "department_id": 9999}, expected=400)
        with override_settings(LABORATORY_PERFORMING_DEPARTMENTS=[]):
            self.create(expected=400)
        row = self.create()
        self.manage.credentials(HTTP_AUTHORIZATION=f"Bearer {issue_tokens(self.manager, 'staff').access_token}",
                                HTTP_X_FACILITY_CODE=self.remote.code)
        response = self.manage.get(URL + f"versions/{row['id']}/")
        self.assertEqual(response.status_code, 403)

    def test_draft_edit_revision_and_published_immutability(self):
        row = self.create()
        endpoint = URL + f"versions/{row['id']}/"
        edited = self.manage.patch(endpoint, {**self.source, "name": "Synthetic replacement", "expected_revision": 1},
                                   format="json")
        self.assertEqual(edited.status_code, 200, edited.data)
        self.assertEqual(edited.data["revision"], 2)
        self.assertEqual(self.manage.patch(endpoint, {**self.source, "expected_revision": 1}, format="json").status_code, 409)
        published = self.publish(edited.data)
        response = self.manage.patch(endpoint, {**self.source, "expected_revision": published["revision"]}, format="json")
        self.assertEqual(response.status_code, 409)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabTestVersion.objects.filter(pk=row["id"]).update(name="Synthetic direct write")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabParameter.objects.filter(version_id=row["id"]).update(name="Synthetic direct write")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabParameter.objects.filter(version_id=row["id"]).delete()

    def test_unique_versions_overlap_retirement_and_history(self):
        first = self.publish(self.create())
        second = self.manage.post(URL + f"tests/{first['test_id']}/versions/", self.source, format="json")
        self.assertEqual(second.status_code, 201, second.data)
        self.assertEqual(second.data["number"], 2)
        self.publish(second.data, expected=409)
        self.retire(first)
        self.publish(second.data)
        payload = self.manage.get(URL + "?scope=history").data
        self.assertEqual(payload["count"], 2)
        self.assertEqual(self.manage.get(URL).data["count"], 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabTestVersion.objects.create(test_id=first["test_id"], number=2, name="Synthetic duplicate",
                                          category_id=self.category, department=self.lab)

    def test_scheduled_publication_and_database_exclusion(self):
        row = self.create()
        future = self.today + timedelta(days=2)
        saved = self.publish(row, start=future)
        self.assertEqual(self.manage.get(URL).data["count"], 0)
        self.assertEqual(self.manage.get(URL + "?scope=history").data["count"], 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabTestVersion.objects.create(
                test_id=saved["test_id"], number=3, name="Synthetic overlap",
                category_id=self.category, department=self.lab, effective_from=future,
                published_at=timezone.now(), published_by=self.approver,
            )
        self.retire(saved, until=future)
        self.assertEqual(self.manage.get(URL).data["count"], 0)

    def test_panel_pinning_validation_and_retirement_dependencies(self):
        first = self.publish(self.create())
        second_draft = self.create(code="SYNTH-TWO")
        self.panel("DRAFT-MEMBER", [second_draft], expected=400)
        self.panel("DUPLICATE", [first, first], expected=400)
        second = self.publish(second_draft)
        panel = self.publish(self.panel("SYNTH-PANEL", [first, second]))
        self.assertEqual([member["required"] for member in panel["members"]], [True, False])
        self.panel("NESTED", [panel], expected=400)
        self.retire(first, expected=409)
        self.retire(panel)
        self.retire(first)
        self.assertTrue(LabPanelMember.objects.filter(version_id=panel["id"], member_version_id=first["id"]).exists())

    def test_recursive_panel_and_inconsistent_routing_rejected(self):
        test = self.panel("SELF", [])
        edit = {key: test[key] for key in ("name", "category_id", "department_id")}
        edit.update({"expected_revision": 1, "members": [{"member_version_id": test["id"], "position": 0}]})
        self.assertEqual(self.manage.patch(URL + f"versions/{test['id']}/", edit, format="json").status_code, 400)
        test = self.publish(self.create(draft={**self.source, "department_id": self.other.pk}))
        self.panel("CROSS-LAB", [test], expected=400)

    def test_panel_member_effective_period_must_cover_panel(self):
        end = self.today + timedelta(days=2)
        first = self.publish(self.create(), until=end)
        panel = self.panel("FUTURE-PANEL", [first])
        self.publish(panel, expected=409)
        self.publish(panel, until=end)

    def test_parameter_and_unit_shapes(self):
        parameter = self.source["parameters"][0]
        for bad in (
            {**parameter, "precision": None},
            {**parameter, "value_type": "text"},
            {**parameter, "value_type": "coded", "allowed_values": ["dup", "DUP"], "unit_id": None, "precision": None},
            {**parameter, "unit_id": "00000000-0000-4000-8000-000000000001"},
        ):
            with self.subTest(parameter=bad):
                self.create(draft={**self.source, "parameters": [bad]}, expected=400)
        self.create(draft={**self.source, "parameters": [
            {**parameter, "value_type": "coded", "allowed_values": ["mock_a"], "unit_id": None, "precision": None},
            {"code": "mock_text", "name": "Synthetic text", "position": 2, "value_type": "text"},
        ]})

    def test_reference_bounds_and_approval_are_structural(self):
        # These arbitrary bounds describe a simulated measurement, with no clinical meaning.
        rule = {"parameter_code": "MOCK", "specimen_code": "MOCK", "unit_id": self.unit, "kind": "reference",
                "method": "SYNTH", "effective_from": self.today, "lower": "1.231", "upper": "2.349",
                "provenance": "Synthetic fixture, no clinical application"}
        for bad in (
            {**rule, "lower": "9"},
            {**rule, "upper": "1.231", "upper_inclusive": False},
            {**rule, "unit_id": None},
            {**rule, "effective_until": self.today},
            {**rule, "parameter_code": "MISSING"},
            {**rule, "specimen_code": "MISSING"},
            {**rule, "method": "UNRELATED"},
            {**rule, "coded_values": ["MOCK_A"]},
        ):
            with self.subTest(rule=bad):
                self.create(draft={**self.source, "reference_rules": [bad]}, expected=400)
        self.create(draft={**self.source, "reference_rules": [rule, rule]}, expected=400)
        row = self.create(draft={**self.source, "reference_rules": [rule, {**rule, "kind": "critical"}]})
        saved = self.publish(row)
        self.assertEqual(len(saved["reference_rules"]), 2)
        self.assertTrue(all(rule["approved_by_id"] == self.approver.pk for rule in saved["reference_rules"]))
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabReferenceRule.objects.filter(version_id=row["id"]).update(provenance="Attempted change")

    def test_invalid_specimens_and_incomplete_publication(self):
        requirement = self.source["specimen_requirements"][0]
        self.create(draft={**self.source, "specimen_requirements": [requirement, requirement]}, expected=400)
        self.create(draft={**self.source, "specimen_requirements": [{**requirement, "method": "MISMATCH"}]},
                    expected=400)
        self.publish(self.create(draft={**self.source, "specimen_requirements": []}), expected=400)

    def test_scope_readiness_and_denials(self):
        row = self.create()
        doctor = staff(self.facility, "Doctor", "dept-doc", scope=self.lab, home=self.other)
        department_client = client_for(doctor)
        self.assertEqual(department_client.get(URL + f"versions/{row['id']}/").status_code, 404)
        self.publish(row)
        self.assertEqual(department_client.get(URL).data["count"], 1)
        self.assertEqual(department_client.get(URL, HTTP_X_DEPARTMENT_CODE=self.other.code).status_code, 403)
        self.assertEqual(self.manage.post(URL + "categories/", {"code": "EX", "name": "Synthetic"},
                                          format="json", HTTP_X_DEPARTMENT_CODE=self.other.code).status_code, 403)
        self.assertEqual(APIClient().get(URL).status_code, 401)
        self.assertFalse(self.manage.get(URL + "readiness/").data["clinical_operations_available"])
        with override_settings(LABORATORY_OPERATIONALLY_APPROVED_FACILITIES=[self.facility.code]):
            ready = self.manage.get(URL + "readiness/").data
            self.assertEqual(ready["state"], "catalogue_approved")
            self.assertTrue(ready["operationally_approved"])
            self.assertFalse(ready["clinical_operations_available"])
        FacilityModule.objects.filter(facility=self.facility, module_id="laboratory").update(is_enabled=False)
        self.assertEqual(self.manage.get(URL + "readiness/").data["state"], "module_disabled")
        self.assertEqual(self.manage.get(URL).status_code, 403)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.catalogue.authorization_denied").exists())

    def test_no_wildcard_or_broad_module_grants(self):
        for role, is_superuser in (("Insurance officer", False), (None, True)):
            user = staff(self.facility, role, f"synth-{is_superuser}", superuser=is_superuser)
            self.assertEqual(client_for(user).get(URL).status_code, 403)
        self.assertEqual(self.manage.get(URL + "readiness/").data["state"], "configuration_available")
        self.create()

    def test_author_clinical_authority_and_revocation(self):
        row = self.create()
        inactive_registration = staff(self.facility, "Pathologist", "no-reg")
        self.publish(row, client=client_for(inactive_registration), expected=403)
        PractitionerProfile.objects.filter(staff__user=self.approver).update(valid_until=self.today - timedelta(days=1))
        self.publish(row, expected=403)
        PractitionerProfile.objects.filter(staff__user=self.approver).update(valid_until=None)
        RoleAssignment.objects.create(user=self.manager, facility=self.facility, group=Group.objects.get(name="Pathologist"), valid_from=self.today)
        PractitionerProfile.objects.create(staff=self.manager.staff_profile, council="NMC", registration_no="SYNTH-SELF")
        self.publish(row, client=self.manage, expected=403)
        editor = staff(self.facility, "Hospital administrator", "draft-editor")
        changed = client_for(editor).patch(URL + f"versions/{row['id']}/", {**self.source, "expected_revision": 1},
                                           format="json")
        self.assertEqual(changed.status_code, 200, changed.data)
        self.publish(changed.data, client=self.manage, expected=403)
        assignment = RoleAssignment.objects.get(user=self.approver)
        assignment.revoked_at = timezone.now()
        assignment.revoked_by = self.manager
        assignment.save(update_fields=["revoked_at", "revoked_by"])
        self.publish(changed.data, expected=403)

    def test_customize_sync_and_delegation_protection(self):
        from apps.identity.delegation import role_is_delegatable
        self.assertFalse(role_is_delegatable("Pathologist"))
        self.assertFalse(role_is_delegatable("Hospital administrator"))
        self.assertTrue(role_is_delegatable("Doctor"))
        doctor = Group.objects.get(name="Doctor")
        RolePermissionCustomization.objects.create(group=doctor, customized_by=self.manager)
        RolePermission.objects.filter(group=doctor, permission__code="laboratory.catalog_read").delete()
        sync_rbac()
        self.assertFalse(RolePermission.objects.filter(group=doctor, permission__code="laboratory.catalog_read").exists())
        self.assertEqual(ModulePermission.objects.filter(code__startswith="laboratory.catalog_").count(), 3)

    def test_audit_failure_rolls_back_draft_and_publication(self):
        with patch("apps.laboratory.services.record_security_event", side_effect=RuntimeError("Synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.create()
        self.assertFalse(LabTest.objects.filter(facility=self.facility).exists())
        row = self.create()
        with patch("apps.laboratory.services.record_security_event", side_effect=RuntimeError("Synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.publish(row)
        self.assertIsNone(LabTestVersion.objects.get(pk=row["id"]).published_at)
        self.assertEqual(self.manage.get(URL + "?scope=drafts").data["count"], 1)


@override_settings(LABORATORY_PERFORMING_DEPARTMENTS=LAB_CONFIGURATION)
class CatalogueConcurrencyTests(TransactionTestCase):
    def test_only_one_conflicting_publication_commits(self):
        facility, lab, _, manager, approver = setup_lab()
        manager_client = client_for(manager)
        category = manager_client.post(URL + "categories/", {"code": "SYNTH", "name": "Synthetic"}, format="json")
        self.assertEqual(category.status_code, 201, category.data)
        draft = definition(category.data["id"], lab.pk)
        first = manager_client.post(URL + "tests/", {"code": "SYNTH", "kind": "single", "draft": draft}, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        second = manager_client.post(URL + f"tests/{first.data['test_id']}/versions/", draft, format="json")
        self.assertEqual(second.status_code, 201, second.data)
        headers = {"HTTP_AUTHORIZATION": f"Bearer {issue_tokens(approver, 'staff').access_token}",
                   "HTTP_X_FACILITY_CODE": facility.code}
        ready = Barrier(2, timeout=10)

        def publish(row):
            close_old_connections()
            try:
                ready.wait()
                return APIClient().post(URL + f"versions/{row['id']}/publish/", {
                    "expected_revision": 1, "effective_from": timezone.localdate(),
                }, format="json", **headers).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses = list(executor.map(publish, [first.data, second.data]))
        self.assertEqual(sorted(statuses), [200, 409])
        self.assertEqual(LabTestVersion.objects.filter(published_at__isnull=False).count(), 1)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="laboratory.catalogue.version_published").count(), 1)
