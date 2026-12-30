"""Render the versioned HMS guides. Requires reportlab 4.x.

Run: python developerdocs/tools/generate_pdfs.py
"""
from pathlib import Path
import html
import re
import textwrap

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, PageBreak,
                                LongTable, TableStyle, Preformatted, KeepTogether)
from reportlab.platypus.tableofcontents import TableOfContents
from reportlab.graphics.shapes import Drawing, Rect, String, Line

DOCS = Path(__file__).resolve().parents[1]
VERSION = "C4A7D | 1.0"
DATE = "29 December 2026"
BLUE = colors.HexColor("#173b62")
TEAL = colors.HexColor("#087e86")
INK = colors.HexColor("#23374b")
MUTED = colors.HexColor("#52677a")
PALE = colors.HexColor("#edf4f8")
FONT_DIR = Path(__import__("reportlab").__file__).parent / "fonts"
for name, file in [("Vera", "Vera.ttf"), ("VeraBold", "VeraBd.ttf")]:
    pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / file)))
pdfmetrics.registerFontFamily("Vera", normal="Vera", bold="VeraBold", italic="Vera", boldItalic="VeraBold")

styles = getSampleStyleSheet()
def style(name, **kw):
    return ParagraphStyle(name, **({"fontName": "Vera", "textColor": INK} | kw))

body = style("bodyH", fontSize=9, leading=14, spaceAfter=7, splitLongWords=True)
h1 = style("h1H", fontName="VeraBold", fontSize=19, leading=24, textColor=BLUE, spaceBefore=16, spaceAfter=10, keepWithNext=True)
h2 = style("h2H", fontName="VeraBold", fontSize=13, leading=17, textColor=TEAL, spaceBefore=12, spaceAfter=6, keepWithNext=True)
h3 = style("h3H", fontName="VeraBold", fontSize=10, leading=14, spaceBefore=8, spaceAfter=4, keepWithNext=True)
cell = style("cellH", fontSize=7.3, leading=10.2, splitLongWords=True)
cellhead = style("cellHeadH", fontName="VeraBold", fontSize=7.3, leading=10.2, textColor=colors.white)
cover = style("coverH", fontName="VeraBold", fontSize=30, leading=37, textColor=BLUE, spaceAfter=20)
sub = style("subH", fontSize=12, leading=19, textColor=MUTED, spaceAfter=10)
code_style = ParagraphStyle("codeH", fontName="Courier", fontSize=7.1, leading=10,
                            textColor=BLUE, backColor=PALE, borderPadding=6,
                            spaceBefore=5, spaceAfter=10)
toc_style = style("tocH", fontSize=10, leading=15, leftIndent=10, spaceBefore=3)
toc_sub = style("tocSubH", fontSize=8, leading=12, leftIndent=24, textColor=MUTED)


def clean(s):
    return (s.replace("–", "-").replace("—", "-").replace("→", " > ").replace("↔", " <-> ")
            .replace("’", "'").replace("“", '"').replace("”", '"')
            .replace("•", "*").replace("…", "...").replace("×", "x"))


