"""BDU-style Exam Schedule PDF and Excel renderers (refused while violations exist)."""

from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
import re
from typing import Literal
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

from .engine.ethiopian import (
    format_ethiopian_clock,
    format_ethiopian_date,
    format_ethiopian_short,
    gregorian_to_ethiopian,
    try_parse_ethiopian_date,
)
from .engine.exam import (
    ExamImportData,
    ExamPlacement,
    ExamSection,
    ExamSlot,
    earliest_normal_exam_day,
    effective_exam_days,
    is_early_exam_date,
    validate_exams,
)
from .engine.keys import normalize_key
from .engine.validator import ValidationReport
from .export import ExportRefused, _BookmarkFlowable

ExamPdfLayout = Literal["full", "bdu", "master", "sections"]
ExamExcelLayout = Literal["master", "bdu"]


def _dual_generated_date() -> str:
    """Return both Ethiopian and Gregorian generation dates for official BDU footers."""
    now = datetime.now()
    eth_today = gregorian_to_ethiopian(date(now.year, now.month, now.day))
    eth_str = format_ethiopian_date(eth_today)
    greg_str = now.strftime("%d %b %Y %H:%M")
    return f"{eth_str} EC ({greg_str})"


def _extract_sec_label(sec: ExamSection | None, fallback_code: str) -> str:
    code = (sec.code if sec is not None else fallback_code).strip()
    m = re.search(r"(G-?[12]|[A-Za-z])$", code)
    if m:
        val = m.group(1).upper()
        if val in {"G1", "G2"}:
            return f"G-{val[1]}"
        return val
    return ""


def _format_exam_date_text(day: str) -> str:
    ed = try_parse_ethiopian_date(day)
    return format_ethiopian_short(ed) if ed is not None else day


def _format_exam_time_text(slot: ExamSlot | None, fallback_code: str, *, use_ethiopian: bool) -> str:
    if slot is None:
        return fallback_code
    if slot.start_minute is not None:
        if use_ethiopian:
            return format_ethiopian_clock(slot.start_minute)
        h, m = divmod(slot.start_minute, 60)
        return f"{h:02d}:{m:02d}"
    return slot.label or slot.code


def _sort_exam_placements(
    data: ExamImportData, placements: tuple[ExamPlacement, ...]
) -> list[ExamPlacement]:
    day_order = {normalize_key(d): i for i, d in enumerate(effective_exam_days(data))}
    slot_order = {normalize_key(s.code): (s.order, s.code) for s in data.slots}
    return sorted(
        placements,
        key=lambda p: (
            day_order.get(normalize_key(p.day), len(day_order)),
            slot_order.get(normalize_key(p.slot_code), (999999, p.slot_code)),
            p.exam_code,
        ),
    )


def _short_semester_label(semester: str) -> str:
    """Shorten verbose semester names so BDU flat-table 'Sem.' column never wraps mid-word."""
    raw = " ".join((semester or "").strip().split())
    if not raw:
        return "I"
    norm = raw.casefold().rstrip(".")
    mapping = {
        "semester i": "I",
        "semester 1": "I",
        "sem i": "I",
        "sem 1": "I",
        "i": "I",
        "semester ii": "II",
        "semester 2": "II",
        "sem ii": "II",
        "sem 2": "II",
        "ii": "II",
        "semester iii": "III",
        "semester 3": "III",
        "sem iii": "III",
        "sem 3": "III",
        "iii": "III",
        "summer": "Sum.",
        "sum": "Sum.",
        "kiremt": "Sum.",
    }
    if norm in mapping:
        return mapping[norm]
    if norm.startswith("semester "):
        return raw[len("semester ") :].strip() or "I"
    return raw


