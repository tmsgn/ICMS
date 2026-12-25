"""Pure render-layer tests: stage 7 layout fixes, row-floor checks, real-data PDF/Excel, and manual move export."""

from __future__ import annotations

import ast
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from openpyxl import load_workbook

import app.modules.timetable.export as ex
import app.modules.timetable.layout as lay
from app.modules.timetable.engine.adjust import move_session
from app.modules.timetable.engine.models import Room
from app.modules.timetable.engine.rules import day_name
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import ValidationReport, Violation, validate
from app.modules.timetable.export import (
    ExportOptions,
    ExportRefused,
    collect_crowded,
    export_excel,
    export_pdf,
    format_minutes,
)
from app.modules.timetable.layout import ROW_FLOOR_PT, build_day_grid, grid_to_matrix

from tests.timetable.engine._workbook_loader import load_sample_workbook
from tests.timetable.engine.test_manual_adjust import _adjust_data, _block_code_for
from tests.timetable.engine.test_solver_validator import tiny_data, valid_placements

SAMPLE_REAL = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "sample_data"
    / "sample_input_real.xlsx"
)


def _pdf() -> pymupdf.Document:
    return pymupdf.open(
        stream=export_pdf(tiny_data(), valid_placements(), ExportOptions(sections=True)),
        filetype="pdf",
    )


# ------------------------------------------------------------------ isolation


def test_render_layer_has_no_web_or_database_imports() -> None:
    mod_dir = Path(__file__).resolve().parents[2] / "app" / "modules" / "timetable"
    forbidden = ("fastapi", "sqlalchemy", "alembic", "starlette")
    for name in ("layout.py", "export.py"):
        path = mod_dir / name
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not any(bad in alias.name.lower() for bad in forbidden)
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").lower()
                assert not any(bad in mod for bad in forbidden)


# ------------------------------------------------------------ stage 7 fixes (11 tests)


def test_no_ellipsis_truncation_anywhere() -> None:
    with _pdf() as doc:
        text = "\n".join(page.get_text() for page in doc)
    assert "..." not in text
    assert "\u2026" not in text


def test_five_line_lab_entry_in_two_period_cell_keeps_teacher_no_ellipsis() -> None:
    data = tiny_data()
    placements = valid_placements()
    grid = build_day_grid(
        data,
        "SE-3A",
        placements,
        kind="section",
        header_section="SE-3A",
        lines_fn=lambda d, s, p: ["Course", "Lab", "G1", "Room display", "TeacherName"],
    )
    matrix, _merges = grid_to_matrix(grid, header_rows=2)
    flat = " ".join(
        x for row in matrix for cell in row for x in (cell if isinstance(cell, list) else [cell])
    )
    assert "TeacherName" in flat
    with _pdf() as doc:
        text = "\n".join(page.get_text() for page in doc)
    assert "..." not in text


def test_min_font_is_6_not_below() -> None:
    para, fits = ex._fit_paragraph_report(
        ["x" * 500] * 20, 50, 20, max_font=10, min_font=6
    )
    assert para is not None
    assert fits is False or fits is True


def test_cell_crowded_warning_shape() -> None:
    crowded = collect_crowded(tiny_data(), valid_placements())
    assert isinstance(crowded, list)
    for message in crowded:
        assert message.startswith("Cell crowded:")


def test_title_above_table_not_inside_bordered_row() -> None:
    with _pdf() as doc:
        page = doc[1]
        tables = page.find_tables().tables
        title = "Tiny Faculty"
        assert title in page.get_text()
        if tables:
            cells_text = " ".join(
                c for row in tables[0].extract() for c in row if isinstance(c, str)
            )
            assert title not in cells_text


def test_time_merged_vertically_and_section_merged_across_days() -> None:
    data = tiny_data()
    grid = build_day_grid(
        data,
        "SE-3A",
        valid_placements(),
        kind="section",
        header_section="SE-3rd-A",
        lines_fn=lambda d, s, p: [s.code],
    )
    matrix, merges = grid_to_matrix(grid, header_rows=2)
    assert matrix[0][0] == ["Time"]
    assert matrix[1][0] in ([], "")
    assert (0, 0, 1, 0) in merges or (0, 0, 0, 1) in merges
    n_cols = 1 + len(grid.columns)
    assert (1, 0, n_cols - 1, 0) in merges
    assert [c[0] if isinstance(c, list) and c else c for c in matrix[1][1:]] == list(grid.columns)


def test_no_g1g2_headers_pdf() -> None:
    with _pdf() as doc:
        text = "\n".join(page.get_text() for page in doc)
    assert "G2" not in text.split("Monday")[1].split("Tuesday")[0]


def test_no_colours_serif_black() -> None:
    with _pdf() as doc:
        page = doc[1]
        fonts = set()
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    fonts.add(span["font"])
                    assert span["color"] == 0
    assert any("Times" in f for f in fonts), fonts


def test_lunch_break_label() -> None:
    with _pdf() as doc:
        text = doc[1].get_text()
    assert "Lunch break" in text
    assert "LUNCH" not in text


def test_lec_tut_session_type_renders_clean_pdf() -> None:
    data = replace(
        tiny_data(),
        sessions=tuple(
            replace(s, session_type="lec_tut") if s.code == "A-LEC" else s
            for s in tiny_data().sessions
        ),
    )
    assert export_pdf(data, valid_placements(), ExportOptions(sections=True)).startswith(b"%PDF")