def inline(s):
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = html.escape(clean(s), quote=False)
    s = re.sub(r"`([^`]+)`", r'<font color="#173b62">\1</font>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    return s


class Guide(SimpleDocTemplate):
    def __init__(self, path, title):
        super().__init__(str(path), pagesize=A4, rightMargin=48, leftMargin=48,
                         topMargin=52, bottomMargin=48, title=title, author="HMS Engineering")
        self.running_title = title
        self.counter = 0

    def beforeDocument(self):
        self.counter = 0

    def afterFlowable(self, flow):
        if isinstance(flow, Paragraph) and getattr(flow, "toc_level", None) is not None:
            self.counter += 1
            key = f"section-{self.counter}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(flow.getPlainText(), key, level=flow.toc_level, closed=False)
            self.notify("TOCEntry", (flow.toc_level, flow.getPlainText(), self.page, key))

    def page_decor(self, canvas, doc):
        canvas.saveState()
        w, h = A4
        canvas.setStrokeColor(colors.HexColor("#d5e1e9"))
        canvas.line(48, 37, w - 48, 37)
        canvas.setFont("Vera", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(48, 25, "HMS Engineering  |  " + VERSION)
        canvas.drawRightString(w - 48, 25, str(doc.page))
        if doc.page > 1:
            canvas.drawString(48, h - 31, self.running_title)
        canvas.restoreState()


def heading(text, level):
    p = Paragraph(inline(text), [h1, h2, h3][min(level, 2)])
    if level < 2:
        p.toc_level = level
    return p


def figure(kind):
    d = Drawing(490, 210)
    def box(x, y, w, h, lines, accent=False):
        d.add(Rect(x, y, w, h, rx=6, ry=6, fillColor=BLUE if accent else PALE,
                   strokeColor=BLUE if accent else colors.HexColor("#adc6d6")))
        for i, label in enumerate(lines):
            d.add(String(x+w/2, y+h/2+(len(lines)-1)*5-i*10-3, label,
                         fontName="VeraBold" if accent else "Vera", fontSize=8,
                         fillColor=colors.white if accent else INK, textAnchor="middle"))
    def line(x1,y1,x2,y2):
        d.add(Line(x1,y1,x2,y2,strokeColor=TEAL,strokeWidth=1.3))
    if kind == "architecture":
        box(150, 163, 190, 36, ["React / TypeScript / Vite"], True)
        line(245,163,245,145)
        box(150,109,190,36,["Django REST API"],True)
        line(245,109,245,94); line(36,94,456,94)
        labels = [["Core"], ["Identity"], ["Patients"], ["Scheduling"], ["Portal"], ["Queue"], ["Laboratory", "LIS"]]
        for index, label in enumerate(labels):
            x = 4 + 70 * index
            line(x+32,94,x+32,80); box(x,48,64,32,label); line(x+32,48,x+32,36)
        line(36,36,456,36); line(245,36,245,26)
        box(165,0,160,26,["PostgreSQL"])
    elif kind == "database":
        box(5,151,135,38,["User / StaffProfile"],True)
        box(178,151,130,38,["PractitionerProfile"])
        box(351,151,134,38,["DoctorSchedule"])
        line(140,170,178,170); line(308,170,351,170)
        box(351,86,134,38,["Slot"]); line(418,151,418,124)
        box(178,86,130,38,["Appointment"],True); line(308,105,351,105)
        box(5,86,135,38,["Patient"]); line(140,105,178,105)
        box(5,22,135,38,["PatientAccount"]); line(72,86,72,60)
        box(178,22,130,38,["BookingRequest"]); line(243,86,243,60)
        d.add(String(351,32,"Selected model links",fontName="Vera",fontSize=8,fillColor=MUTED))
    elif kind == "lifecycle":
        def arrow(x1, y1, x2, y2):
            import math
            line(x1, y1, x2, y2)
            angle = math.atan2(y2-y1, x2-x1)
            for delta in (-0.5, 0.5):
                line(x2, y2, x2-7*math.cos(angle+delta), y2-7*math.sin(angle+delta))
        box(6, 158, 105, 34, ["Online hold"], True)
        box(150, 158, 105, 34, ["Expired"])
        arrow(111, 175, 150, 175)
        box(6, 85, 105, 34, ["Booked"], True)
        arrow(58, 158, 58, 119)
        box(130, 85, 105, 34, ["Checked in"])
        box(254, 85, 105, 34, ["In consultation"])
        box(378, 85, 105, 34, ["Completed"])
        arrow(111, 102, 130, 102)
        arrow(235, 102, 254, 102)
        arrow(359, 102, 378, 102)
        box(6, 15, 105, 34, ["Cancelled"])
        box(130, 15, 105, 34, ["No-show"])
        box(254, 15, 105, 34, ["Rescheduled"])
        arrow(58, 85, 58, 49)
        line(76, 85, 76, 67)
        line(76, 67, 306, 67)
        arrow(182, 67, 182, 49)
        arrow(306, 67, 306, 49)
        d.add(String(278, 174, "Hold can also be cancelled.", fontName="Vera", fontSize=8, fillColor=MUTED))
    return d


def table(rows):
    count = max(len(r) for r in rows)
    if count == 2:
        widths = [135,355]
    elif rows[0] == ["Permission", "C4A5A default", "Authority"]:
        widths = [155, 132, 203]
    elif count == 3:
        widths = [105,170,215]
    elif rows[0] == ["Resource", "Authority", "Transition", "Dependencies"]:
        widths = [74,135,104,177]
    elif rows[0] == ["Role", "Read", "Configure", "Approve and retire"]:
        widths = [120,130,115,125]
    elif count == 4:
        widths = [49,200,172,69]
    else:
        widths = [490/count]*count
    data = [[Paragraph(inline(r[i] if i < len(r) else ""), cellhead if n == 0 else cell)
             for i in range(count)] for n,r in enumerate(rows)]
    t = LongTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),BLUE),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white, PALE]),
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("LEFTPADDING",(0,0),(-1,-1),6), ("RIGHTPADDING",(0,0),(-1,-1),6),
        ("TOPPADDING",(0,0),(-1,-1),5), ("BOTTOMPADDING",(0,0),(-1,-1),5),
        ("LINEBELOW",(0,0),(-1,0),0.5,TEAL)]))
    return [t, Spacer(1,9)]


