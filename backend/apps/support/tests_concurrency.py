"""Real PostgreSQL concurrency tests for CSSD tray issue, housekeeping auto-trigger + completion, and MRD borrow."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import close_old_connections, connections
from django.test import TransactionTestCase
from django.utils import timezone

from apps.ipd import services as ipd_services
from apps.ipd.models import Bed

from .models import CleaningTask, InstrumentTray, RecordFolder, SterilisationCycle, SteriliserMachine, TrayIssue
from .services import (
    SupportError,
    advance_cleaning_task,
    borrow_record_folder,
    complete_sterilisation_cycle,
    create_record_folder,
    create_vacated_bed_cleaning_task,
    issue_tray,
    start_sterilisation_cycle,
)
from .tests import SupportTestMixin


class SupportConcurrencyTests(SupportTestMixin, TransactionTestCase):
    def setUp(self):
        self.setup_hospital()

    def race(self, *functions):
        barrier = Barrier(len(functions), timeout=20)

        def run(fn):
            close_old_connections()
            try:
                barrier.wait()
                return fn()
            except SupportError as exc:
                return exc
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return [res for res in pool.map(run, functions) if not isinstance(res, Exception)]

    def test_cssd_tray_cannot_be_double_issued(self):
        machine = SteriliserMachine.objects.create(
            facility=self.facility, code="M1", name="Autoclave 1", created_by=self.admin
        )
        tray = InstrumentTray.objects.create(
            facility=self.facility, code="T1", name="Ortho Set", created_by=self.admin
        )
        cycle = start_sterilisation_cycle(
            facility=self.facility, machine_id=machine.pk, tray_ids=[tray.pk], user=self.admin
        )
        complete_sterilisation_cycle(
            facility=self.facility, cycle_id=cycle.pk, bi_result="pass", ci_result="pass", user=self.admin
        )

        winners = self.race(
            *[
                lambda i=i: issue_tray(
                    facility=self.facility,
                    tray_id=tray.pk,
                    destination_label=f"OT-{i}",
                    user=self.admin,
                )
                for i in range(4)
            ]
        )
        self.assertEqual(len(winners), 1)
        self.assertEqual(TrayIssue.objects.filter(tray=tray, status=TrayIssue.Status.ISSUED).count(), 1)

    def test_housekeeping_vacated_auto_trigger_and_completion_race(self):
        self.make_ipd_setup()
        Bed.objects.filter(pk=self.bed2.pk).update(status=Bed.Status.VACATED)
        tasks = self.race(
            *[
                lambda: create_vacated_bed_cleaning_task(bed=self.bed2, user=self.nurse, reason="Vacated")
                for _ in range(4)
            ]
        )
        self.assertEqual(CleaningTask.objects.filter(bed=self.bed2, status="pending").count(), 1)
        task = tasks[0]

        started = self.race(
            *[
                lambda: advance_cleaning_task(
                    facility=self.facility, task_id=task.pk, target_status="in_progress", user=self.admin
                )
                for _ in range(3)
            ]
        )
        self.assertEqual(len(started), 1)

        completed = self.race(
            *[
                lambda: advance_cleaning_task(
                    facility=self.facility, task_id=task.pk, target_status="completed", user=self.admin
                )
                for _ in range(3)
            ]
        )
        self.assertEqual(len(completed), 1)

    def test_mrd_folder_cannot_be_double_borrowed(self):
        folder = create_record_folder(
            facility=self.facility, patient_id=self.patient.pk, current_location="Shelf B", user=self.admin
        )
        due = timezone.now() + timedelta(days=3)
        winners = self.race(
            *[
                lambda i=i: borrow_record_folder(
                    facility=self.facility,
                    folder_id=folder.pk,
                    due_back_at=due,
                    borrowed_by_name=f"Clinician {i}",
                    user=self.admin,
                )
                for i in range(4)
            ]
        )
        self.assertEqual(len(winners), 1)
        folder.refresh_from_db()
        self.assertEqual(folder.status, RecordFolder.Status.BORROWED)
