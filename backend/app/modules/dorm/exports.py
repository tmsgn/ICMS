"""Exports: the portal sheet, the unplaced report and the notice-board PDF (spec §12)."""

from __future__ import annotations

import io
from typing import Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from .allocator import natural_key
from .models import DormAllocation, DormCycle
from .service import _cycle_students, _Inventory, list_unplaced

# TODO(rule): replace with the student portal's import template once ICT provides it.
PORTAL_COLUMNS = ("student_id", "full_name", "sex", "batch", "department", "block", "room", "bed")
UNPLACED_COLUMNS = ("student_id", "full_name", "sex", "batch", "department", "reason")
_SEX_WORD = {"M": "Male", "F": "Female"}


def _placements(db: Session, cycle: DormCycle, block_ids: set[int] | None = None) -> list[dict[str, Any]]:
    """One dict per placement, ordered by block (office order), then room and bed (natural order)."""
    inv = _Inventory(db)
    people = {cs.id: (cs, st) for cs, st in _cycle_students(db, cycle)}
    rows = []
    for alloc in db.scalars(select(DormAllocation).where(DormAllocation.cycle_id == cycle.id)):
        bed = inv.beds[alloc.bed_id]
        room, block = inv.room_of(bed), inv.block_of(bed)
        if block_ids is not None and block.id not in block_ids:
            continue
        cs, st = people[alloc.cycle_student_id]
        rows.append({"student_id": st.student_id, "full_name": st.full_name or "", "sex": cs.sex,
                     "batch": cs.batch, "department": cs.department, "block": block.code, "room": room.code,
                     "bed": bed.label, "_block": block, "_key": (block.sort_order, natural_key(block.code),
                                                                  block.id, natural_key(room.code),
                                                                  natural_key(bed.label))})
    return sorted(rows, key=lambda r: r["_key"])


def _xlsx(title: str, columns: tuple[str, ...], rows: list[dict[str, Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(list(columns))
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append([row.get(c) for c in columns])
        for cell in ws[ws.max_row]:
            # openpyxl would store "=..." as a live formula; keep imported text as text
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.data_type = "s"
    ws.freeze_panes = "A2"
    for i, column in enumerate(columns, start=1):
        width = max([len(column)] + [len(str(r.get(column) or "")) for r in rows]) + 2
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(width, 45)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_portal_xlsx(db: Session, cycle: DormCycle) -> bytes:
    return _xlsx("placements", PORTAL_COLUMNS, _placements(db, cycle))


def export_unplaced_xlsx(db: Session, cycle: DormCycle) -> bytes:
    return _xlsx("unplaced", UNPLACED_COLUMNS, list_unplaced(db, cycle))


def export_notice_board_pdf(db: Session, cycle: DormCycle, block_ids: set[int] | None = None) -> bytes:
    """One section per block, rooms in order, occupants' ID, name and department.

    Built uncompressed and invariant so the text can be checked in tests.
    TODO(rule): Helvetica has no Ethiopic glyphs; if names in Ge'ez script are used, register a
    Unicode TTF font here.
    """
    styles = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, invariant=1, pageCompression=0, title=f"Dorm placements - {cycle.name}",
                            leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm)
    story: list[Any] = []
    by_block: dict[int, list[dict[str, Any]]] = {}
    blocks = {}
    for row in _placements(db, cycle, block_ids):
        by_block.setdefault(row["_block"].id, []).append(row)
        blocks[row["_block"].id] = row["_block"]
    if not by_block:
        story.append(Paragraph(f"{escape(cycle.name)}: no placements to show.", styles["Heading2"]))
    for i, block_id in enumerate(by_block):
        block = blocks[block_id]
        if i:
            story.append(PageBreak())
        # Paragraph parses markup: escape free text (a cycle named "2019 <b" would crash the build)
        story.append(Paragraph(f"Block {escape(block.code)} - {_SEX_WORD.get(block.sex, block.sex)} - "
                               f"{escape(cycle.name)}",
                               styles["Heading1"]))
        rooms: dict[str, list[dict[str, Any]]] = {}
        for row in by_block[block_id]:
            rooms.setdefault(row["room"], []).append(row)
        for room_code, occupants in rooms.items():
            story.append(Paragraph(f"Room {escape(room_code)}", styles["Heading3"]))
            data = [["Bed", "Student ID", "Name", "Department"]] + [
                [r["bed"], r["student_id"], r["full_name"], r["department"]] for r in occupants]
            table = Table(data, colWidths=[15 * mm, 35 * mm, 70 * mm, 60 * mm], repeatRows=1)
            table.setStyle(TableStyle([
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8edf3")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story.append(table)
            story.append(Spacer(1, 4 * mm))
    doc.build(story)
    return buf.getvalue()