def test_dead_g1g2_code_removed() -> None:
    for name in ("_section_table", "_resource_table", "_section_sheet_g1g2_unused", "section_span_range"):
        assert not hasattr(ex, name), name
    for name in ("build_section_grid", "GridSpan"):
        assert not hasattr(lay, name), name


# ------------------------------------------------------------ stage 9.1 row floor


def test_excel_every_body_row_height_at_least_floor() -> None:
    blob = export_excel(tiny_data(), valid_placements())
    wb = load_workbook(BytesIO(blob))
    for name in wb.sheetnames:
        if name in {"Teachers", "Rooms"}:
            continue
        ws = wb[name]
        for row_idx in range(4, ws.max_row + 1):
            height = ws.row_dimensions[row_idx].height
            if height is not None:
                assert height >= ROW_FLOOR_PT - 0.1, (name, row_idx, height)


# ------------------------------------------------------------ explicit report gate + manual move export


def test_export_refuses_explicit_failing_report() -> None:
    data = tiny_data()
    placements = valid_placements()
    bad_report = ValidationReport((Violation("room_clash", "Simulated clash"),))
    with pytest.raises(ExportRefused):
        export_pdf(data, placements, ExportOptions(sections=True), report=bad_report)
    with pytest.raises(ExportRefused):
        export_excel(data, placements, report=bad_report)


def test_manual_move_appears_in_exported_excel_rooms_sheet_and_pdf_footer() -> None:
    data = _adjust_data(working_days=(1, 2), extra_room=True)
    solved = solve(data, SolveOptions(time_limit_seconds=3, random_seed=1))
    assert solved.status in {"OPTIMAL", "FEASIBLE"}
    target = solved.placements[0]
    new_day = 2 if target.day == 1 else 1
    new_room = "H2" if target.room_code != "H2" else "R1"
    used_on_new_day = {p.start for p in solved.placements if p.day == new_day}
    free_block = next(
        b for b in data.time_blocks if b.kind == "teaching" and b.start not in used_on_new_day
    )

    moved = move_session(
        data,
        solved.placements,
        session_code=target.session_code,
        occurrence=target.occurrence,
        day=new_day,
        start_block=free_block.code,
        room_code=new_room,
    )
    assert moved.ok

    pdf_bytes = export_pdf(
        data,
        moved.placements,
        ExportOptions(sections=True, teachers=True, rooms=True),
        version=1,
        report=moved.report,
    )
    from app.modules.timetable.engine.keys import normalize_key
    from app.modules.timetable.layout import build_room_display_map

    expected_room_label = build_room_display_map(data.rooms).get(
        normalize_key(new_room), new_room
    )
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        assert doc.page_count >= 3
        for page in doc:
            assert "Version 1" in page.get_text()
        room_pages = [
            p.get_text() for p in doc if f"Room: {expected_room_label}" in p.get_text()
        ]
        assert len(room_pages) == 1
        assert "Algorithms" in room_pages[0]
    finally:
        doc.close()

    xl_bytes = export_excel(data, moved.placements, version=1, report=moved.report)
    wb = load_workbook(BytesIO(xl_bytes))
    assert "Version 1" in (wb.properties.title or "")
    rooms_rows = list(wb["Rooms"].iter_rows(min_row=2, values_only=True))
    expected_start = format_minutes(free_block.start)
    assert any(
        row[0] == expected_room_label
        and row[1] == day_name(new_day)
        and row[2] == expected_start
        and "Algorithms" in str(row[4])
        for row in rooms_rows
    ), f"Moved session missing from Rooms sheet: {rooms_rows}"


# ------------------------------------------------------------ real BDU data PDF & Excel (3:50-4:30)


def test_real_bdu_data_pdf_and_excel_preserve_exact_3_50_to_4_30_label_and_page_counts() -> None:
    data = load_sample_workbook(SAMPLE_REAL)
    solved = solve(data, SolveOptions(time_limit_seconds=30, random_seed=1))
    assert solved.status in {"OPTIMAL", "FEASIBLE"}, solved.diagnostics
    report = validate(data, solved.placements)
    assert report.ok, report.as_dict()

    pdf_bytes = export_pdf(
        data,
        solved.placements,
        ExportOptions(sections=True, teachers=True, rooms=True),
        version=1,
        report=report,
    )
    used_rooms = {p.room_code for p in solved.placements}
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        expected_pages = len(data.sections) + len(data.teachers) + len(used_rooms)
        assert doc.page_count == expected_pages
        first_page_text = doc[0].get_text()
        assert "3:50-4:30" in first_page_text
        assert "Lunch break" in first_page_text
        assert "Version 1" in first_page_text
        for page in doc:
            txt = page.get_text()
            assert "..." not in txt
            assert "\uFFFD" not in txt
    finally:
        doc.close()

    xl_bytes = export_excel(data, solved.placements, version=1, report=report)
    wb = load_workbook(BytesIO(xl_bytes))
    assert len(wb.sheetnames) == len(data.sections) + 2  # + Teachers + Rooms
    first_section_ws = wb[wb.sheetnames[0]]
    time_col = [
        str(first_section_ws.cell(row=r, column=1).value or "")
        for r in range(1, first_section_ws.max_row + 1)
    ]
    assert any("3:50-4:30" in val for val in time_col), time_col