def _bdu_flat_rows(
    data: ExamImportData, placements: tuple[ExamPlacement, ...]
) -> list[dict[str, object]]:
    """Build BDU flat-table rows grouped by Department -> Year -> Sem. -> Sec."""
    exams_by_code = {normalize_key(e.code): e for e in data.exams}
    slots_by_code = {normalize_key(s.code): s for s in data.slots}
    normal_days = tuple(data.settings.exam_days)
    day_order = {normalize_key(d): i for i, d in enumerate(effective_exam_days(data))}
    slot_order = {normalize_key(s.code): (s.order, s.code) for s in data.slots}
    sem_text = _short_semester_label(data.settings.semester)
    use_eth = bool(data.settings.use_ethiopian_clock)

    rows: list[dict[str, object]] = []
    for p in placements:
        exam = exams_by_code[normalize_key(p.exam_code)]
        slot = slots_by_code.get(normalize_key(p.slot_code))
        date_text = _format_exam_date_text(p.day)
        is_early = is_early_exam_date(p.day, normal_days)
        time_text = _format_exam_time_text(slot, p.slot_code, use_ethiopian=use_eth)
        d_ord = day_order.get(normalize_key(p.day), len(day_order))
        s_ord = slot_order.get(normalize_key(p.slot_code), (999999, p.slot_code))
        sec_list = exam.section_codes or ("",)
        for sc in sec_list:
            sec = data.sections.get(normalize_key(sc))
            dept = (
                (sec.department or sec.program)
                if sec is not None
                else ""
            ) or "General"
            year = sec.year if sec is not None else 1
            sec_lbl = _extract_sec_label(sec, sc)
            rows.append(
                {
                    "department": dept,
                    "year": year,
                    "sem": sem_text,
                    "sec": sec_lbl,
                    "section_code": sec.code if sec is not None else sc,
                    "course_code": exam.course_code,
                    "course_title": exam.course_name,
                    "date": date_text,
                    "is_early_exception": is_early,
                    "time": time_text,
                    "room": p.room_code,
                    "_sort": (dept.casefold(), year, sem_text, sec_lbl.casefold(), sc.casefold(), d_ord, s_ord, exam.course_code),
                }
            )
    rows.sort(key=lambda r: r["_sort"])
    return rows


