"""A device-independent SVG label for isolated synthetic specimens."""
from xml.sax.saxutils import escape

from django.utils import timezone

# ISO/IEC 16388 Code 39 patterns, restricted to hexadecimal payloads.
# A set bit marks a wide element in the alternating bar/space sequence.
_WIDTHS = {
    "0": 0x034, "1": 0x121, "2": 0x061, "3": 0x160, "4": 0x031,
    "5": 0x130, "6": 0x070, "7": 0x025, "8": 0x124, "9": 0x064,
    "A": 0x109, "B": 0x049, "C": 0x148, "D": 0x019, "E": 0x118, "F": 0x058,
    "*": 0x094,
}


def render_label(specimen):
    bars = []
    cursor = 12
    for character in f"*{specimen.barcode}*":
        for index in range(9):
            width = 3 if _WIDTHS[character] & (1 << (8 - index)) else 1
            if index % 2 == 0:
                bars.append(f'<rect x="{cursor}" y="71" width="{width}" height="64"/>')
            cursor += width
        cursor += 1
    width = cursor + 11
    order = specimen.order
    collected = timezone.localtime(specimen.collected_at).isoformat(timespec="seconds")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="158" viewBox="0 0 {width} 158">'
        '<title>Synthetic specimen label</title>'
        f'<rect width="{width}" height="158" fill="white"/>'
        '<g fill="black" font-family="sans-serif" font-size="12">'
        '<text x="12" y="16" font-weight="bold">SYNTHETIC / DEMO</text>'
        f'<text x="12" y="32">Facility {escape(order.facility.code)} | {escape(order.accession)}</text>'
        f'<text x="12" y="48">Specimen {escape(specimen.specimen_type)}</text>'
        f'<text x="12" y="64">Collected {escape(collected)}</text>'
        f'<g shape-rendering="crispEdges">{"".join(bars)}</g>'
        f'<text x="12" y="151" font-family="monospace">{escape(specimen.barcode)}</text>'
        '</g></svg>'
    )
