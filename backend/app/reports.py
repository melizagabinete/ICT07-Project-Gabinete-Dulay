"""
Reporting engine (extra credit): CSV and PDF exports built from plain dict rows,
so this module has no dependency on the ORM and can be tested in isolation.
"""
import csv
import io
from datetime import datetime
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

BRAND = colors.HexColor("#0f766e")
_styles = getSampleStyleSheet()
CELL = ParagraphStyle("cell", parent=_styles["BodyText"], fontSize=8, leading=10)
H1 = ParagraphStyle("h1", parent=_styles["Title"], fontSize=16, textColor=BRAND, alignment=0)


def csv_safe(value):
    """Neutralise CSV/Excel formula injection (cells starting with = + - @)."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def build_csv(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([csv_safe(c) for c in r])
    return buf.getvalue()


def _p(text):
    return Paragraph(escape("" if text is None else str(text)), CELL)


def _table(data, col_widths, header_rows=1):
    t = Table(data, colWidths=col_widths, repeatRows=header_rows)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, header_rows - 1), BRAND),
        ("TEXTCOLOR", (0, 0), (-1, header_rows - 1), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("FONTNAME", (0, 0), (-1, header_rows - 1), "Helvetica-Bold"),
        ("ROWBACKGROUNDS", (0, header_rows), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def advisor_students_pdf(advisor_name, rows):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title="OJT Student Status Report")
    story = [
        Paragraph("OJT Student Status Report", H1),
        Paragraph(escape(f"Advisor: {advisor_name} | Generated {datetime.now():%Y-%m-%d %H:%M}"), _styles["Normal"]),
        Spacer(1, 6 * mm),
    ]
    data = [["Student", "Company", "Approved h", "Required h", "Progress", "Pending logs", "Last log", "Risk"]]
    for r in rows:
        data.append([_p(r["name"]), _p(r["company"]), f'{r["approved"]:.2f}', r["required"],
                     f'{r["percent"]}%', r["pending_logs"], r["last_log"] or "-", r["risk"].upper()])
    story.append(_table(data, [50 * mm, 55 * mm, 24 * mm, 24 * mm, 22 * mm, 26 * mm, 26 * mm, 22 * mm]))
    doc.build(story)
    return buf.getvalue()


def student_dtr_pdf(student_name, company, advisor_name, summary, logs):
    """Daily Time Record for one student."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title="OJT Daily Time Record")
    story = [
        Paragraph("OJT Daily Time Record", H1),
        Paragraph(escape(f"Student: {student_name}"), _styles["Normal"]),
        Paragraph(escape(f"Company: {company} | Advisor: {advisor_name}"), _styles["Normal"]),
        Paragraph(escape(f"Approved {summary['approved']:.2f} of {summary['required']} required hours "
                         f"({summary['percent']}%) | Pending review: {summary['pending']:.2f} h"), _styles["Normal"]),
        Spacer(1, 5 * mm),
    ]
    data = [["Date", "In", "Out", "Hours", "Status", "Tasks"]]
    for l in logs:
        data.append([l["date"], l["in"], l["out"], f'{l["hours"]:.2f}', l["status"], _p(l["tasks"])])
    story.append(_table(data, [24 * mm, 16 * mm, 16 * mm, 15 * mm, 22 * mm, 89 * mm]))
    story += [Spacer(1, 18 * mm),
              Table([["_______________________", "_______________________"],
                     ["Student signature", "Advisor / Mentor signature"]], colWidths=[90 * mm, 90 * mm])]
    doc.build(story)
    return buf.getvalue()
