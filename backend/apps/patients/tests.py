from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import DatabaseError, IntegrityError, connections, transaction
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core import crypto
from apps.core.audit_context import acting_as
from apps.core.errors import AppendOnlyError, NumberingError
from apps.core.models import District, Facility, FacilityModule, NumberSeries, Province, SecurityAuditEvent
from apps.identity.models import RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac

from .admin import PatientAdmin, PatientIdentifierAdmin
from .models import (
    Consent,
    Patient,
    PatientCategory,
    PatientContact,
    PatientIdentifier,
    PatientLegacyIdMap,
    PatientMerge,
    PatientRelationship,
)
from .normalize import normalize_contact, normalize_name
from .services import DuplicateIdentifierError, DuplicatePatientError, add_identifier, generate_uhid, register_patient
from .uhid import format_uhid, is_valid_uhid, validate_uhid, verhoeff_check_digit, verhoeff_is_valid

User = get_user_model()


class VerhoeffTests(TestCase):
    def test_known_values(self):
        self.assertEqual(verhoeff_check_digit("236"), 3)
        self.assertEqual(verhoeff_check_digit("12345"), 1)
        self.assertTrue(verhoeff_is_valid("2363"))

    def test_catches_every_single_digit_error_and_adjacent_swap(self):
        for n in (1, 12345, 9999999, 1234567, 7000001):
            digits = f"{n:07d}"
            full = digits + str(verhoeff_check_digit(digits))
            for i in range(len(full)):
                for d in "0123456789":
                    if d != full[i]:
                        self.assertFalse(verhoeff_is_valid(full[:i] + d + full[i + 1:]))
            for i in range(len(full) - 1):
                if full[i] != full[i + 1]:
                    swapped = full[:i] + full[i + 1] + full[i] + full[i + 2:]
                    self.assertFalse(verhoeff_is_valid(swapped))

    def test_non_ascii_digits_are_refused(self):
        with self.assertRaises(ValueError):
            verhoeff_check_digit("००१२३४५")
        with self.assertRaises(ValueError):
            verhoeff_is_valid("")


class UhidTests(TestCase):
    def test_format_and_validate(self):
        uhid = format_uhid("A01", 12345)
        self.assertRegex(uhid, r"^A01-0012345-\d$")
        self.assertTrue(is_valid_uhid(uhid))

    def test_rejects_bad_values(self):
        good = format_uhid("A01", 12345)
        bad_check = good[:-1] + str((int(good[-1]) + 1) % 10)
        for value in (bad_check, "A01-12345-6", "", None, 123, "a01-0012345-6"):
            self.assertFalse(is_valid_uhid(value), value)

    def test_rejects_trailing_newline_and_devanagari_digits(self):
        good = format_uhid("A01", 12345)
        self.assertFalse(is_valid_uhid(good + "\n"))
        self.assertFalse(is_valid_uhid(good.replace("0012345", "००१२३४५")))

    def test_format_refuses_bad_prefix_and_number(self):
        for prefix in ("HMS1", "a01", "", "A1"):
            with self.assertRaises(ValueError, msg=prefix):
                format_uhid(prefix, 1)
        with self.assertRaises(ValueError):
            format_uhid("A01", 0)
        with self.assertRaises(ValueError):
            format_uhid("A01", 10_000_000)

    def test_field_validator(self):
        validate_uhid(format_uhid("A01", 7))
        with self.assertRaises(ValidationError):
            validate_uhid("A01-0000007-0" if not is_valid_uhid("A01-0000007-0") else "bad")

    def test_generate_uhid_is_sequential_and_valid(self):
        facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        first, second = generate_uhid(facility), generate_uhid(facility)
        self.assertTrue(first.startswith("A01-0000001-"))
        self.assertTrue(second.startswith("A01-0000002-"))
        self.assertTrue(is_valid_uhid(first) and is_valid_uhid(second))