def parse(path, index):
    lines = path.read_text().splitlines()
    out = [heading(path.stem.replace("-", " ").replace("_", " ").title(), 0)]
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        if line.startswith("#"):
            m = re.match(r"(#+)\s+(.*)", line)
            if m:
                if len(m[1]) > 1:
                    out.append(heading(m[2], 1 if len(m[1]) == 2 else 2))
            i += 1
        elif line.startswith(":::figure "):
            out.extend([figure(line.split()[1]), Spacer(1, 9)])
            i += 1
        elif line.startswith("```"):
            lang = line[3:].strip()
            buf = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            if lang == "mermaid":
                out.append(Paragraph("Diagram source is available in the Markdown guide.", body))
            else:
                for chunk in buf:
                    for part in textwrap.wrap(clean(chunk), width=94, replace_whitespace=False) or [""]:
                        out.append(Preformatted(part, code_style))
        elif line.startswith("|") and i+1 < len(lines) and re.match(r"^[| :\-]+$", lines[i+1].strip()):
            rows = [[x.strip() for x in line.strip("|").split("|")]]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([x.strip() for x in lines[i].strip().strip("|").split("|")])
                i += 1
            out.extend(table(rows))
        else:
            buf = [line]
            i += 1
            while i < len(lines) and lines[i].strip() and not lines[i].lstrip().startswith(("#", "```", "|", ":::figure", "- ")):
                if re.match(r"^\d+\. ", lines[i].strip()):
                    break
                buf.append(lines[i].strip())
                i += 1
            out.append(Paragraph(inline(" ".join(buf)), body))
    return out


def generate(title, filename, sources):
    doc = Guide(DOCS / filename, title)
    toc = TableOfContents()
    toc.levelStyles = [toc_style, toc_sub]
    story = [Spacer(1,110), Paragraph("HOSPITAL MANAGEMENT SYSTEM", sub),
             Paragraph(title, cover), Paragraph("Engineering reference", sub),
             Paragraph(VERSION + "  |  " + DATE, sub),
             Spacer(1,35), Paragraph("Development implementation and operational guidance", sub),
             PageBreak(), Paragraph("Contents", h1), toc, PageBreak()]
    for idx, source in enumerate(sources):
        story.extend(parse(DOCS / source, idx))
        story.append(PageBreak())
    # Avoid a trailing blank page.
    story.pop()
    doc.multiBuild(story, onFirstPage=doc.page_decor, onLaterPages=doc.page_decor)


if __name__ == "__main__":
    generate("HMS Developer Guide", "HMS_Developer_Guide.pdf", [
        "setup.md", "environment.md", "architecture.md", "backend-guide.md",
        "database-guide.md", "security.md", "record-lifecycle.md", "patient-authorization.md",
        "api-reference.md", "workflows.md", "scheduling-security.md",
        "patient-portal-otp.md", "portal-authorization.md", "local-otp-development.md",
        "staff-onboarding-email.md", "frontend-integration.md", "testing.md",
        "operations-b3g.md", "development-progress.md", "phase-b3n8-local-readiness.md", "phase-c1i3d-scope-alignment.md", "phase-c1i3e-queue-dashboard-alignment.md", "phase-c1i4a-public-queue-integration.md", "phase-c1i4b-transactional-audit.md", "phase-c1i5-integration-acceptance.md", "phase-c1i6-queue-handover.md", "phase-c4a2-laboratory-catalogue.md", "phase-c4a3a-laboratory-orders.md", "phase-c4a3b-specimen-collection.md", "phase-c4a3c-specimen-disposition.md", "phase-c4a4a-laboratory-result-entry.md", "phase-c4a4b-laboratory-result-authorization.md", "phase-c4a4c-critical-result-communication.md", "phase-c4a5a-laboratory-report-foundation.md", "phase-c4a5b-report-lifecycle.md", "phase-c4a5c-patient-portal-reports.md", "phase-c4a5d-laboratory-workspace-acceptance.md", "phase-c4a6a-analyzer-foundation.md", "phase-c4a6b-analyzer-result-import.md", "phase-c4a6c-analyzer-integration-acceptance.md", "phase-c4a7c-emr-lis-integration.md", "phase-c4a7d-final-integration-acceptance.md", "known-limitations.md"])
    generate("HMS Backend Architecture and API", "HMS_Backend_Architecture_and_API.pdf", [
        "HMS_Backend_Architecture_and_API.md", "architecture.md", "database-guide.md",
        "security.md", "reference/default-role-permissions.md", "scheduling-security.md", "portal-authorization.md",
        "api-reference.md", "phase-c4a4a-laboratory-result-entry.md", "phase-c4a4b-laboratory-result-authorization.md", "phase-c4a4c-critical-result-communication.md", "phase-c4a5a-laboratory-report-foundation.md", "phase-c4a5b-report-lifecycle.md", "phase-c4a5c-patient-portal-reports.md", "phase-c4a5d-laboratory-workspace-acceptance.md", "phase-c4a6a-analyzer-foundation.md", "phase-c4a6b-analyzer-result-import.md", "phase-c4a6c-analyzer-integration-acceptance.md", "phase-c4a7c-emr-lis-integration.md", "phase-c4a7d-final-integration-acceptance.md", "reference/api-operations.md"])
