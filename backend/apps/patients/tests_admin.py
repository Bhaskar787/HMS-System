from datetime import date

from django.contrib import admin
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from apps.core.models import Facility
from apps.identity.models import RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac

from .models import (
    Consent,
    Patient,
    PatientAddress,
    PatientCategory,
    PatientContact,
    PatientIdentifier,
    PatientLegacyIdMap,
    PatientMerge,
    PatientRelationship,
)
from .services import add_identifier
from .uhid import format_uhid


class PatientAdminSecurityTests(TestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(
            code="A01", name="Main Hospital", group_code="A01"
        )
        self.other_facility = Facility.objects.create(
            code="B02", name="Branch Hospital", group_code="B02"
        )
        sync_rbac()
        self.user = User.objects.create_user(
            username="patient-reader", password="Pass#123", is_staff=True
        )
        StaffProfile.objects.create(
            staff_code="PATIENT-READER", full_name="Patient Reader", user=self.user,
            facility=self.facility,
        )
        RoleAssignment.objects.create(
            user=self.user,
            group=Group.objects.get(name="Doctor"),
            facility=self.facility,
            valid_from=timezone.localdate(),
        )
        self.patient = self.make_patient(1, "Ram Patient")
        self.foreign_patient = self.make_patient(
            2, "Foreign Patient", facility=self.other_facility, prefix="B02"
        )
        self.restricted_patient = self.make_patient(
            3, "Restricted Patient", is_restricted=True
        )
        self.category = PatientCategory.objects.create(code="GENERAL", name="General")
        self.contact = PatientContact.objects.create(
            patient=self.patient, kind="mobile", value="9800000011", is_primary=True
        )
        self.identifier = add_identifier(
            self.patient, "national_id", "TEST-NATIONAL-IDENTIFIER-9071"
        )
        self.consent = Consent.objects.create(
            patient=self.patient,
            kind=Consent.Kind.TREATMENT_AND_DATA,
            text_version="v1",
            granted_at=timezone.now(),
            captured_by=self.user,
        )
        self.survivor = self.make_patient(4, "Survivor Patient")
        self.merged_patient = self.make_patient(
            5, "Merged Patient", status=Patient.Status.MERGED, merged_into=self.survivor
        )
        self.merge = PatientMerge.objects.create(
            survivor=self.survivor,
            merged_patient=self.merged_patient,
            requested_by=self.user,
            approved_by=User.objects.create_user(username="merge-approver"),
            reason="test merge reason that should not be shown",
            merged_at=timezone.now(),
            snapshot={"identifier": "snapshot-secret"},
        )
        foreign_survivor = self.make_patient(
            6, "Foreign Survivor", facility=self.other_facility, prefix="B02"
        )
        foreign_merged = self.make_patient(
            7, "Foreign Merged", facility=self.other_facility, prefix="B02",
            status=Patient.Status.MERGED, merged_into=foreign_survivor,
        )
        PatientMerge.objects.create(
            survivor=foreign_survivor,
            merged_patient=foreign_merged,
            requested_by=self.user,
            approved_by=self.merge.approved_by,
            reason="foreign merge reason",
            merged_at=timezone.now(),
            snapshot={"identifier": "foreign-snapshot-secret"},
        )
        restricted_merged = self.make_patient(
            8, "Restricted Merged", is_restricted=True, status=Patient.Status.MERGED,
            merged_into=self.survivor,
        )
        PatientMerge.objects.create(
            survivor=self.survivor,
            merged_patient=restricted_merged,
            requested_by=self.user,
            approved_by=self.merge.approved_by,
            reason="restricted merge reason",
            merged_at=timezone.now(),
            snapshot={"identifier": "restricted-snapshot-secret"},
        )
        self.grant_permissions(
            Patient,
            "view_patient",
            "add_patient",
            "change_patient",
            "delete_patient",
        )
        for model in (PatientCategory, PatientIdentifier, Consent, PatientMerge):
            self.grant_permissions(
                model,
                f"view_{model._meta.model_name}",
                f"add_{model._meta.model_name}",
                f"change_{model._meta.model_name}",
                f"delete_{model._meta.model_name}",
            )
        self.client.force_login(self.user)

    def make_patient(self, number, name, *, facility=None, prefix="A01", **extra):
        return Patient.objects.create(
            uhid=format_uhid(prefix, number),
            registered_facility=facility or self.facility,
            name=name,
            sex="M",
            dob=date(1990, 1, 1),
            **extra,
        )

    def grant_permissions(self, model, *codenames):
        content_type = ContentType.objects.get_for_model(model)
        permissions = Permission.objects.filter(
            content_type=content_type, codename__in=codenames
        )
        self.user.user_permissions.add(*permissions)

    @staticmethod
    def urls(model_name, pk):
        return {
            "list": reverse(f"admin:patients_{model_name}_changelist"),
            "add": reverse(f"admin:patients_{model_name}_add"),
            "change": reverse(f"admin:patients_{model_name}_change", args=[pk]),
            "delete": reverse(f"admin:patients_{model_name}_delete", args=[pk]),
        }

    def test_staff_without_application_or_model_permission_cannot_view_patients(self):
        staff_only = User.objects.create_user(
            username="staff-only", password="Pass#123", is_staff=True
        )
        self.client.force_login(staff_only)
        for model_name in (
            "patient",
            "patientcategory",
            "patientidentifier",
            "consent",
            "patientmerge",
        ):
            with self.subTest(model=model_name):
                response = self.client.get(
                    reverse(f"admin:patients_{model_name}_changelist")
                )
                self.assertEqual(response.status_code, 403)

        model_only = User.objects.create_user(
            username="model-only", password="Pass#123", is_staff=True
        )
        content_type = ContentType.objects.get_for_model(Patient)
        model_only.user_permissions.add(
            Permission.objects.get(content_type=content_type, codename="view_patient")
        )
        self.client.force_login(model_only)
        response = self.client.get(reverse("admin:patients_patient_changelist"))
        self.assertEqual(response.status_code, 403)

    def test_patient_list_and_direct_urls_follow_facility_and_restricted_policy(self):
        urls = self.urls("patient", self.patient.pk)
        listing = self.client.get(urls["list"])
        self.assertEqual(listing.status_code, 200)
        self.assertContains(listing, self.patient.uhid)
        self.assertNotContains(listing, self.foreign_patient.name)
        self.assertNotContains(listing, self.restricted_patient.name)

        foreign_detail = self.client.get(
            reverse("admin:patients_patient_change", args=[self.foreign_patient.pk])
        )
        restricted_detail = self.client.get(
            reverse("admin:patients_patient_change", args=[self.restricted_patient.pk])
        )
        wrong_facility = self.client.get(f"{urls['list']}?facility=B02")
        self.assertEqual(foreign_detail.status_code, 302)
        self.assertEqual(restricted_detail.status_code, 302)
        self.assertEqual(wrong_facility.status_code, 403)

        superuser = User.objects.create_superuser(
            username="patient-root", email="root@example.test", password="Pass#123"
        )
        self.client.force_login(superuser)
        # Superuser facility selection follows the API's default (first active
        # facility) unless an explicit facility header is supplied.
        superuser_list = self.client.get(urls["list"])
        self.assertEqual(superuser_list.status_code, 200)
        self.assertNotContains(superuser_list, self.restricted_patient.name)
        restricted_superuser_detail = self.client.get(
            reverse("admin:patients_patient_change", args=[self.restricted_patient.pk])
        )
        self.assertEqual(restricted_superuser_detail.status_code, 302)

    def test_patient_is_read_only_and_cannot_bypass_registration_or_delete(self):
        urls = self.urls("patient", self.patient.pk)
        listing = self.client.get(urls["list"])
        detail = self.client.get(urls["change"])
        add = self.client.post(
            urls["add"],
            {"uhid": "A01-0000009-0", "name": "Forged", "registered_facility": self.facility.pk},
        )
        edit = self.client.post(
            urls["change"],
            {"id": "00000000-0000-0000-0000-000000000001", "uhid": "FORGED", "_save": "Save"},
        )
        delete = self.client.post(urls["delete"], {"post": "yes"})
        bulk_delete = self.client.post(
            urls["list"],
            {"action": "delete_selected", "_selected_action": str(self.patient.pk)},
        )

        self.assertEqual(listing.status_code, 200)
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, str(self.patient.pk))
        self.assertContains(detail, self.patient.uhid)
        self.assertNotContains(detail, self.contact.value)
        self.assertNotContains(detail, self.identifier.value_last4)
        self.assertEqual(add.status_code, 403)
        self.assertEqual(edit.status_code, 403)
        self.assertEqual(delete.status_code, 403)
        self.assertNotContains(listing, "delete_selected")
        self.assertEqual(bulk_delete.status_code, 200)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.uhid, format_uhid("A01", 1))
        self.assertTrue(Patient.objects.filter(pk=self.patient.pk).exists())

    def test_identifier_list_and_detail_never_expose_encrypted_value_or_hash(self):
        urls = self.urls("patientidentifier", self.identifier.pk)
        listing = self.client.get(urls["list"])
        detail = self.client.get(urls["change"])

        self.assertEqual(listing.status_code, 200)
        self.assertEqual(detail.status_code, 200)
        for response in (listing, detail):
            self.assertNotContains(response, self.identifier.value_encrypted)
            self.assertNotContains(response, self.identifier.value_hash)
            self.assertNotContains(response, "TEST-NATIONAL-IDENTIFIER-9071")
            self.assertContains(response, self.identifier.value_last4)

        add = self.client.post(urls["add"], {})
        edit = self.client.post(
            urls["change"],
            {"value_encrypted": "forged", "value_hash": "0" * 64, "_save": "Save"},
        )
        delete = self.client.post(urls["delete"], {"post": "yes"})
        bulk_delete = self.client.post(
            urls["list"],
            {"action": "delete_selected", "_selected_action": str(self.identifier.pk)},
        )
        self.assertEqual(add.status_code, 403)
        self.assertEqual(edit.status_code, 403)
        self.assertEqual(delete.status_code, 403)
        self.assertNotContains(listing, "delete_selected")
        self.assertEqual(bulk_delete.status_code, 200)
        self.assertTrue(PatientIdentifier.objects.filter(pk=self.identifier.pk).exists())

    def test_consent_history_and_merge_records_are_read_only_and_scoped(self):
        consent_urls = self.urls("consent", self.consent.pk)
        consent_list = self.client.get(consent_urls["list"])
        consent_detail = self.client.get(consent_urls["change"])
        self.assertEqual(consent_list.status_code, 200)
        self.assertEqual(consent_detail.status_code, 200)
        self.assertEqual(self.client.post(consent_urls["add"], {}).status_code, 403)
        self.assertEqual(self.client.post(consent_urls["change"], {"_save": "Save"}).status_code, 403)
        self.assertEqual(self.client.post(consent_urls["delete"], {"post": "yes"}).status_code, 403)
        self.assertNotContains(consent_list, "delete_selected")
        consent_bulk = self.client.post(
            consent_urls["list"],
            {"action": "delete_selected", "_selected_action": str(self.consent.pk)},
        )
        self.assertEqual(consent_bulk.status_code, 200)
        self.assertTrue(Consent.objects.filter(pk=self.consent.pk).exists())

        merge_urls = self.urls("patientmerge", self.merge.pk)
        self.assertEqual(self.client.get(merge_urls["list"]).status_code, 403)
        RoleAssignment.objects.create(
            user=self.user, group=Group.objects.get(name="Hospital administrator"),
            facility=self.facility, valid_from=timezone.localdate(),
        )
        merge_list = self.client.get(merge_urls["list"])
        merge_detail = self.client.get(merge_urls["change"])
        self.assertEqual(merge_list.status_code, 200)
        self.assertEqual(merge_detail.status_code, 200)
        self.assertNotContains(merge_list, "Foreign Survivor")
        self.assertNotContains(merge_list, "Restricted Merged")
        self.assertNotContains(merge_detail, "test merge reason")
        self.assertNotContains(merge_detail, "snapshot-secret")
        self.assertEqual(self.client.post(merge_urls["add"], {}).status_code, 403)
        self.assertEqual(self.client.post(merge_urls["change"], {"_save": "Save"}).status_code, 403)
        self.assertEqual(self.client.post(merge_urls["delete"], {"post": "yes"}).status_code, 403)
        self.assertNotContains(merge_list, "delete_selected")
        merge_bulk = self.client.post(
            merge_urls["list"],
            {"action": "delete_selected", "_selected_action": str(self.merge.pk)},
        )
        self.assertEqual(merge_bulk.status_code, 200)
        self.assertTrue(PatientMerge.objects.filter(pk=self.merge.pk).exists())

    def test_patient_category_is_read_only(self):
        urls = self.urls("patientcategory", self.category.pk)
        self.assertEqual(self.client.get(urls["list"]).status_code, 200)
        self.assertEqual(self.client.get(urls["change"]).status_code, 200)
        self.assertEqual(self.client.post(urls["add"], {}).status_code, 403)
        self.assertEqual(self.client.post(urls["change"], {"_save": "Save"}).status_code, 403)
        self.assertEqual(self.client.post(urls["delete"], {"post": "yes"}).status_code, 403)
        listing = self.client.get(urls["list"])
        bulk = self.client.post(
            urls["list"],
            {"action": "delete_selected", "_selected_action": str(self.category.pk)},
        )
        self.assertNotContains(listing, "delete_selected")
        self.assertEqual(bulk.status_code, 200)
        self.assertTrue(PatientCategory.objects.filter(pk=self.category.pk).exists())

    def test_related_records_and_legacy_map_have_no_admin_selectors_or_routes(self):
        for model in (
            PatientContact,
            PatientAddress,
            PatientRelationship,
            PatientLegacyIdMap,
        ):
            with self.subTest(model=model.__name__):
                self.assertFalse(admin.site.is_registered(model))
        patient_admin = admin.site._registry[Patient]
        self.assertEqual(patient_admin.inlines, ())

        # The prior inline contained editable patient/contact/address/related
        # patient selectors; no registered admin route remains for these rows.
        self.assertFalse(admin.site.is_registered(PatientContact))
        self.assertFalse(admin.site.is_registered(PatientAddress))
        self.assertFalse(admin.site.is_registered(PatientRelationship))
        for model_name in ("patientcontact", "patientaddress", "patientrelationship", "patientlegacyidmap"):
            with self.subTest(admin_route=model_name):
                with self.assertRaises(NoReverseMatch):
                    reverse(f"admin:patients_{model_name}_changelist")