class GenerateUhidTransactionTests(TransactionTestCase):
    def test_refuses_to_run_outside_a_transaction(self):
        facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        with self.assertRaises(NumberingError):
            generate_uhid(facility)

    def test_failed_registration_burns_no_number(self):
        facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        try:
            with transaction.atomic():
                generate_uhid(facility)
                raise RuntimeError("registration failed")
        except RuntimeError:
            pass
        with transaction.atomic():
            self.assertTrue(generate_uhid(facility).startswith("A01-0000001-"))

    def test_concurrent_same_patient_registration_creates_one_record_and_one_uhid(self):
        facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        user = User.objects.create_user(username="registrar", password="x")
        barrier = Barrier(2)

        def register():
            connections.close_all()
            barrier.wait(timeout=10)
            try:
                patient = register_patient(
                    facility=Facility.objects.get(pk=facility.pk),
                    data={"name": "Concurrent Patient", "sex": Patient.Sex.FEMALE, "dob": date(1990, 1, 1)},
                    registered_by=user,
                )
                return ("created", patient.uhid)
            except DuplicatePatientError:
                return ("duplicate", None)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [future.result(timeout=30) for future in [pool.submit(register), pool.submit(register)]]

        self.assertCountEqual([result[0] for result in results], ["created", "duplicate"])
        self.assertEqual(Patient.objects.count(), 1)
        self.assertEqual(NumberSeries.objects.get(scope="A01", series_type="UHID").current_value, 1)


class NormalizeTests(TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_name("  Dr. RAM   Bahadur-Thapa "), "ram bahadur thapa")

    def test_devanagari_names_stay_intact(self):
        self.assertEqual(normalize_name("राम बहादुर थापा"), "राम बहादुर थापा")
        self.assertEqual(normalize_name("श्री राम-बहादुर"), "श्री राम बहादुर")

    def test_title_only_name_is_empty(self):
        self.assertEqual(normalize_name("Dr."), "")
        self.assertEqual(normalize_name(""), "")
        self.assertEqual(normalize_name(None), "")

    def test_phone_variants_reduce_to_one_number(self):
        for value in ("9800000001", "+977 98-00000001", "+977-9800000001", "00977 9800000001",
                      "९८०००००००१", "98 0000 0001"):
            self.assertEqual(normalize_contact("mobile", value), "9800000001", value)

    def test_national_mobile_starting_977_is_not_stripped(self):
        self.assertEqual(normalize_contact("mobile", "9770000001"), "9770000001")

    def test_landline_and_email(self):
        self.assertEqual(normalize_contact("landline", "01-4123456"), "14123456")
        self.assertEqual(normalize_contact("email", "  Ram@Example.COM "), "ram@example.com")


class PatientBase(TestCase):
    def setUp(self):
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.user_a = User.objects.create_user(username="reg1", password="x")
        self.user_b = User.objects.create_user(username="sup1", password="x")

    def make(self, **kw):
        defaults = dict(
            uhid=generate_uhid(self.facility),
            registered_facility=self.facility,
            name="Ram Bahadur Thapa",
            sex="M",
            dob=date(1980, 5, 1),
        )
        defaults.update(kw)
        return Patient.objects.create(**defaults)


