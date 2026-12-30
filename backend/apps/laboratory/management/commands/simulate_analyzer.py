"""Send fixtures through the actual machine endpoint on a disposable loopback server."""
from getpass import getpass
import json
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import PermissionDenied

from ...analyzer_simulator import HOSTS, SCENARIOS, SimulationError, deliver, messages
from ...order_access import require_synthetic_database


class Command(BaseCommand):
    help = "Send synthetic analyzer observations to a local disposable HMS API."

    def add_arguments(self, parser):
        parser.add_argument("--host", choices=sorted(HOSTS), default="127.0.0.1")
        parser.add_argument("--port", type=int, required=True)
        parser.add_argument("--scenario", choices=SCENARIOS, default="valid")
        parser.add_argument("--barcode", help="Exact barcode of a synthetic specimen (except unknown-barcode).")
        parser.add_argument("--message-id")
        parser.add_argument("--observation", action="append", nargs=3, required=True,
                            metavar=("TEST_CODE", "VALUE", "WIRE_UNIT"))

    def handle(self, *args, **options):
        if not settings.ANALYZER_SYNTHETIC_INTAKE_ENABLED:
            raise CommandError("Enable synthetic analyzer intake only on the disposable development database.")
        try:
            require_synthetic_database()
        except PermissionDenied:
            raise CommandError("The analyzer simulator requires an isolated loopback PostgreSQL database.") from None
        try:
            deliveries = messages(options["scenario"], options["barcode"], options["observation"], options["message_id"])
            authorization = os.environ.get("HMS_ANALYZER_SIM_AUTHORIZATION") or getpass("Device authorization: ")
            for outcome in deliver(options["host"], options["port"], authorization, deliveries):
                self.stdout.write(json.dumps(outcome, sort_keys=True))
        except (SimulationError, EOFError) as error:
            raise CommandError(str(error) or "A device authorization value is required.") from None
