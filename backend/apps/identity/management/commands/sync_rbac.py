from django.core.management.base import BaseCommand

from apps.identity.rbac import sync_rbac


class Command(BaseCommand):
    help = "Synchronize permission catalog and default grants, preserving customized role grants."

    def handle(self, *args, **options):
        sync_rbac()
        self.stdout.write(self.style.SUCCESS("RBAC catalog synchronized. Customized role grants were preserved."))
