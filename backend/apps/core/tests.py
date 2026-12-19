import threading
from unittest import skipUnless

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from cryptography.fernet import Fernet

from apps.core import crypto
from apps.core.admin import NumberSeriesAdmin
from apps.core.audit_context import acting_as, get_current_user_id
from apps.core.checks import check_field_keys
from apps.core.errors import NumberingError
from apps.core.middleware import AuditUserMiddleware
from apps.core.models import (
    AuditedModel,
    Facility,
    FacilityModule,
    NumberSeries,
    SecurityAuditEvent,
    TimeStampedModel,
)
from apps.core.services import next_number
from apps.core.text import alnum_key, ascii_digits

User = get_user_model()


class TimeStampedModelTests(TestCase):
    def test_shared_timestamp_model_is_abstract(self):
        self.assertTrue(TimeStampedModel._meta.abstract)
        self.assertTrue(TimeStampedModel._meta.get_field("created_at").auto_now_add)
        self.assertTrue(TimeStampedModel._meta.get_field("updated_at").auto_now)
        self.assertTrue(issubclass(AuditedModel, TimeStampedModel))


class SecurityAuditEventTests(TestCase):
    def test_event_is_immutable_through_instance_and_queryset_apis(self):
        event = SecurityAuditEvent.objects.create(
            action="module.toggled", result=SecurityAuditEvent.Result.SUCCESS,
            resource_type="module", resource_id="billing", metadata={"before": True, "after": False},
        )
        with self.assertRaises(ValueError):
            event.save()
        with self.assertRaises(ValueError):
            event.delete()
        with self.assertRaises(ValueError):
            SecurityAuditEvent.objects.filter(pk=event.pk).update(action="rewritten")
        with self.assertRaises(ValueError):
            SecurityAuditEvent.objects.filter(pk=event.pk).delete()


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

    def test_bad_fiscal_year_rejected_by_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            NumberSeries.objects.create(scope="A01", series_type="INV", fiscal_year="83/84")

    def test_blank_scope_rejected(self):
        with self.assertRaises(NumberingError):
            next_number("", "UHID")


class NumberingNeedsTransactionTests(TransactionTestCase):
    def test_outside_a_transaction_raises_and_burns_nothing(self):
        with self.assertRaises(NumberingError):
            next_number("A01", "UHID")
        self.assertFalse(NumberSeries.objects.exists())


@skipUnless(connection.vendor == "postgresql", "row-lock behaviour needs PostgreSQL")
class NumberingConcurrencyTests(TransactionTestCase):
    def _run(self, workers, per_worker, scope="A01"):
        issued, errors, lock = [], [], threading.Lock()

        def work():
            try:
                for _ in range(per_worker):
                    with transaction.atomic():
                        value = next_number(scope, "UHID")
                    with lock:
                        issued.append(value)
            except Exception as exc:  # noqa: BLE001 - reported by the assertion
                with lock:
                    errors.append(repr(exc))
            finally:
                connection.close()

        threads = [threading.Thread(target=work) for _ in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return issued, errors

    def test_parallel_requests_get_unique_gap_free_numbers(self):
        issued, errors = self._run(workers=8, per_worker=15)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(issued), list(range(1, 8 * 15 + 1)))

    def test_first_ever_use_of_a_series_is_race_safe(self):
        issued, errors = self._run(workers=10, per_worker=1, scope="Z99")
        self.assertEqual(errors, [])
        self.assertEqual(sorted(issued), list(range(1, 11)))


class TextHelperTests(TestCase):
    def test_ascii_digits_converts_devanagari(self):
        self.assertEqual(ascii_digits("९८००-०००००१"), "9800000001")

    def test_alnum_key(self):
        self.assertEqual(alnum_key("12-34 ab/567"), "1234AB567")
        self.assertEqual(alnum_key("१२-३४-५६७"), "1234567")


class CryptoTests(TestCase):
    def test_round_trip(self):
        token = crypto.encrypt("12-34-567")
        self.assertNotIn("12-34", token)
        self.assertEqual(crypto.decrypt(token), "12-34-567")

    def test_hash_ignores_punctuation_spacing_case_and_devanagari_digits(self):
        h = crypto.lookup_hash("12-34-567")
        for variant in ("1234567", "12 34 567", "12/34/567", "१२-३४-५६७"):
            self.assertEqual(crypto.lookup_hash(variant), h, variant)
        self.assertEqual(crypto.lookup_hash("ab 12"), crypto.lookup_hash("AB12"))
        self.assertNotEqual(crypto.lookup_hash("12-34-568"), h)

    def test_hash_depends_on_its_own_key_not_the_encryption_key(self):
        before = crypto.lookup_hash("12-34-567")
        with override_settings(FIELD_HASH_KEY="a-different-hash-key-of-sufficient-length"):
            self.assertNotEqual(crypto.lookup_hash("12-34-567"), before)
        with override_settings(FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode()):
            self.assertEqual(crypto.lookup_hash("12-34-567"), before)

    def test_key_rotation_keeps_old_data_readable(self):
        old_key = Fernet.generate_key().decode()
        new_key = Fernet.generate_key().decode()
        with override_settings(FIELD_ENCRYPTION_KEY=old_key):
            old_token = crypto.encrypt("secret-1")
        with override_settings(FIELD_ENCRYPTION_KEY=f"{new_key},{old_key}"):
            self.assertEqual(crypto.decrypt(old_token), "secret-1")
            new_token = crypto.encrypt("secret-2")
        with override_settings(FIELD_ENCRYPTION_KEY=new_key):  # old key retired
            self.assertEqual(crypto.decrypt(new_token), "secret-2")


