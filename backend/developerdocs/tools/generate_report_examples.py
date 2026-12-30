"""Render synthetic C4A5A examples using the same renderer as internal reports."""
import os
from pathlib import Path
import sys

import django

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from apps.laboratory.report_pdf import render
from apps.laboratory.report_snapshot import TEMPLATE

WHEN = "2026-12-28T14:20:00+05:45"
RECEIVED = "2026-12-28T14:34:00+05:45"
REVIEW = "2026-12-28T15:50:00+05:45"


def observation(parameter, value, *, unit="", reference=None, flag=""):
    return {"parameter": parameter, "value": value, "unit": unit, "reference": reference, "flag": flag}


def assay(name, category, observations, *, panel=None):
    return {
        "test": name, "category": category, "panel": panel, "observations": observations,
        "entered_by": "Synthetic entry staff", "submitted_at": REVIEW, "verified_by": "Synthetic verifier",
        "verified_at": REVIEW, "authorized_by": "Synthetic pathologist", "authorized_at": REVIEW,
        "samples": [{"type": "SIM", "collected": WHEN, "received": RECEIVED}],
    }


def interval(label):
    return {"lower": "1.00", "upper": "2.00", "lower_inclusive": True, "upper_inclusive": False,
            "codes": [], "label": label}


def header(sequence):
    return {
        "facility": "Carepoint Synthetic Hospital",
        "facility_code": "SIM", "patient": "Zoë Example – fictitious", "uhid": f"S00-SIM-{sequence:05d}",
        "department": "Simulation Laboratory", "accession": f"LIS-SIM-{sequence:08d}", "report": f"LR-0-{sequence:08d}",
        "version": 1, "ordered_by": "Synthetic ordering clinician", "prepared_at": REVIEW, "template": TEMPLATE,
    }


def examples():
    numeric = observation("Simulated measurement β", "1.200", unit="µU",
                          reference=interval("Fictitious configured interval · training only"))
    categorical = observation("Simulated category", "DEMO-A", reference={
        **interval("Fictitious catalogue code set"), "codes": ["DEMO-A", "DEMO-B"],
    })
    note = observation("Simulated descriptive observation", "Café résumé — literal <sample> & text.")
    long_label = (
        "Synthetic reference label used to verify wrapping in the narrow reference column. "
        "The text describes layout fixtures only and conveys no clinical guidance."
    )
    long_text = ("Synthetic observation for line wrapping. Unicode sample: β · µ · Zoë · naïve. " * 9).strip()
    yield "single-test.pdf", [assay("Demonstration assay", "Synthetic chemistry", [numeric])]
    yield "multiple-panels.pdf", [
        assay("Simulated numeric test", "Synthetic chemistry", [numeric], panel="Demonstration panel A"),
        assay("Simulated categorical test", "Synthetic chemistry", [categorical], panel="Demonstration panel A"),
        assay("Simulated text test", "Synthetic observations", [note], panel="Demonstration panel B"),
    ]
    yield "multipage-unicode.pdf", [
        assay("Extended wrapping and pagination", "Synthetic layout", [
            observation(
                f"Parameter {i:02d} · extended display name with multiple words and descriptive synthetic terminology",
                long_text if i % 5 == 0 else f"{1 + i / 100:.3f}",
                unit="" if i % 5 == 0 else "µU",
                reference=None if i % 5 == 0 else interval(long_label),
            )
            for i in range(1, 19)
        ], panel="Long text and reference labels"),
    ]


if __name__ == "__main__":
    output = BACKEND / "developerdocs/evidence/c4a5a"
    for sequence, (filename, data) in enumerate(examples(), start=1):
        (output / filename).write_bytes(render(header(sequence), data))