def export_exam_pdf(
    data: ExamImportData,
    placements: tuple[ExamPlacement, ...],
    *,
    version: int | None = None,
    report: ValidationReport | None = None,
    is_draft: bool = False,
    layout: ExamPdfLayout = "full",
    faculty_name: str | None = None,
) -> bytes:
    """Build BDU-style A4 landscape Exam Schedule PDF (refused if violations > 0).

    Supported ``layout`` values:
      - ``full``: Master Schedule + per-section pages (default)
      - ``bdu``: BDU 9-column flat table grouped by Department / Year / Sem. / Sec
      - ``master``: Master Schedule table only
      - ``sections``: Per-section pages only
    """
    if layout not in {"full", "bdu", "master", "sections"}:
        raise ValueError(f"Unsupported exam PDF layout '{layout}'.")
    if report is not None and not report.ok:
        raise ExportRefused(report)
    checked = validate_exams(data, placements)
    if not checked.ok:
        raise ExportRefused(checked)

    exams_by_code = {normalize_key(e.code): e for e in data.exams}
    slot_labels = {normalize_key(s.code): s.label for s in data.slots}

    title_style = ParagraphStyle(
        "ExamTitle", fontName="Times-Bold", fontSize=14, leading=18, alignment=1
    )
    org_style = ParagraphStyle(
        "ExamOrg", fontName="Times-Bold", fontSize=10, leading=13, alignment=1, textColor=colors.HexColor("#1F3864")
    )
    sub_style = ParagraphStyle(
        "ExamSub", fontName="Times-Bold", fontSize=11, leading=14, alignment=1
    )
    org_header = (
        escape(f"Bahir Dar University — {faculty_name.strip()}")
        if faculty_name and faculty_name.strip()
        else None
    )
    cell_style = ParagraphStyle(
        "ExamCell", fontName="Times-Roman", fontSize=9, leading=11
    )
    cell_center = ParagraphStyle(
        "ExamCellCenter", fontName="Times-Roman", fontSize=9, leading=11, alignment=1
    )
    head_style = ParagraphStyle(
        "ExamHead", fontName="Times-Bold", fontSize=9.5, leading=12
    )
    note_style = ParagraphStyle(
        "ExamNote",
        fontName="Times-Italic",
        fontSize=8.5,
        leading=11,
        alignment=1,
        textColor=colors.HexColor("#7C2D12"),
        spaceAfter=4,
    )
    normal_days_tuple = tuple(data.settings.exam_days)
    earliest_normal = earliest_normal_exam_day(normal_days_tuple)
    early_note_text = (
        f"Exception note: Exams marked '(Early exam)' are officer-approved exceptions "
        f"scheduled before the normal exam period (starting {earliest_normal[0]})."
        if earliest_normal is not None
        else "Exception note: Exams marked '(Early exam)' are officer-approved exceptions scheduled before the normal exam period."
    )

    def _p(text: str, bold: bool = False, center: bool = False) -> Paragraph:
        safe = (
            str(text)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br/>")
        )
        if bold:
            return Paragraph(safe, head_style)
        return Paragraph(safe, cell_center if center else cell_style)

    def _make_table(
        rows: list[list[Paragraph]],
        col_widths: list[float],
        extra_styles: list[tuple] | None = None,
    ) -> Table:
        tbl = Table(rows, colWidths=col_widths, repeatRows=1)
        style_cmds: list[tuple] = [
            ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        if extra_styles:
            style_cmds.extend(extra_styles)
        tbl.setStyle(TableStyle(style_cmds))
        return tbl

    sorted_placements = _sort_exam_placements(data, placements)
    story: list[object] = []

    if layout == "bdu":
        bdu_rows = _bdu_flat_rows(data, placements)
        kind_heading = (
            "Final Examination Schedule (Department / Year / Section)"
            if data.settings.exam_kind == "final"
            else "Mid-Examination Schedule (Department / Year / Section)"
            if data.settings.exam_kind == "mid"
            else "Examination Schedule (Department / Year / Section)"
        )
        story.append(
            _BookmarkFlowable(
                "exam_bdu_all",
                "BDU Exam Schedule",
                group_title="BDU Schedule",
                show_outline=True,
            )
        )
        if org_header:
            story.append(Paragraph(org_header, org_style))
        story.append(Paragraph(data.settings.title, title_style))
        story.append(Paragraph(kind_heading, sub_style))
        if any(bool(item.get("is_early_exception")) for item in bdu_rows):
            story.append(Paragraph(escape(early_note_text), note_style))

        # Group by department so each department starts with a bookmark and clear block spans
        depts_in_order: list[str] = []
        rows_by_dept: dict[str, list[dict[str, object]]] = {}
        for item in bdu_rows:
            d = str(item["department"])
            if d not in rows_by_dept:
                depts_in_order.append(d)
                rows_by_dept[d] = []
            rows_by_dept[d].append(item)

        first_dept = True
        for d_idx, dept_name in enumerate(depts_in_order):
            d_rows = rows_by_dept[dept_name]
            if not first_dept:
                story.append(PageBreak())
                if org_header:
                    story.append(Paragraph(org_header, org_style))
                story.append(Paragraph(data.settings.title, title_style))
                story.append(Paragraph(f"Department: {dept_name}", sub_style))
            bm_key = f"exam_bdu_dept_{d_idx}_{re.sub(r'[^a-z0-9]+', '_', dept_name.lower())}"
            story.append(
                _BookmarkFlowable(
                    bm_key,
                    dept_name,
                    group_title="Departments" if first_dept else None,
                )
            )
            first_dept = False

            tbl_rows: list[list[Paragraph]] = [
                [
                    _p("Department", True),
                    _p("Year", True),
                    _p("Sem.", True),
                    _p("Sec", True),
                    _p("Course Code", True),
                    _p("Course Title", True),
                    _p("Date", True),
                    _p("Time", True),
                    _p("Room", True),
                ]
            ]
            span_styles: list[tuple] = []
            block_start = 1
            prev_group: tuple | None = None
            for idx_r, item in enumerate(d_rows, start=1):
                grp = (item["department"], item["year"], item["sem"], item["section_code"])
                if prev_group is not None and grp != prev_group:
                    if idx_r - 1 > block_start:
                        for c_i in range(4):
                            span_styles.append(("SPAN", (c_i, block_start), (c_i, idx_r - 1)))
                    block_start = idx_r
                prev_group = grp
                is_early_row = bool(item.get("is_early_exception"))
                date_disp = (
                    f"{item['date']}\n(Early exam)" if is_early_row else str(item["date"])
                )
                if is_early_row:
                    span_styles.append(
                        ("BACKGROUND", (6, idx_r), (6, idx_r), colors.HexColor("#FEF3C7"))
                    )
                tbl_rows.append(
                    [
                        _p(str(item["department"]) if idx_r == block_start else ""),
                        _p(str(item["year"]) if idx_r == block_start else "", center=True),
                        _p(str(item["sem"]) if idx_r == block_start else "", center=True),
                        _p(str(item["sec"]) if idx_r == block_start else "", center=True),
                        _p(str(item["course_code"])),
                        _p(str(item["course_title"])),
                        _p(date_disp, center=True),
                        _p(str(item["time"]), center=True),
                        _p(str(item["room"]), center=True),
                    ]
                )
            if len(d_rows) > block_start:
                for c_i in range(4):
                    span_styles.append(("SPAN", (c_i, block_start), (c_i, len(d_rows))))

            story.append(
                _make_table(
                    tbl_rows,
                    [95, 36, 40, 42, 82, 235, 78, 62, 130],
                    extra_styles=span_styles,
                )
            )

    if layout in {"full", "master"}:
        story.extend(
            [
                _BookmarkFlowable(
                    "exam_master_all",
                    "All Exams",
                    group_title="Master Schedule",
                    show_outline=True,
                ),
                *([Paragraph(org_header, org_style)] if org_header else []),
                Paragraph(data.settings.title, title_style),
                Paragraph("Master Examination Schedule", sub_style),
            ]
        )
        has_master_early = any(
            is_early_exam_date(p.day, normal_days_tuple) for p in sorted_placements
        )
        if has_master_early:
            story.append(Paragraph(escape(early_note_text), note_style))
        show_master_invigilators = any(
            str(inv).strip()
            for p in sorted_placements
            for inv in exams_by_code[normalize_key(p.exam_code)].invigilators
        )
        master_header = [
            _p("Day", True),
            _p("Time Slot", True),
            _p("Course", True),
            _p("Section(s)", True),
            _p("Common", True),
            _p("Room", True),
        ]
        if show_master_invigilators:
            master_header.append(_p("Invigilator(s)", True))
        master_rows = [master_header]
        master_extra_styles: list[tuple] = []
        for idx_m, p in enumerate(sorted_placements, start=1):
            exam = exams_by_code[normalize_key(p.exam_code)]
            is_early = is_early_exam_date(p.day, normal_days_tuple)
            if is_early:
                master_extra_styles.append(
                    ("BACKGROUND", (0, idx_m), (0, idx_m), colors.HexColor("#FEF3C7"))
                )
            row_cells = [
                _p(f"{p.day}\n(Early exam)" if is_early else p.day),
                _p(slot_labels.get(normalize_key(p.slot_code), p.slot_code)),
                _p(f"{exam.course_code} — {exam.course_name}"),
                _p(", ".join(exam.section_codes)),
                _p(exam.common_group or "—"),
                _p(p.room_code),
            ]
            if show_master_invigilators:
                row_cells.append(_p(", ".join(exam.invigilators) or "—"))
            master_rows.append(row_cells)
        master_widths = (
            [85, 105, 210, 82, 123, 75, 120]
            if show_master_invigilators
            else [90, 110, 290, 92, 138, 80]
        )
        story.append(_make_table(master_rows, master_widths, extra_styles=master_extra_styles))

    if layout in {"full", "sections"}:
        first_section_bookmark = True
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
            if story:
                story.append(PageBreak())
            bm_key = f"exam_sec_{re.sub(r'[^a-z0-9]+', '_', sec_key)}"
            story.append(
                _BookmarkFlowable(
                    bm_key,
                    section.display_name or section.code,
                    group_title="Sections" if first_section_bookmark else None,
                    show_outline=(layout == "sections" and first_section_bookmark),
                )
            )
            first_section_bookmark = False
            if org_header:
                story.append(Paragraph(org_header, org_style))
            story.append(Paragraph(data.settings.title, title_style))
            story.append(Paragraph(f"Section: {section.display_name}", sub_style))
            if any(is_early_exam_date(p.day, normal_days_tuple) for p in sec_items):
                story.append(Paragraph(escape(early_note_text), note_style))
            show_sec_invigilators = any(
                str(inv).strip()
                for p in sec_items
                for inv in exams_by_code[normalize_key(p.exam_code)].invigilators
            )
            sec_header = [
                _p("Day", True),
                _p("Time Slot", True),
                _p("Course", True),
                _p("Room", True),
            ]
            if show_sec_invigilators:
                sec_header.append(_p("Invigilator(s)", True))
            sec_rows = [sec_header]
            sec_extra_styles: list[tuple] = []
            for idx_s, p in enumerate(sec_items, start=1):
                exam = exams_by_code[normalize_key(p.exam_code)]
                is_early = is_early_exam_date(p.day, normal_days_tuple)
                if is_early:
                    sec_extra_styles.append(
                        ("BACKGROUND", (0, idx_s), (0, idx_s), colors.HexColor("#FEF3C7"))
                    )
                row_cells = [
                    _p(f"{p.day}\n(Early exam)" if is_early else p.day),
                    _p(slot_labels.get(normalize_key(p.slot_code), p.slot_code)),
                    _p(f"{exam.course_code} — {exam.course_name}"),
                    _p(p.room_code),
                ]
                if show_sec_invigilators:
                    row_cells.append(_p(", ".join(exam.invigilators) or "—"))
                sec_rows.append(row_cells)
            sec_widths = (
                [110, 140, 310, 100, 140]
                if show_sec_invigilators
                else [110, 140, 450, 100]
            )
            story.append(_make_table(sec_rows, sec_widths, extra_styles=sec_extra_styles))

    if not story:
        if org_header:
            story.append(Paragraph(org_header, org_style))
        story.append(Paragraph(data.settings.title, title_style))
        story.append(Paragraph("No scheduled exams.", sub_style))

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
    generated_dual = _dual_generated_date()
    version_tag = f" | Version {version}" if version is not None else ""

    page_w, page_h = landscape(A4)

    def footer(canvas, document) -> None:
        canvas.saveState()
        if is_draft:
            canvas.saveState()
            canvas.translate(page_w / 2, page_h / 2)
            canvas.rotate(30)
            canvas.setFillColor(colors.HexColor("#9CA3AF"))
            if hasattr(canvas, "setFillAlpha"):
                canvas.setFillAlpha(0.08)
            canvas.setFont("Helvetica-Bold", 72)
            canvas.drawCentredString(0, -24, "DRAFT")
            canvas.restoreState()

            badge_w = 48.0
            badge_h = 13.0
            badge_x = page_w - 20.0 - badge_w
            badge_y = page_h - 22.0 - badge_h + 4.0
            canvas.setStrokeColor(colors.HexColor("#6B7280"))
            canvas.setLineWidth(0.6)
            canvas.roundRect(badge_x, badge_y, badge_w, badge_h, 2.0, stroke=1, fill=0)
            canvas.setFillColor(colors.HexColor("#6B7280"))
            canvas.setFont("Helvetica-Bold", 8)
            canvas.drawCentredString(badge_x + badge_w / 2, badge_y + 3.5, "DRAFT")

        canvas.setFillColor(colors.black)
        canvas.setFont("Times-Roman", 7.5)
        canvas.drawString(
            20, 10, f"Generated {generated_dual}{version_tag} · Approved (0 violations)"
        )
        canvas.drawRightString(page_w - 20, 10, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


def export_exam_excel(
    data: ExamImportData,
    placements: tuple[ExamPlacement, ...],
    *,
    version: int | None = None,
    report: ValidationReport | None = None,
    layout: ExamExcelLayout = "master",
    faculty_name: str | None = None,
) -> bytes:
    """Export validated exam schedule to Excel (refused if violations > 0).

    Supported ``layout`` values:
      - ``master``: 9-column master schedule sorted by day/slot/exam (default)
      - ``bdu``: BDU official flat table (Department, Year, Sem., Sec, Course Code,
        Course Title, Date, Time, Room) with merged group cells and text Ethiopian dates.
    """
    if layout not in {"master", "bdu"}:
        raise ValueError(f"Unsupported exam Excel layout '{layout}'.")
    if report is not None and not report.ok:
        raise ExportRefused(report)
    checked = validate_exams(data, placements)
    if not checked.ok:
        raise ExportRefused(checked)

    wb = Workbook()
    org_prefix = (
        f"Bahir Dar University — {faculty_name.strip()} — "
        if faculty_name and faculty_name.strip()
        else ""
    )
    wb.properties.title = (
        f"{org_prefix}{data.settings.title} Version {version}"
        if version is not None
        else f"{org_prefix}{data.settings.title}"
    )
    ws = wb.active

    if layout == "bdu":
        ws.title = "BDU Exam Schedule"
        headers = [
            "Department",
            "Year",
            "Sem.",
            "Sec",
            "Course Code",
            "Course Title",
            "Date",
            "Time",
            "Room",
        ]
        ws.append(headers)
        header_fill = PatternFill("solid", fgColor="1F3864")
        header_font = Font(bold=True, color="FFFFFF")
        thin_side = Side(style="thin", color="BFBFBF")
        cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        for col_idx in range(1, 10):
            c = ws.cell(1, col_idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = cell_border

        bdu_rows = _bdu_flat_rows(data, placements)
        block_start = 2
        prev_group: tuple | None = None

        for offset, item in enumerate(bdu_rows):
            r_num = 2 + offset
            grp = (item["department"], item["year"], item["sem"], item["section_code"])
            is_new_group = prev_group is None or grp != prev_group
            if prev_group is not None and is_new_group:
                if r_num - 1 > block_start:
                    for col_i in (1, 2, 3, 4):
                        ws.merge_cells(
                            start_row=block_start,
                            start_column=col_i,
                            end_row=r_num - 1,
                            end_column=col_i,
                        )
                block_start = r_num
            prev_group = grp

            date_cell_val = (
                f"{item['date']} (Early exam)"
                if item.get("is_early_exception")
                else str(item["date"])
            )
            ws.append(
                [
                    item["department"] if is_new_group else None,
                    item["year"] if is_new_group else None,
                    item["sem"] if is_new_group else None,
                    item["sec"] if is_new_group else None,
                    item["course_code"],
                    item["course_title"],
                    date_cell_val,
                    str(item["time"]),
                    item["room"],
                ]
            )
            # Explicitly force Ethiopian Date & Time cells as TEXT ('@') so Excel cannot auto-swap
            c_date = ws.cell(r_num, 7)
            c_date.data_type = "s"
            c_date.number_format = "@"
            c_time = ws.cell(r_num, 8)
            c_time.data_type = "s"
            c_time.number_format = "@"

            for col_i in range(1, 10):
                cell = ws.cell(r_num, col_i)
                cell.border = cell_border
                if col_i in (1, 2, 3, 4, 7, 8, 9):
                    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        last_data_row = 1 + len(bdu_rows)
        if bdu_rows and last_data_row > block_start:
            for col_i in (1, 2, 3, 4):
                ws.merge_cells(
                    start_row=block_start,
                    start_column=col_i,
                    end_row=last_data_row,
                    end_column=col_i,
                )

        # Dual Ethiopian/Gregorian generation footer row
        footer_row = last_data_row + 2
        version_tag = f" | Version {version}" if version is not None else ""
        org_footer = (
            f"Bahir Dar University — {faculty_name.strip()} · "
            if faculty_name and faculty_name.strip()
            else ""
        )
        ws.cell(
            footer_row,
            1,
            f"{org_footer}Generated {_dual_generated_date()}{version_tag} · Approved (0 violations)",
        )
        ws.cell(footer_row, 1).font = Font(italic=True, size=9, color="4B5563")

        widths = [18, 8, 8, 8, 14, 34, 14, 10, 16]
        for col_idx, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(col_idx)].width = w
    else:
        exams_by_code = {normalize_key(e.code): e for e in data.exams}
        slot_labels = {normalize_key(s.code): s.label for s in data.slots}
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
        normal_days_tuple = tuple(data.settings.exam_days)
        sorted_placements = _sort_exam_placements(data, placements)
        for idx, p in enumerate(sorted_placements, start=2):
            exam = exams_by_code[normalize_key(p.exam_code)]
            day_cell_val = (
                f"{p.day} (Early exam)"
                if is_early_exam_date(p.day, normal_days_tuple)
                else p.day
            )
            ws.append(
                [
                    day_cell_val,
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
            c_day = ws.cell(idx, 1)
            c_day.data_type = "s"
            c_day.number_format = "@"
        for col_idx in range(1, 10):
            ws.cell(1, col_idx).font = Font(bold=True)
            ws.column_dimensions[get_column_letter(col_idx)].width = 18

        footer_row = len(sorted_placements) + 3
        version_tag = f" | Version {version}" if version is not None else ""
        org_footer = (
            f"Bahir Dar University — {faculty_name.strip()} · "
            if faculty_name and faculty_name.strip()
            else ""
        )
        ws.cell(
            footer_row,
            1,
            f"{org_footer}Master Exam Schedule · Generated {_dual_generated_date()}{version_tag} · Approved (0 violations)",
        )
        ws.cell(footer_row, 1).font = Font(italic=True, size=9, color="4B5563")

    output = BytesIO()
    wb.save(output)
    return output.getvalue()
