from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.core import crypto
from apps.core.models import Facility, NumberSeries
from apps.core.services import next_number


class NumberSeriesTests(TestCase):
    def test_numbers_are_sequential(self):
        self.assertEqual([next_number("A01", "UHID") for _ in range(3)], [1, 2, 3])

    def test_series_are_independent(self):
        next_number("A01", "UHID")
        self.assertEqual(next_number("A01", "INV", "2083-84"), 1)
        self.assertEqual(next_number("B02", "UHID"), 1)

    def test_rollback_leaves_no_gap(self):
        next_number("A01", "UHID")
        try:
            with transaction.atomic():
                next_number("A01", "UHID")
                raise RuntimeError("registration failed")
        except RuntimeError:
            pass
        self.assertEqual(next_number("A01", "UHID"), 2)

    def test_duplicate_series_rejected(self):
        NumberSeries.objects.create(scope="A01", series_type="X")
        with self.assertRaises(IntegrityError), transaction.atomic():
            NumberSeries.objects.create(scope="A01", series_type="X")


class CryptoTests(TestCase):
    def test_round_trip_and_hash(self):
        token = crypto.encrypt("12-34-567")
        self.assertNotIn("12-34", token)
        self.assertEqual(crypto.decrypt(token), "12-34-567")
        self.assertEqual(crypto.lookup_hash("12-34-567"), crypto.lookup_hash("12-34-567"))
        self.assertEqual(crypto.lookup_hash("ab 12"), crypto.lookup_hash("AB12"))


class SeedTests(TestCase):
    def test_seed_is_repeatable(self):
        call_command("seed_initial")
        call_command("seed_initial")
        self.assertEqual(Facility.objects.filter(code="A01").count(), 1)
