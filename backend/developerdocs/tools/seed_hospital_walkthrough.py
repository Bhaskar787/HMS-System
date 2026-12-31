"""Provision a fresh, isolated, local-only synthetic walkthrough database.

Run with manage.py shell after migrations. Never run against the normal HMS DB.
Credentials are generated into a private file outside the repository.
"""
import os
import re
import secrets
import socket
from datetime import time, timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Department, Facility
from apps.core.modules import set_module_enabled
from apps.identity.models import PractitionerProfile
from apps.laboratory.tests import client_for, definition, staff
from apps.laboratory.tests_orders import CATALOGUE, OrderFixtures
from apps.scheduling.models import DoctorSchedule
from apps.scheduling.services import generate_slots, weekday_of


def main():
    db = connection.settings_dict
    if not (settings.HMS_ENVIRONMENT == "development" and settings.DEBUG
            and settings.PORTAL_DEV_OTP_ISOLATED and not settings.PORTAL_DEV_OTP_ALLOW_HMS_DB
            and re.fullmatch(r"hms_otp_dev_walkthrough_[a-z0-9_]+", str(db["NAME"]))
            and db["HOST"] == "127.0.0.1" and db["ENGINE"] == "django.db.backends.postgresql"):
        raise RuntimeError("Use a fresh isolated walkthrough database in local development.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), host(inet_server_addr()), inet_server_port()")
        name, address, port = cursor.fetchone()
    if name != db["NAME"] or address != "127.0.0.1" or str(port) != str(db["PORT"]):
        raise RuntimeError("Database identity does not match the local walkthrough.")
    if Facility.objects.exists() or get_user_model().objects.exists():
        raise RuntimeError("Refusing to seed a nonempty database.")
    credential_file = Path(os.environ["WALKTHROUGH_CREDENTIAL_FILE"])
    if not credential_file.is_absolute() or credential_file.exists():
        raise RuntimeError("Choose a new absolute private credential file.")

    class Fixture(OrderFixtures, TestCase):
        pass

    with transaction.atomic():
        f = Fixture("runTest")
        f.setup_lab()
        users = {
            "hospitalmanager": f.manager,
            "demo_doctor": f.doctor,
            "demo_lab_a": f.technologist,
            "demo_pathologist": f.pathologist,
            "demo_lab_b": staff(f.facility, "Lab technologist", "demo_lab_b", scope=f.lab, home=f.lab),
            "demo_nurse": staff(f.facility, "Nurse", "demo_nurse", scope=f.clinic, home=f.clinic, clinical=True),
            "demo_reception": staff(f.facility, "Front office", "demo_reception", scope=f.clinic, home=f.clinic),
            "demo_access_admin": staff(f.facility, "Hospital administrator", "demo_access_admin"),
        }
        PractitionerProfile.objects.create(staff=users["demo_lab_b"].staff_profile,
            council=PractitionerProfile.Council.NHPC, registration_no="SYNTH-LAB-B")
        PractitionerProfile.objects.filter(staff=users["demo_lab_a"].staff_profile).update(
            council=PractitionerProfile.Council.NHPC, registration_no="SYNTH-LAB-A")
        PractitionerProfile.objects.filter(staff=users["demo_nurse"].staff_profile).update(
            council=PractitionerProfile.Council.NNC, registration_no="SYNTH-NURSE")
        f.doctor.staff_profile.department = f.clinic
        f.doctor.staff_profile.save(update_fields=["department"])
        f.clinic.name = "General OPD"
        f.clinic.save(update_fields=["name"])
        f.lab.name = "Laboratory"
        f.lab.save(update_fields=["name"])
        for module in ("portal", "emr", "queue", "laboratory"):
            set_module_enabled(f.facility, module, True)
        f.patient.name = "Demo Patient"
        f.patient.save(update_fields=["name"])
        f.grant_patient(f.clinic)
        for offset in range(3):
            day = timezone.localdate() + timedelta(days=offset)
            for kind, start, end in (("appointment", time(8), time(16)), ("walk_in", time(16), time(20))):
                DoctorSchedule.objects.create(facility=f.facility, department=f.clinic,
                    practitioner=PractitionerProfile.objects.get(staff=f.doctor.staff_profile), weekday=weekday_of(day),
                    start_time=start, end_time=end, slot_minutes=15, valid_from=day, valid_to=day,
                    session_type=kind, walk_in_cutoff_minutes=0, room="Demo room")
        generate_slots(timezone.localdate(), timezone.localdate() + timedelta(days=2))
        draft = definition(f.category_id, f.lab.pk)
        draft["name"] = "Synthetic walkthrough test"
        draft["reference_rules"] = [{"parameter_code": "MOCK", "specimen_code": "MOCK",
            "unit_id": None, "method": "SYNTH", "effective_from": timezone.localdate().isoformat(),
            "kind": "reference", "lower": "10", "upper": "20", "provenance": "Synthetic fixture only"}]
        response = client_for(f.manager).post(CATALOGUE + "tests/",
            {"code": "DEMO-001", "kind": "single", "draft": draft}, format="json", HTTP_HOST="localhost")
        if response.status_code != 201:
            raise RuntimeError("Could not create demo catalogue draft.")
        row = response.data
        response = client_for(f.pathologist).post(CATALOGUE + f"versions/{row['id']}/publish/",
            {"expected_revision": row["revision"], "effective_from": timezone.localdate().isoformat()},
            format="json", HTTP_HOST="localhost")
        if response.status_code != 200:
            raise RuntimeError("Could not publish demo catalogue.")
        release_draft = definition(f.category_id, f.lab.pk)
        release_draft["name"] = "Synthetic report walkthrough"
        rule = {"parameter_code": "MOCK", "specimen_code": "MOCK", "unit_id": None,
                "method": "SYNTH", "effective_from": timezone.localdate().isoformat(),
                "lower": "0.10", "upper": "2.00", "provenance": "Synthetic fixture only"}
        release_draft["reference_rules"] = [
            {**rule, "kind": "reference"},
            {**rule, "kind": "critical", "lower": "0.90", "upper": "1.15", "lower_inclusive": False},
        ]
        response = client_for(f.manager).post(CATALOGUE + "tests/",
            {"code": "DEMO-002", "kind": "single", "draft": release_draft}, format="json", HTTP_HOST="localhost")
        if response.status_code != 201:
            raise RuntimeError("Could not create report walkthrough draft.")
        row = response.data
        response = client_for(f.pathologist).post(CATALOGUE + f"versions/{row['id']}/publish/",
            {"expected_revision": row["revision"], "effective_from": timezone.localdate().isoformat()},
            format="json", HTTP_HOST="localhost")
        if response.status_code != 200:
            raise RuntimeError("Could not publish report walkthrough.")
        credentials = []
        for username, user in users.items():
            password = os.environ["WALKTHROUGH_ADMIN_PASSWORD"] if username == "hospitalmanager" else None
            password = password or secrets.token_urlsafe(24)
            user.username = username
            user.set_password(password)
            if username == "hospitalmanager":
                user.is_staff = True
                user.is_superuser = True
            user.save()
            credentials.append(f"{username} {password}\n")
        fd = os.open(credential_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as output:
            output.writelines(credentials)
    print("Isolated walkthrough provisioned. Credentials written to the private file.")


main()