class PatientModelTests(PatientBase):
    def test_patient_foreign_keys_remain_initially_deferred(self):
        with connections["default"].cursor() as cursor:
            cursor.execute(
                "SELECT c.conrelid::regclass::text, c.condeferrable, c.condeferred "
                "FROM pg_constraint c "
                "WHERE c.contype = 'f' "
                "AND c.confrelid = 'patients_patient'::regclass"
            )
            foreign_key_settings = cursor.fetchall()

        # Exactly the foreign keys the models declare: none missing, none unexpected.
        declared = sorted(
            relation.related_model._meta.db_table
            for relation in Patient._meta.get_fields(include_hidden=True)
            if (relation.one_to_many or relation.one_to_one) and relation.auto_created and not relation.concrete
        )
        self.assertEqual(sorted(table for table, _, _ in foreign_key_settings), declared)
        self.assertGreaterEqual(len(declared), 22)
        self.assertIn(("emr_encounter", True, True), foreign_key_settings)
        self.assertIn(("laboratory_laborder", True, True), foreign_key_settings)
        self.assertTrue(all(deferrable and deferred for _, deferrable, deferred in foreign_key_settings))

    def test_primary_key_is_generated_uuid_and_has_rollback_crosswalk(self):
        patient = self.make()
        self.assertIsInstance(patient.pk, UUID)
        mapping = PatientLegacyIdMap.objects.get(patient=patient)
        self.assertGreater(mapping.legacy_id, 0)

    def test_new_patients_receive_distinct_uuid_primary_keys(self):
        first = self.make()
        second = self.make()
        self.assertNotEqual(first.pk, second.pk)
        self.assertIsInstance(second.pk, UUID)

    def test_primary_key_cannot_be_changed_through_model_or_queryset_updates(self):
        patient = self.make()
        original_id = patient.pk
        patient.pk = uuid4()
        with self.assertRaises(ValidationError):
            patient.save()
        self.assertTrue(Patient.objects.filter(pk=original_id).exists())
        with self.assertRaises(ValueError):
            Patient.objects.filter(pk=original_id).update(id=uuid4())
        loaded = Patient.objects.get(pk=original_id)
        loaded.pk = uuid4()
        with self.assertRaises(ValueError):
            Patient.objects.bulk_update([loaded], ["id"])
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connections["default"].cursor() as cursor:
                cursor.execute(
                    "UPDATE patients_patient SET id = %s WHERE id = %s",
                    [uuid4(), original_id],
                )

    def test_save_normalizes_name(self):
        self.assertEqual(self.make(name="Mr. RAM  Thapa").name_normalized, "ram thapa")

    def test_blank_uhid_is_rejected_by_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Patient.objects.create(registered_facility=self.facility, name="X", sex="M", dob=date(1990, 1, 1))

    def test_malformed_uhid_fails_validation(self):
        p = Patient(uhid="A01-0000001-0", registered_facility=self.facility, name="X", sex="M", dob=date(1990, 1, 1))
        with self.assertRaises(ValidationError) as ctx:
            p.full_clean()
        self.assertIn("uhid", ctx.exception.message_dict)

    def test_future_dob_rejected(self):
        p = Patient(uhid=generate_uhid(self.facility), registered_facility=self.facility,
                    name="X", sex="M", dob=timezone.localdate() + timedelta(days=1))
        with self.assertRaises(ValidationError) as ctx:
            p.clean()
        self.assertIn("dob", ctx.exception.message_dict)

    def test_unknown_emergency_patient_needs_no_dob(self):
        p = self.make(name="Unknown male", status="unknown", dob=None, sex="M")
        self.assertIsNone(p.dob)
        p.clean()

    def test_active_patient_needs_dob(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(dob=None)
        p = Patient(uhid="x", registered_facility=self.facility, name="X", sex="M", dob=None)
        with self.assertRaises(ValidationError):
            p.clean()

    def test_title_only_name_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(name="Dr.")
        with self.assertRaises(ValidationError):
            Patient(name="Dr.", dob=date(1990, 1, 1)).clean()

    def test_bulk_create_still_normalizes_and_checks_names(self):
        uhid = generate_uhid(self.facility)
        Patient.objects.bulk_create(
            [Patient(uhid=uhid, registered_facility=self.facility, name="Dr. Bulk Name", sex="F", dob=date(1990, 1, 1))]
        )
        self.assertEqual(Patient.objects.get(uhid=uhid).name_normalized, "bulk name")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Patient.objects.bulk_create(
                [Patient(uhid=generate_uhid(self.facility), registered_facility=self.facility,
                         name="Mr.", sex="F", dob=date(1990, 1, 1))]
            )

    def test_bulk_update_keeps_normalized_name_in_step(self):
        p = self.make()
        p.name = "Sita Devi Rai"
        Patient.objects.bulk_update([p], ["name"])
        p.refresh_from_db()
        self.assertEqual(p.name_normalized, "sita devi rai")

    def test_queryset_update_of_name_is_refused(self):
        p = self.make()
        with self.assertRaises(ValueError):
            Patient.objects.filter(pk=p.pk).update(name="Other")
        Patient.objects.filter(pk=p.pk).update(sex="F")

    def test_merged_requires_merged_into(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(status="merged")

    def test_merged_into_requires_merged_status(self):
        survivor = self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(merged_into=survivor)
        merged = self.make(status="merged", merged_into=survivor)
        self.assertEqual(merged.merged_into, survivor)

    def test_cannot_merge_into_self(self):
        p = self.make()
        p.status, p.merged_into = "merged", p
        with self.assertRaises(ValidationError):
            p.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Patient.objects.filter(pk=p.pk).update(status="merged", merged_into=p)

    def test_cannot_merge_into_a_merged_record_so_no_chains_or_loops(self):
        a, b, c = self.make(), self.make(), self.make()
        a.status, a.merged_into = "merged", b
        a.save()
        b.status, b.merged_into = "merged", a
        with self.assertRaises(ValidationError):
            b.save()
        c.status, c.merged_into = "merged", a
        with self.assertRaises(ValidationError):
            c.save()

    def test_audit_columns_filled_for_acting_user(self):
        with acting_as(self.user_a):
            p = self.make()
        self.assertEqual(p.created_by_id, self.user_a.id)

    def test_admin_cannot_add_patients(self):
        request = RequestFactory().get("/")
        request.user = User.objects.create_superuser("root", "r@x.io", "x")
        self.assertFalse(PatientAdmin(Patient, admin.site).has_add_permission(request))
        self.assertFalse(PatientIdentifierAdmin(PatientIdentifier, admin.site).has_add_permission(request))


class ContactTests(PatientBase):
    def test_one_primary_per_kind_and_owner(self):
        p = self.make()
        PatientContact.objects.create(patient=p, kind="mobile", value="9800000001", is_primary=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientContact.objects.create(patient=p, kind="mobile", value="9800000002", is_primary=True)
        PatientContact.objects.create(patient=p, kind="mobile", value="9800000002")

    def test_guardian_can_have_their_own_primary_mobile(self):
        p = self.make()
        PatientContact.objects.create(patient=p, kind="mobile", value="9800000001", is_primary=True)
        PatientContact.objects.create(patient=p, kind="mobile", value="9811111111", belongs_to="guardian", is_primary=True)

    def test_same_phone_written_differently_has_one_normalized_value(self):
        a, b = self.make(), self.make(name="Sita Thapa", sex="F")
        c1 = PatientContact.objects.create(patient=a, kind="mobile", value="9800000001")
        c2 = PatientContact.objects.create(patient=b, kind="mobile", value="+977 98-00000001")
        self.assertEqual(c1.value_normalized, c2.value_normalized)
        found = PatientContact.objects.filter(kind="mobile", value_normalized="9800000001")
        self.assertEqual(found.count(), 2)

    def test_update_fields_keeps_normalized_value_in_step(self):
        c = PatientContact.objects.create(patient=self.make(), kind="mobile", value="9800000001")
        c.value = "9811111111"
        c.save(update_fields=["value"])
        c.refresh_from_db()
        self.assertEqual(c.value_normalized, "9811111111")

    def test_clean_validates_numbers_and_email(self):
        p = self.make()
        PatientContact(patient=p, kind="mobile", value="9800000001").clean()
        PatientContact(patient=p, kind="email", value="ram@example.com").clean()
        for kind, value in (("mobile", "12"), ("mobile", "abc"), ("email", "not-an-email")):
            with self.assertRaises(ValidationError, msg=value):
                PatientContact(patient=p, kind=kind, value=value).clean()

    def test_unusable_value_rejected_by_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientContact.objects.create(patient=self.make(), kind="mobile", value="---")


class IdentifierTests(PatientBase):
    def test_add_identifier_encrypts_hashes_and_keeps_last4(self):
        p = self.make()
        ident = add_identifier(p, "citizenship", "12-34-567")
        self.assertNotIn("12-34", ident.value_encrypted)
        self.assertEqual(crypto.decrypt(ident.value_encrypted), "12-34-567")
        self.assertEqual(ident.value_last4, "4567")
        self.assertEqual(ident.value_hash, crypto.lookup_hash("1234567"))

    def test_duplicate_found_however_the_number_is_written(self):
        a, b = self.make(), self.make(name="Sita Thapa", sex="F")
        add_identifier(a, "citizenship", "12-34-567")
        for variant in ("1234567", "12 34 567", "१२-३४-५६७"):
            with self.assertRaises(DuplicateIdentifierError, msg=variant) as ctx:
                add_identifier(b, "citizenship", variant)
            self.assertEqual(ctx.exception.patient, a)

    def test_same_number_from_different_issuers_is_allowed(self):
        a, b = self.make(), self.make(name="Sita Thapa", sex="F")
        add_identifier(a, "corporate", "1001", issuer="Acme Ltd")
        add_identifier(b, "corporate", "1001", issuer="Beta Pvt")
        with self.assertRaises(DuplicateIdentifierError):
            add_identifier(b, "corporate", "1001", issuer="Acme Ltd")

    def test_same_number_of_a_different_kind_is_allowed(self):
        a, b = self.make(), self.make(name="Sita Thapa", sex="F")
        add_identifier(a, "citizenship", "1234567")
        add_identifier(b, "passport", "1234567")

    def test_inactive_identifier_can_be_reused(self):
        a, b = self.make(), self.make(name="Sita Thapa", sex="F")
        first = add_identifier(a, "citizenship", "12-34-567")
        first.is_active = False
        first.save()
        add_identifier(b, "citizenship", "12-34-567")

    def test_empty_value_rejected(self):
        with self.assertRaises(ValueError):
            add_identifier(self.make(), "citizenship", " - ")


class ConsentTests(PatientBase):
    def grant(self, patient, **kw):
        defaults = dict(patient=patient, kind="treatment_and_data", text_version="v1", granted_at=timezone.now())
        defaults.update(kw)
        return Consent.objects.create(**defaults)

    def test_only_one_active_consent_per_kind(self):
        p = self.make()
        self.grant(p)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.grant(p, text_version="v2")

    def test_withdraw_then_grant_again_keeps_history(self):
        p = self.make()
        first = self.grant(p)
        first.withdraw()
        self.grant(p, text_version="v2")
        self.assertEqual(Consent.objects.filter(patient=p).count(), 2)
        first.refresh_from_db()
        self.assertIsNotNone(first.withdrawn_at)

    def test_rows_cannot_be_deleted(self):
        c = self.grant(self.make())
        with self.assertRaises(AppendOnlyError):
            c.delete()
        with self.assertRaises(AppendOnlyError):
            Consent.objects.filter(pk=c.pk).delete()
        self.assertTrue(Consent.objects.filter(pk=c.pk).exists())

    def test_content_cannot_be_changed(self):
        c = self.grant(self.make())
        c.text_version = "v-tampered"
        with self.assertRaises(AppendOnlyError):
            c.save()

    def test_withdrawal_cannot_precede_grant(self):
        c = self.grant(self.make())
        with self.assertRaises(IntegrityError), transaction.atomic():
            c.withdraw(when=c.granted_at - timedelta(days=1))


class RelationshipAndMergeRecordTests(PatientBase):
    def test_relationship_cannot_point_to_self(self):
        p = self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientRelationship.objects.create(patient=p, name="Self", relation="self", related_patient=p)
        other = self.make(name="Sita Thapa", sex="F")
        PatientRelationship.objects.create(patient=p, name="Sita", relation="spouse", related_patient=other)

    def merge_record(self, survivor, merged, requested_by, approved_by, **kw):
        return PatientMerge.objects.create(
            survivor=survivor, merged_patient=merged, requested_by=requested_by,
            approved_by=approved_by, reason="duplicate", merged_at=timezone.now(), **kw,
        )

    def test_approver_must_differ_from_requester(self):
        a, b = self.make(), self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.merge_record(a, b, self.user_a, self.user_a)
        self.merge_record(a, b, self.user_a, self.user_b)

    def test_survivor_must_differ_from_merged(self):
        a = self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.merge_record(a, a, self.user_a, self.user_b)

    def test_one_active_merge_per_patient(self):
        a, b, c = self.make(), self.make(), self.make()
        first = self.merge_record(a, b, self.user_a, self.user_b)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.merge_record(c, b, self.user_a, self.user_b)
        first.unmerged_at = timezone.now()
        with self.assertRaises(AppendOnlyError):
            first.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.merge_record(c, b, self.user_a, self.user_b)


class SeedPatientsTests(TestCase):
    def test_seed_is_repeatable(self):
        call_command("seed_patients")
        call_command("seed_patients")
        self.assertEqual(PatientCategory.objects.count(), 5)


class PatientRegistrationApiTests(APITestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.front_office = User.objects.create_user(username="front", password="LocalDemo!2026")
        StaffProfile.objects.create(
            staff_code="FRONT-1", full_name="Front Office", user=self.front_office, facility=self.facility
        )
        RoleAssignment.objects.create(
            user=self.front_office,
            group=Group.objects.get(name="Front office"),
            facility=self.facility,
            valid_from=timezone.localdate(),
        )
        self.doctor = User.objects.create_user(username="doctor", password="LocalDemo!2026")
        StaffProfile.objects.create(
            staff_code="DOCTOR-1", full_name="Doctor", user=self.doctor, facility=self.facility
        )
        RoleAssignment.objects.create(
            user=self.doctor,
            group=Group.objects.get(name="Doctor"),
            facility=self.facility,
            valid_from=timezone.localdate(),
        )
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)

    def payload(self, **extra):
        data = {
            "name": "Sita Example Rai",
            "sex": "F",
            "dob": "1990-02-03",
            "contacts": [{"kind": "mobile", "value": "9800000001", "is_primary": True}],
            "relationships": [{"name": "Ram Rai", "phone": "9800000002", "relation": "spouse"}],
            "consents": [{"kind": "treatment_and_data", "text_version": "1.0"}],
        }
        data.update(extra)
        return data

    def test_front_office_can_register_and_related_records_are_saved(self):
        self.client.force_authenticate(self.front_office)
        response = self.client.post("/api/v1/patients/", self.payload(), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        patient = Patient.objects.get(uhid=response.data["uhid"])
        self.assertTrue(is_valid_uhid(patient.uhid))
        self.assertEqual(patient.contacts.count(), 1)
        self.assertEqual(patient.relationships.count(), 1)
        self.assertEqual(patient.consents.count(), 1)
        self.assertTrue(SecurityAuditEvent.objects.filter(
            action="patient.registered", actor=self.front_office, resource_id=str(patient.pk)
        ).exists())

    def test_doctor_without_registration_write_is_forbidden(self):
        self.client.force_authenticate(self.doctor)
        response = self.client.post("/api/v1/patients/", self.payload(), format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Patient.objects.count(), 0)

    def test_disabled_registration_module_is_forbidden_at_api(self):
        self.client.force_authenticate(self.front_office)
        FacilityModule.objects.filter(facility=self.facility, module_id="registration").update(is_enabled=False)
        response = self.client.post("/api/v1/patients/", self.payload(), format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Patient.objects.count(), 0)

    def test_exact_duplicate_returns_conflict_without_creating_another_record(self):
        self.client.force_authenticate(self.front_office)
        first = self.client.post("/api/v1/patients/", self.payload(), format="json")
        second = self.client.post("/api/v1/patients/", self.payload(name="Dr. Sita Example Rai"), format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 409, second.data)
        self.assertEqual(Patient.objects.count(), 1)

    def test_failure_after_patient_creation_rolls_back_patient_and_number(self):
        from unittest.mock import patch

        from .serializers import PatientRegistrationSerializer

        payload = PatientRegistrationSerializer(data=self.payload(identifiers=[{
            "kind": "national_id", "value": "1234567890",
        }]))
        self.assertTrue(payload.is_valid(), payload.errors)
        with patch("apps.patients.services.add_identifier", side_effect=RuntimeError("simulated failure")):
            with self.assertRaises(RuntimeError):
                register_patient(
                    facility=self.facility,
                    data=dict(payload.validated_data),
                    registered_by=self.front_office,
                )
        self.assertEqual(Patient.objects.count(), 0)
        self.assertFalse(NumberSeries.objects.filter(scope=self.facility.group_code, series_type="UHID").exists())

    def test_invalid_address_and_relationship_roll_back_registration(self):
        province_a = Province.objects.create(name="Province A")
        province_b = Province.objects.create(name="Province B")
        district = District.objects.create(province=province_a, name="District A")
        self.client.force_authenticate(self.front_office)
        bad_address = self.client.post(
            "/api/v1/patients/",
            self.payload(addresses=[{
                "province": province_b.pk,
                "district": district.pk,
                "street": "Ward road",
            }]),
            format="json",
        )
        self.assertEqual(bad_address.status_code, 400)
        self.assertEqual(Patient.objects.count(), 0)

        bad_relationship = self.client.post(
            "/api/v1/patients/",
            self.payload(relationships=[{
                "name": "Unknown relative", "relation": "sibling", "related_uhid": "A01-0000000-0",
            }]),
            format="json",
        )
        self.assertEqual(bad_relationship.status_code, 400)
        self.assertEqual(Patient.objects.count(), 0)
        self.assertFalse(NumberSeries.objects.filter(scope=self.facility.group_code, series_type="UHID").exists())

    def test_duplicate_identifier_returns_conflict_and_rolls_back_second_patient(self):
        self.client.force_authenticate(self.front_office)
        identifier = [{"kind": "national_id", "value": "1234567890"}]
        first = self.client.post("/api/v1/patients/", self.payload(identifiers=identifier), format="json")
        second = self.client.post(
            "/api/v1/patients/",
            self.payload(name="Hari Example Rai", identifiers=identifier, consents=[]),
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 409, second.data)
        self.assertEqual(Patient.objects.count(), 1)
        self.assertEqual(PatientIdentifier.objects.count(), 1)

    def test_invalid_identifier_value_is_rejected_before_creation(self):
        self.client.force_authenticate(self.front_office)
        response = self.client.post(
            "/api/v1/patients/",
            self.payload(identifiers=[{"kind": "national_id", "value": "   "}]),
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Patient.objects.count(), 0)

    def test_multiple_contacts_and_addresses_are_saved_and_consent_is_optional(self):
        self.client.force_authenticate(self.front_office)
        response = self.client.post(
            "/api/v1/patients/",
            self.payload(
                contacts=[
                    {"kind": "mobile", "value": "9800000001", "is_primary": True},
                    {"kind": "email", "value": "sita@example.test"},
                ],
                addresses=[
                    {"kind": "permanent", "street": "Main road"},
                    {"kind": "temporary", "street": "Market road", "is_current": False},
                ],
                relationships=[],
                consents=[],
            ),
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        patient = Patient.objects.get(pk=response.data["id"])
        self.assertEqual(patient.contacts.count(), 2)
        self.assertEqual(patient.addresses.count(), 2)
        self.assertEqual(patient.consents.count(), 0)

    def test_registered_family_relationship_links_to_existing_patient(self):
        self.client.force_authenticate(self.front_office)
        existing = self.client.post("/api/v1/patients/", self.payload(), format="json")
        linked = self.client.post(
            "/api/v1/patients/",
            self.payload(
                name="Hari Example Rai",
                relationships=[{
                    "name": "Sita Example Rai", "relation": "sibling", "related_uhid": existing.data["uhid"],
                }],
                consents=[],
            ),
            format="json",
        )
        self.assertEqual(existing.status_code, 201, existing.data)
        self.assertEqual(linked.status_code, 201, linked.data)
        relationship = Patient.objects.get(pk=linked.data["id"]).relationships.get()
        self.assertEqual(str(relationship.related_patient_id), existing.data["id"])

    def test_invalid_consent_kind_is_rejected(self):
        self.client.force_authenticate(self.front_office)
        response = self.client.post(
            "/api/v1/patients/",
            self.payload(consents=[{"kind": "unsupported", "text_version": "1.0"}]),
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Patient.objects.count(), 0)

    def test_real_login_token_can_register_at_selected_facility(self):
        self.client.force_authenticate(None)
        self.front_office.set_password("FrontOffice!2026")
        self.front_office.save(update_fields=["password"])
        login = self.client.post("/api/v1/auth/login/", {
            "username": self.front_office.username,
            "password": "FrontOffice!2026",
        }, format="json")
        self.assertEqual(login.status_code, 200, login.data)
        response = self.client.post(
            "/api/v1/patients/",
            self.payload(),
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {login.data['access']}",
            HTTP_X_FACILITY_CODE=self.facility.code,
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["registered_facility"], self.facility.code)
