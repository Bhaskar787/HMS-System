"""Import a licensed diagnosis code list from a CSV file with the columns: code,title

    python manage.py load_icd_codes icd10.csv
    python manage.py load_icd_codes icd11.csv --system ICD11

New codes are added, existing ones get the file's title, and codes missing from the
file are kept but switched off (diagnoses already recorded keep their copy). The whole
file is loaded in one transaction: one bad row and nothing changes."""

import csv
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.emr.models import DiagnosisCode

CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{1,9}$")


class Command(BaseCommand):
    help = "Import a licensed ICD code list (CSV with columns code,title)."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--system", choices=DiagnosisCode.System.values, default=DiagnosisCode.System.ICD10)

    @transaction.atomic
    def handle(self, *args, path, system, **options):
        try:
            with open(path, newline="", encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
        except OSError as problem:
            raise CommandError(f"Cannot read {path}: {problem}") from problem
        if not rows or not {"code", "title"} <= set(rows[0]):
            raise CommandError("The file needs a header row with the columns: code,title")

        seen = set()
        for number, row in enumerate(rows, start=2):
            code, title = row["code"].strip().upper(), row["title"].strip()
            if not CODE_PATTERN.match(code) or not title or len(title) > 255:
                raise CommandError(f"Line {number}: bad code or title ({row['code']!r}). Nothing was imported.")
            if code in seen:
                raise CommandError(f"Line {number}: {code} appears twice. Nothing was imported.")
            seen.add(code)
            DiagnosisCode.objects.update_or_create(
                system=system, code=code,
                defaults={"title": title, "source": DiagnosisCode.Source.IMPORT, "is_active": True},
            )
        switched_off = DiagnosisCode.objects.filter(system=system).exclude(code__in=seen).update(is_active=False)
        self.stdout.write(self.style.SUCCESS(
            f"Imported {len(seen)} {system} codes; {switched_off} codes not in the file were switched off."
        ))