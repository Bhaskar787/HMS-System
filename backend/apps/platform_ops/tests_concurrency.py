"""Real PostgreSQL concurrency tests for outbox relay, edge batch ingest, and AI review."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections
from django.test import TransactionTestCase

from apps.core.modules import set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.identity.models import RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac
from apps.platform_ops.ai_pilots import configure_ai_facility, generate_demand_forecast, review_ai_suggestion
from apps.platform_ops.edge import ingest_edge_batch, register_edge_node
from apps.platform_ops.models import AiSuggestion, EdgeQueueItem, EventDeliveryLog, OutboxEvent
from apps.platform_ops.outbox import create_subscription, emit_event, relay_outbox_events


class PlatformConcurrencyTests(TransactionTestCase):
    def setUp(self):
        sync_rbac()
        self.tenant, self.facility = onboard_tenant(
            slug="conc-plat",
            name="Concurrency Hospital",
            plan_code="enterprise",
            facility_code="C01",
            facility_name="Concurrency Main",
        )
        for mod in ("outbox", "edge", "ai_pilots", "stores"):
            set_module_enabled(self.facility, mod, True)
        self.admin = User.objects.create_user("conc_admin", "ca@test.local", "Pass12345!")
        StaffProfile.objects.create(
            staff_code="CONC-1", full_name="Conc Admin", user=self.admin, tenant=self.tenant, facility=self.facility
        )
        RoleAssignment.objects.create(
            user=self.admin,
            group=Group.objects.get(name="Hospital administrator"),
            tenant=self.tenant,
            facility=self.facility,
            valid_from=date(2026, 1, 1),
        )

    def _race(self, *functions):
        barrier = Barrier(len(functions), timeout=20)

        def run(fn):
            close_old_connections()
            try:
                barrier.wait()
                return fn()
            except ValidationError as exc:
                return exc
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return list(pool.map(run, functions))

    def test_concurrent_outbox_relay_claims_event_once(self):
        create_subscription(
            facility=self.facility,
            name="Conc Sub",
            target_url="https://conc.local/hook",
            event_types=["order.placed"],
            signing_secret="secret-123",
            delivery_mode="dry_run",
        )
        ev = emit_event(
            facility=self.facility,
            event_type="order.placed",
            aggregate_type="lab_order",
            aggregate_id="ord-race",
            payload={"accession": "LIS-C01-1"},
        )
        results = self._race(
            lambda: relay_outbox_events(facility=self.facility),
            lambda: relay_outbox_events(facility=self.facility),
            lambda: relay_outbox_events(facility=self.facility),
        )
        total_delivered = sum(r["delivered"] for r in results if isinstance(r, dict))
        self.assertEqual(total_delivered, 1)
        self.assertEqual(EventDeliveryLog.objects.filter(event=ev).count(), 1)
        ev.refresh_from_db()
        self.assertEqual(ev.status, OutboxEvent.Status.DELIVERED)

    def test_concurrent_edge_batch_ingest_is_idempotent(self):
        register_edge_node(
            facility=self.facility,
            code="EDGE-CONC",
            name="Race Edge",
            key_material="key-123",
            actor=self.admin,
        )
        payload = {"specimen_reference": "SIM-99", "observations": [{"test_code": "GLU", "value": "98"}]}
        results = self._race(
            lambda: ingest_edge_batch(
                facility=self.facility,
                node_code="EDGE-CONC",
                client_batch_id="BATCH-RACE-1",
                payload=payload,
                actor=self.admin,
            ),
            lambda: ingest_edge_batch(
                facility=self.facility,
                node_code="EDGE-CONC",
                client_batch_id="BATCH-RACE-1",
                payload=payload,
                actor=self.admin,
            ),
            lambda: ingest_edge_batch(
                facility=self.facility,
                node_code="EDGE-CONC",
                client_batch_id="BATCH-RACE-1",
                payload=payload,
                actor=self.admin,
            ),
        )
        items = [r for r in results if isinstance(r, tuple)]
        self.assertEqual(len(items), 3)
        self.assertEqual(sum(1 for _, dup in items if not dup), 1)
        self.assertEqual(EdgeQueueItem.objects.filter(facility=self.facility, client_batch_id="BATCH-RACE-1").count(), 1)

    def test_concurrent_ai_suggestion_review_decides_once(self):
        configure_ai_facility(
            facility=self.facility,
            pilots_enabled=True,
            enabled_pilots=["demand_forecast"],
            actor=self.admin,
        )
        suggestion = generate_demand_forecast(facility=self.facility, actor=self.admin)
        results = self._race(
            lambda: review_ai_suggestion(
                facility=self.facility,
                suggestion_id=suggestion.pk,
                decision=AiSuggestion.Status.ACCEPTED,
                actor=self.admin,
            ),
            lambda: review_ai_suggestion(
                facility=self.facility,
                suggestion_id=suggestion.pk,
                decision=AiSuggestion.Status.REJECTED,
                decision_note="Not needed",
                actor=self.admin,
            ),
        )
        winners = [r for r in results if isinstance(r, AiSuggestion)]
        errors = [r for r in results if isinstance(r, ValidationError)]
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(errors), 1)
