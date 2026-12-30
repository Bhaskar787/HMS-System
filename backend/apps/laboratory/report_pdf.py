"""A4 Carepoint report template. Rendering takes only persisted snapshots."""
from datetime import datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import Lock
from unicodedata import normalize
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from .report_snapshot import TEMPLATE

NAVY = colors.HexColor("#12243e")
TEAL = colors.HexColor("#218a87")
TEXT = colors.HexColor("#243247")
MUTED = colors.HexColor("#536176")
LINE = colors.HexColor("#e3e9f1")
PALE = colors.HexColor("#f4f7fb")
BANNER = "SYNTHETIC — NOT FOR CLINICAL USE"
FONT_LOCK = Lock()


@lru_cache(maxsize=1)
def _fonts():
    assets = Path(__file__).with_name("report_assets")
    pdfmetrics.registerFont(TTFont("CarepointBody", str(assets / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("CarepointBold", str(assets / "DejaVuSans-Bold.ttf")))


def _date(value):
    return datetime.fromisoformat(value).strftime("%d %b %Y, %H:%M %z") if value else "—"


def _interval(reference):
    if reference is None:
        return "—"
    if reference["codes"]:
        bounds = ", ".join(reference["codes"])
    else:
        lower = reference["lower"]
        upper = reference["upper"]
        opening = "[" if lower is not None and reference["lower_inclusive"] else "("
        closing = "]" if upper is not None and reference["upper_inclusive"] else ")"
        bounds = f"{opening}{lower or '−∞'}, {upper or '∞'}{closing}"
    return f"{bounds}\n{reference['label']}" if reference["label"] else bounds


def render(snapshot, tests):
    # ReportLab embeds per-document TrueType subsets. Serialize rendering within the worker process.
    with FONT_LOCK:
        _fonts()
        return _render(snapshot, tests)


def _render(snapshot, tests):
    if snapshot["template"] != TEMPLATE:
        raise ValueError("Unknown report template version.")
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=96, bottomMargin=55,
                            title="Carepoint synthetic laboratory report", author="Carepoint", invariant=1)
    body = ParagraphStyle("body", fontName="CarepointBody", fontSize=9, leading=13, textColor=TEXT, allowWidows=1, allowOrphans=1)
    small = ParagraphStyle("small", parent=body, fontSize=8, leading=11, textColor=MUTED)
    title = ParagraphStyle("title", parent=body, fontName="CarepointBold", fontSize=20, leading=25,
                           textColor=NAVY, spaceAfter=9, keepWithNext=True)
    section = ParagraphStyle("section", parent=body, fontName="CarepointBold", fontSize=11, leading=15,
                             textColor=NAVY, keepWithNext=True, spaceAfter=4)
    column = ParagraphStyle("column", parent=body, fontName="CarepointBold", fontSize=8,
                            textColor=colors.white)

    def p(value, style=body):
        value = normalize("NFC", str(value))
        glyphs = pdfmetrics.getFont(style.fontName).face.charToGlyph
        if any(ord(char) not in glyphs and char not in "\n\r\t" for char in value):
            raise ValueError("Unsupported report glyph.")
        return Paragraph(escape(value).replace("\n", "<br/>"), style)

    def table(rows, widths, *, labels=False):
        result = LongTable(rows, colWidths=widths, repeatRows=int(labels), hAlign="LEFT")
        rules = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("ROWBACKGROUNDS", (0, 0), (-1, -1), [PALE, colors.white]),
            ("LINEBELOW", (0, 0), (-1, -1), .35, LINE),
        ]
        if labels:
            rules.append(("BACKGROUND", (0, 0), (-1, 0), NAVY))
        result.setStyle(TableStyle(rules))
        return result

    width = doc.width - 12
    result_widths = [width * ratio for ratio in (.25, .27, .10, .24, .14)]

    def fragments(cell, column_width):
        max_height = 340
        while cell.wrap(column_width - 16, doc.height)[1] > max_height:
            parts = cell.split(column_width - 16, max_height)
            if len(parts) != 2:
                raise ValueError("Cannot paginate a report result cell.")
            first, cell = parts
            yield first
        yield cell

    story = [p(snapshot["facility"], title)]
    metadata = [
        (f"Patient: {snapshot['patient']}", f"UHID: {snapshot['uhid']}"),
        (f"Accession: {snapshot['accession']}", f"Report: {snapshot['report']} / v{snapshot['version']}"),
        (f"Department: {snapshot['department']}", f"Ordered by: {snapshot['ordered_by']}"),
        (f"Prepared: {_date(snapshot['prepared_at'])}", f"Facility: {snapshot['facility_code']}"),
    ]
    story.extend([table([[p(cell) for cell in row] for row in metadata], [width / 2] * 2), Spacer(1, 15)])

    def signatures(item):
        story.extend([
            p(f"Entered by {item['entered_by']}   •   Submitted {_date(item['submitted_at'])}", small),
            p(f"Verified by {item['verified_by']}   •   {_date(item['verified_at'])}", small),
            p(f"Authorized by {item['authorized_by']}   •   {_date(item['authorized_at'])}", small),
            Spacer(1, 14),
        ])

    def prose(heading, text):
        story.append(p(heading, section))
        # One paragraph per line, so long text can run over as many pages as it needs.
        story.extend(p(line) for line in text.splitlines() if line.strip())
        story.append(Spacer(1, 7))

    def specialist(data):
        if data["stage"] == "preliminary":
            story.append(p("PRELIMINARY RESULT. The final report will follow.", section))
        if data["amendment_reason"]:
            story.append(p(f"AMENDED RESULT. Reason: {data['amendment_reason']}", section))
        if data["kind"] == "histopathology":
            for heading, name in (("Diagnosis", "diagnosis"), ("Gross examination", "gross"), ("Microscopy", "microscopy")):
                prose(heading, data[name])
            if data["blocks"]:
                rows = [[p("Block", column), p("Slides", column)]]
                rows += [[p(row["number"]), p(row["slides"] or "—")] for row in data["blocks"]]
                story.extend([table(rows, [width * .3, width * .7], labels=True), Spacer(1, 5)])
            story.append(p(f"Reported by {data['reported_by']}", small))
            return
        if data["growth"] == "no_growth":
            story.append(p("No growth"))
        elif not data["isolates"]:
            story.append(p("Growth present. The organism is not yet identified."))
        for number, isolate in enumerate(data["isolates"], 1):
            amount = f" ({isolate['quantity']})" if isolate["quantity"] else ""
            story.append(p(f"{number}. {isolate['organism']}{amount}", section))
            if isolate["susceptibilities"]:
                rows = [[p("Antibiotic", column), p("Result", column)]]
                rows += [[p(row["antibiotic"]), p({"S": "S - Susceptible", "I": "I - Intermediate",
                                                   "R": "R - Resistant"}[row["result"]])]
                         for row in isolate["susceptibilities"]]
                story.extend([table(rows, [width * .6, width * .4], labels=True), Spacer(1, 7)])
        if data["comment"]:
            prose("Comment", data["comment"])

    previous_group = None
    for item in tests:
        group = (item["category"], item["panel"])
        if group != previous_group:
            story.append(p(" / ".join(part for part in group if part), section))
            previous_group = group
        story.append(p(item["test"], section))
        for sample in item["samples"]:
            story.append(p(
                f"{sample['type']}   •   Collected {_date(sample['collected'])}   •   Received {_date(sample['received'])}",
                small,
            ))
        story.append(Spacer(1, 5))
        if "specialist" in item:
            specialist(item["specialist"])
            signatures(item)
            continue
        rows = [[p(label, column) for label in ("Parameter", "Result", "Unit", "Pinned reference", "Flag")]]
        for obs in item["observations"]:
            cells = [p(obs["parameter"]), p(obs["value"]), p(obs["unit"] or "—"),
                     p(_interval(obs["reference"]), small), p(obs["flag"] or "—", small)]
            parts = [list(fragments(cell, w)) for cell, w in zip(cells, result_widths)]
            for index in range(max(map(len, parts))):
                chunk = [pieces[index] if index < len(pieces) else "" for pieces in parts]
                if not chunk[0]:
                    chunk[0] = p(f"{obs['parameter']} (continued)", small)
                if not chunk[2] and chunk[1]:
                    chunk[2] = p(obs["unit"] or "—")
                rows.append(chunk)
        story.extend([table(rows, result_widths, labels=True), Spacer(1, 5)])
        signatures(item)

    def page(canvas, document):
        height = A4[1]
        canvas.setFillColor(NAVY)
        canvas.rect(0, height - 65, A4[0], 65, fill=1, stroke=0)
        canvas.setFont("CarepointBold", 16)
        canvas.setFillColor(colors.white)
        canvas.drawString(40, height - 30, "Carepoint  /  Laboratory report")
        canvas.setFont("CarepointBold", 9)
        canvas.drawString(40, height - 48, BANNER)
        canvas.setStrokeColor(TEAL)
        canvas.setLineWidth(2)
        canvas.line(40, 42, A4[0] - 40, 42)
        canvas.setFont("CarepointBody", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(40, 27, f"{snapshot['report']} | {TEMPLATE}")
        canvas.drawRightString(A4[0] - 40, 27, f"Page {document.page}")

    doc.build(story, onFirstPage=page, onLaterPages=page)
    return output.getvalue()