class KeyCheckTests(TestCase):
    def test_valid_settings_pass(self):
        self.assertEqual(check_field_keys(), [])

    def test_invalid_encryption_key(self):
        with override_settings(FIELD_ENCRYPTION_KEY="not-a-key"):
            self.assertEqual([e.id for e in check_field_keys()], ["core.E001"])

    def test_short_hash_key(self):
        with override_settings(FIELD_HASH_KEY="short"):
            self.assertEqual([e.id for e in check_field_keys()], ["core.E002"])

    def test_hash_key_must_differ_from_encryption_key(self):
        key = Fernet.generate_key().decode()
        with override_settings(FIELD_ENCRYPTION_KEY=key, FIELD_HASH_KEY=key):
            self.assertEqual([e.id for e in check_field_keys()], ["core.E003"])


class FacilityTests(TestCase):
    def test_group_code_format_enforced_by_database(self):
        for bad in ("HMS1", "a01", "A1", "A012", ""):
            with self.assertRaises(IntegrityError, msg=bad), transaction.atomic():
                Facility.objects.create(code=f"F-{bad}", name="X", group_code=bad)

    def test_group_code_validator_for_forms(self):
        with self.assertRaises(ValidationError):
            Facility(code="X", name="X", group_code="HMS1").full_clean()
        Facility(code="X", name="X", group_code="A01").full_clean()


class AuditColumnTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="nurse1", password="x")
        self.other = User.objects.create_user(username="nurse2", password="x")

    def test_no_acting_user_leaves_columns_empty(self):
        f = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.assertIsNone(f.created_by_id)
        self.assertIsNone(f.updated_by_id)

    def test_create_and_update_fill_the_columns(self):
        with acting_as(self.user):
            f = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.assertEqual((f.created_by_id, f.updated_by_id), (self.user.id, self.user.id))
        with acting_as(self.other):
            f.name = "Renamed"
            f.save()
        f.refresh_from_db()
        self.assertEqual((f.created_by_id, f.updated_by_id), (self.user.id, self.other.id))

    def test_update_fields_save_still_records_updated_by(self):
        with acting_as(self.user):
            f = Facility.objects.create(code="A01", name="Main", group_code="A01")
        before = f.updated_at
        with acting_as(self.other):
            f.name = "Renamed"
            f.save(update_fields=["name"])
        f.refresh_from_db()
        self.assertEqual(f.updated_by_id, self.other.id)
        self.assertGreater(f.updated_at, before)

    def test_context_is_restored_after_acting_as(self):
        with acting_as(self.user):
            self.assertEqual(get_current_user_id(), self.user.id)
        self.assertIsNone(get_current_user_id())

    def test_middleware_sets_then_always_clears(self):
        seen = {}

        def view(request):
            seen["during"] = get_current_user_id()
            raise RuntimeError("boom")

        request = RequestFactory().get("/")
        request.user = self.user
        with self.assertRaises(RuntimeError):
            AuditUserMiddleware(view)(request)
        self.assertEqual(seen["during"], self.user.id)
        self.assertIsNone(get_current_user_id())


class NumberSeriesAdminTests(TestCase):
    def test_existing_series_is_read_only_and_cannot_be_deleted(self):
        series = NumberSeries.objects.create(scope="A01", series_type="UHID")
        ma = NumberSeriesAdmin(NumberSeries, admin.site)
        request = RequestFactory().get("/")
        request.user = User.objects.create_superuser("root", "r@x.io", "x")
        self.assertFalse(ma.has_delete_permission(request, series))
        self.assertIn("current_value", ma.get_readonly_fields(request, series))
        self.assertIn("scope", ma.get_readonly_fields(request, series))


class SeedTests(TestCase):
    def test_seed_is_repeatable(self):
        call_command("seed_initial")
        call_command("seed_initial")
        self.assertEqual(Facility.objects.filter(code="A01").count(), 1)
        self.assertGreater(FacilityModule.objects.filter(facility__code="A01").count(), 0)
