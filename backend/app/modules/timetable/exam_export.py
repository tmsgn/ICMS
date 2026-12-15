"""BDU-style Exam Schedule PDF and Excel renderers (refused while violations exist)."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

from .engine.exam import ExamImportData, ExamPlacement, validate_exams
from .engine.keys import normalize_key
from .engine.validator import ValidationReport
from .export import ExportRefused


def export_exam_pdf(
    data: ExamImportData,
    placements: tuple[ExamPlacement, ...],
    *,
    version: int | None = None,
    report: ValidationReport | None = None,
) -> bytes:
    """Build BDU-style A4 landscape Exam Schedule PDF (refused if violations > 0)."""
    if report is not None and not report.ok:
        raise ExportRefused(report)
    checked = validate_exams(data, placements)
    if not checked.ok:
        raise ExportRefused(checked)

    exams_by_code = {normalize_key(e.code): e for e in data.exams}
    slot_labels = {normalize_key(s.code): s.label for s in data.slots}
    day_order = {normalize_key(d): i for i, d in enumerate(data.settings.exam_days)}
    slot_order = {normalize_key(s.code): s.order for s in data.slots}

    title_style = ParagraphStyle(
        "ExamTitle", fontName="Times-Bold", fontSize=14, leading=18, alignment=1
    )
    sub_style = ParagraphStyle(
        "ExamSub", fontName="Times-Bold", fontSize=11, leading=14, alignment=1
    )
    cell_style = ParagraphStyle(
        "ExamCell", fontName="Times-Roman", fontSize=9, leading=11
    )
    head_style = ParagraphStyle(
        "ExamHead", fontName="Times-Bold", fontSize=9.5, leading=12
    )

    def _p(text: str, bold: bool = False) -> Paragraph:
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return Paragraph(safe, head_style if bold else cell_style)

    def _make_table(rows: list[list[Paragraph]], col_widths: list[float]) -> Table:
        tbl = Table(rows, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        return tbl

    sorted_placements = sorted(
        placements,
        key=lambda p: (
            day_order.get(normalize_key(p.day), 0),
            slot_order.get(normalize_key(p.slot_code), 0),
            p.exam_code,
        ),
    )

    story: list[object] = [
        Paragraph(data.settings.title, title_style),
        Paragraph("Master Examination Schedule", sub_style),
    ]
    master_rows = [
        [
            _p("Day", True),
            _p("Time Slot", True),
            _p("Course", True),
            _p("Section(s)", True),
            _p("Common", True),
            _p("Room", True),
            _p("Invigilator(s)", True),
        ]
    ]
    for p in sorted_placements:
        exam = exams_by_code[normalize_key(p.exam_code)]
        master_rows.append(
            [
                _p(p.day),
                _p(slot_labels.get(normalize_key(p.slot_code), p.slot_code)),
                _p(f"{exam.course_code} — {exam.course_name}"),
                _p(", ".join(exam.section_codes)),
                _p(exam.common_group or "—"),
                _p(p.room_code),
                _p(", ".join(exam.invigilators) or "—"),
            ]
        )
    story.append(_make_table(master_rows, [85, 115, 225, 105, 80, 75, 115]))

    for section in sorted(data.sections.values(), key=lambda s: s.code):
        sec_key = normalize_key(section.code)
        sec_items = [
            p
            for p in sorted_placements
            if sec_key
            in {
                normalize_key(c)
                for c in exams_by_code[normalize_key(p.exam_code)].section_codes
            }
        ]
        if not sec_items:
            continue
        story.append(PageBreak())
        story.append(Paragraph(data.settings.title, title_style))
        story.append(Paragraph(f"Section: {section.display_name}", sub_style))
        sec_rows = [
            [
                _p("Day", True),
                _p("Time Slot", True),
                _p("Course", True),
                _p("Room", True),
                _p("Invigilator(s)", True),
            ]
        ]
        for p in sec_items:
            exam = exams_by_code[normalize_key(p.exam_code)]
            sec_rows.append(
                [
                    _p(p.day),
                    _p(slot_labels.get(normalize_key(p.slot_code), p.slot_code)),
                    _p(f"{exam.course_code} — {exam.course_name}"),
                    _p(p.room_code),
                    _p(", ".join(exam.invigilators) or "—"),
                ]
            )
        story.append(_make_table(sec_rows, [110, 140, 310, 100, 140]))

    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        leftMargin=20,
        rightMargin=20,
        topMargin=22,
        bottomMargin=24,
        title=data.settings.title,
    )
    generated_at = datetime.now().strftime("%d %b %Y %H:%M")
    version_tag = f" | Version {version}" if version is not None else ""

    def footer(canvas, document) -> None:
        canvas.saveState()
        canvas.setFont("Times-Roman", 7.5)
        canvas.drawString(
            20, 10, f"Generated {generated_at}{version_tag} · Approved (0 violations)"
        )
        canvas.drawRightString(landscape(A4)[0] - 20, 10, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


def export_exam_excel(
    data: ExamImportData,
    placements: tuple[ExamPlacement, ...],
    *,
    version: int | None = None,
    report: ValidationReport | None = None,
) -> bytes:
    """Export validated exam schedule to Excel (refused if violations > 0)."""
    if report is not None and not report.ok:
        raise ExportRefused(report)
    checked = validate_exams(data, placements)
    if not checked.ok:
        raise ExportRefused(checked)

    exams_by_code = {normalize_key(e.code): e for e in data.exams}
    slot_labels = {normalize_key(s.code): s.label for s in data.slots}
    wb = Workbook()
    wb.properties.title = (
        f"{data.settings.title} Version {version}"
        if version is not None
        else data.settings.title
    )
    ws = wb.active
    ws.title = "Master Exam Schedule"
    ws.append(
        [
            "Day",
            "Time Slot",
            "Exam Code",
            "Course Code",
            "Course Name",
            "Section(s)",
            "Common Group",
            "Room",
            "Invigilator(s)",
        ]
    )
    for p in placements:
        exam = exams_by_code[normalize_key(p.exam_code)]
        ws.append(
            [
                p.day,
                slot_labels.get(normalize_key(p.slot_code), p.slot_code),
                exam.code,
                exam.course_code,
                exam.course_name,
                ", ".join(exam.section_codes),
                exam.common_group,
                p.room_code,
                ", ".join(exam.invigilators),
            ]
        )
    for col_idx in range(1, 10):
        ws.cell(1, col_idx).font = Font(bold=True)
        ws.column_dimensions[get_column_letter(col_idx)].width = 18

    output = BytesIO()
    wb.save(output)
    return output.getvalue()
