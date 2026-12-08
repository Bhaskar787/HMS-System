from datetime import date

from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.core import crypto
from apps.core.models import Facility

from .models import Patient, PatientContact, PatientIdentifier
from .normalize import normalize_name
from .services import generate_uhid
from .uhid import format_uhid, is_valid_uhid, verhoeff_check_digit, verhoeff_is_valid


class VerhoeffTests(TestCase):
    def test_known_value(self):
        self.assertEqual(verhoeff_check_digit("236"), 3)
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


class UhidTests(TestCase):
    def test_format_and_validate(self):
        uhid = format_uhid("A01", 12345)
        self.assertRegex(uhid, r"^A01-0012345-\d$")
        self.assertTrue(is_valid_uhid(uhid))

    def test_rejects_bad_values(self):
        good = format_uhid("A01", 12345)
        bad_check = good[:-1] + str((int(good[-1]) + 1) % 10)
        for value in (bad_check, "A01-12345-6", "", None, "a01-0012345-6"):
            self.assertFalse(is_valid_uhid(value))

    def test_generate_uhid_is_sequential_and_valid(self):
        facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        first, second = generate_uhid(facility), generate_uhid(facility)
        self.assertTrue(first.startswith("A01-0000001-"))
        self.assertTrue(second.startswith("A01-0000002-"))
        self.assertTrue(is_valid_uhid(first) and is_valid_uhid(second))


class NormalizeTests(TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_name("  Dr. RAM   Bahadur-Thapa "), "ram bahadur thapa")


class PatientModelTests(TestCase):
    def setUp(self):
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")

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

    def test_save_normalizes_name(self):
        self.assertEqual(self.make(name="Mr. RAM  Thapa").name_normalized, "ram thapa")

    def test_merged_requires_merged_into(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(status="merged")

    def test_merged_into_requires_merged_status(self):
        survivor = self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(merged_into=survivor)
        merged = self.make(status="merged", merged_into=survivor)
        self.assertEqual(merged.merged_into, survivor)

    def test_one_primary_contact_per_kind(self):
        p = self.make()
        PatientContact.objects.create(patient=p, kind="mobile", value="9800000001", is_primary=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientContact.objects.create(patient=p, kind="mobile", value="9800000002", is_primary=True)
        PatientContact.objects.create(patient=p, kind="mobile", value="9800000002")

    def test_active_identifier_is_unique_but_inactive_can_repeat(self):
        a, b = self.make(), self.make(name="Sita Thapa", sex="F")
        value = "12-34-567"

        def make_id(patient, active):
            return PatientIdentifier.objects.create(
                patient=patient, kind="citizenship", value_encrypted=crypto.encrypt(value),
                value_hash=crypto.lookup_hash(value), value_last4=value[-4:], is_active=active,
            )

        first = make_id(a, True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_id(b, True)
        first.is_active = False
        first.save()
        make_id(b, True)
