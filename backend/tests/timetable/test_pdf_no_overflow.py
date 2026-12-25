"""Automated PDF bounding-box overflow verification across all 3 faculty archetypes.

Verifies on EVERY page of scope='full' (Sections, Teachers, Rooms):
- Zero text spans cross any horizontal or vertical table border (<= 0.75 pt stroke tolerance).
- Zero text spans extend outside the outer table rectangle.
- Exactly 1 landscape page per entity (no accidental table splits).
- Single-period crowded cells retain course name, room, and teacher text (no truncation/dropping).

All synthetic fixtures use generic non-real names only.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

from app.modules.timetable.engine.keys import normalize_key
from app.modules.timetable.engine.models import (
    Course,
    ImportData,
    Placement,
    Room,
    Section,
    Session,
    Settings,
    Teacher,
    TimeBlock,
)
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import validate
from app.modules.timetable.export import ExportOptions, export_pdf
from app.modules.timetable.importer import read_workbook

SAMPLE_COMPUTING = (
    Path(__file__).resolve().parents[3] / "docs" / "sample_data" / "sample_input_real.xlsx"
)
BORDER_TOL = 0.75


def _assert_no_pdf_border_overflow(
    blob: bytes,
    *,
    expected_pages: int,
    label: str,
) -> list[str]:
    """Assert zero text spans cross any drawn table border and return per-page text."""
    page_texts: list[str] = []
    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        assert doc.page_count == expected_pages, (
            f"{label}: expected {expected_pages} pages (1 per entity), got {doc.page_count}"
        )
        violations: list[str] = []
        for pno, page in enumerate(doc):
            assert page.rect.width > page.rect.height, f"{label} p{pno + 1}: not landscape"
            page_texts.append(page.get_text())

            drawings = page.get_drawings()
            long_h_ys: list[float] = []
            v_xs: list[float] = []
            for d in drawings:
                for item in d["items"]:
                    if item[0] == "l":
                        p1, p2 = item[1], item[2]
                        if abs(p1.y - p2.y) < 0.5 and abs(p1.x - p2.x) > 200:
                            long_h_ys.append(p1.y)
                        elif abs(p1.x - p2.x) < 0.5 and abs(p1.y - p2.y) > 10:
                            v_xs.append(p1.x)
                    elif item[0] == "re":
                        rr = item[1]
                        if rr.width > 200 and rr.height > 8:
                            long_h_ys.extend([rr.y0, rr.y1])
                        if rr.height > 10 and rr.width > 8:
                            v_xs.extend([rr.x0, rr.x1])

            assert long_h_ys and v_xs, f"{label} p{pno + 1}: could not detect table grid lines"
            y_top, y_bot = min(long_h_ys), max(long_h_ys)
            x_min, x_max = min(v_xs), max(v_xs)

            h_segs: list[tuple[float, float, float]] = []
            v_segs: list[tuple[float, float, float]] = []
            for d in drawings:
                for item in d["items"]:
                    if item[0] == "l":
                        p1, p2 = item[1], item[2]
                        if abs(p1.y - p2.y) < 0.5 and abs(p1.x - p2.x) > 20:
                            if y_top - 1.0 <= p1.y <= y_bot + 1.0:
                                h_segs.append((min(p1.x, p2.x), max(p1.x, p2.x), p1.y))
                        elif abs(p1.x - p2.x) < 0.5 and abs(p1.y - p2.y) > 8:
                            if x_min - 1.0 <= p1.x <= x_max + 1.0:
                                v_segs.append((p1.x, min(p1.y, p2.y), max(p1.y, p2.y)))
                    elif item[0] == "re":
                        rr = item[1]
                        if rr.width > 20 and rr.height > 8 and y_top - 1.0 <= rr.y0 and rr.y1 <= y_bot + 1.0:
                            h_segs.append((rr.x0, rr.x1, rr.y0))
                            h_segs.append((rr.x0, rr.x1, rr.y1))
                            v_segs.append((rr.x0, rr.y0, rr.y1))
                            v_segs.append((rr.x1, rr.y0, rr.y1))

            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        txt = span["text"].strip()
                        if not txt or txt == "DRAFT":
                            continue
                        sx0, sy0, sx1, sy1 = span["bbox"]
                        # Skip title above table and footer below table.
                        if sy1 < y_top - 1.0 or sy0 > y_bot + 1.0:
                            continue
                        if (
                            sx0 < x_min - BORDER_TOL
                            or sx1 > x_max + BORDER_TOL
                            or sy0 < y_top - BORDER_TOL
                            or sy1 > y_bot + BORDER_TOL
                        ):
                            violations.append(
                                f"p{pno + 1} OUTER {txt!r} bbox=({sx0:.1f},{sy0:.1f},{sx1:.1f},{sy1:.1f}) "
                                f"table=({x_min:.1f},{y_top:.1f},{x_max:.1f},{y_bot:.1f})"
                            )
                            continue
                        cx = (sx0 + sx1) / 2.0
                        cy = (sy0 + sy1) / 2.0
                        for hx0, hx1, hy in h_segs:
                            if hx0 - 0.5 <= cx <= hx1 + 0.5 and sy0 + BORDER_TOL < hy < sy1 - BORDER_TOL:
                                violations.append(
                                    f"p{pno + 1} H-BORDER@{hy:.1f} {txt!r} "
                                    f"y=({sy0:.1f},{sy1:.1f}) size={span['size']:.1f}"
                                )
                                break
                        for vx, vy0, vy1 in v_segs:
                            if vy0 - 0.5 <= cy <= vy1 + 0.5 and sx0 + BORDER_TOL < vx < sx1 - BORDER_TOL:
                                violations.append(
                                    f"p{pno + 1} V-BORDER@{vx:.1f} {txt!r} "
                                    f"x=({sx0:.1f},{sx1:.1f}) size={span['size']:.1f}"
                                )
                                break

        assert not violations, (
            f"{label}: {len(violations)} border crossing(s):\n  " + "\n  ".join(violations[:25])
        )
    return page_texts


def _synthetic_civil_water_6day_data() -> ImportData:
    """Synthetic 6-day Mon-Sat engineering fixture with band mode + long 1-period tutorials."""
    settings = Settings(
        title="Civil and Water Engineering Weekly Timetable",
        working_days=(1, 2, 3, 4, 5, 6),
        ethiopian_time_labels=True,
        band_mode=True,
        allow_single_period_in_band_mode=True,
        solver_time_limit_seconds=20,
        random_seed=1,
    )
    blocks = (
        TimeBlock("P1", 480, 540, "teaching", 2, band=1),
        TimeBlock("P2", 540, 600, "teaching", 3, band=1),
        TimeBlock("P3", 600, 660, "teaching", 4, band=2),
        TimeBlock("P4", 660, 720, "teaching", 5, band=2),
        TimeBlock("P5", 720, 780, "teaching", 6, band=2),
        TimeBlock("LUNCH", 780, 840, "lunch", 7),
        TimeBlock("P6", 840, 900, "teaching", 8, band=3),
        TimeBlock("P7", 900, 960, "teaching", 9, band=3),
        TimeBlock("P8", 960, 1020, "teaching", 10, band=3),
    )
    teachers = {
        normalize_key("Eng Instructor One Longname"): Teacher(
            "Eng Instructor One Longname", "Lecturer", (1, 2, 3, 4, 5, 6), None, None, 240, 1200, 2
        ),
        normalize_key("Dr. Eng Instructor Two"): Teacher(
            "Dr. Eng Instructor Two", "Dr.", (1, 2, 3, 4, 5, 6), None, None, 240, 1200, 3
        ),
        normalize_key("Eng Instructor Three"): Teacher(
            "Eng Instructor Three", "Lecturer", (1, 2, 3, 4, 5, 6), None, None, 240, 1200, 4
        ),
    }
    rooms = {
        normalize_key("NDB-201"): Room(
            "NDB-201", "Block NDB", 60, "lecture_hall", (), 2,
            display_name="Civil Main Lecture Hall NDB-201",
            room_types=("lecture_hall", "tutorial_room"),
        ),
        normalize_key("KOR-DUAL-1"): Room(
            "KOR-DUAL-1", "Korea Complex", 40, "hydraulics_lab", (), 3,
            display_name="Korea Dual-Use Hydraulics & Materials Lab",
            room_types=("hydraulics_lab", "lecture_hall"),
        ),
    }
    sections = {
        normalize_key("CE-2A"): Section(
            "CE-2A", "Regular", "CE", 2, 50, 25, 25, 2, display_name="CE 2nd A", home_room="NDB-201"
        ),
        normalize_key("CE-5A"): Section(
            "CE-5A", "Regular", "CE", 5, 45, 22, 23, 3, display_name="CE 5th A", home_room="NDB-201"
        ),
    }
    courses = {
        normalize_key("CENG201"): Course("CENG201", "Engineering Mechanics I (Statics)", 3, 2),
        normalize_key("CENG501"): Course("CENG501", "Construction Management", 3, 3),
        normalize_key("CENG205"): Course("CENG205", "Hydraulics and Fluid Mechanics", 4, 4),
    }
    sessions = (
        # Single-period long-title tutorials inside multi-period bands (classic overflow trigger)
        Session(
            "CENG201-TUT", "CENG201", "Engineering Mechanics I (Statics) (Tut)",
            "tutorial", 1, 1, "whole_section", ("CE-2A",), None,
            ("Eng Instructor One Longname",), 50, "tutorial_room", (), 2,
        ),
        Session(
            "CENG201-LEC", "CENG201", "Engineering Mechanics I (Statics)",
            "lecture", 1, 2, "whole_section", ("CE-2A",), None,
            ("Eng Instructor One Longname",), 50, "lecture_hall", (), 3,
        ),
        Session(
            "CENG501-TUT", "CENG501", "Construction Management (Tut)",
            "tutorial", 1, 1, "whole_section", ("CE-5A",), None,
            ("Dr. Eng Instructor Two",), 45, "tutorial_room", (), 4,
        ),
        Session(
            "CENG501-LEC", "CENG501", "Construction Management",
            "lecture", 1, 2, "whole_section", ("CE-5A",), None,
            ("Dr. Eng Instructor Two",), 45, "lecture_hall", (), 5,
        ),
        Session(
            "CENG205-LAB-G1", "CENG205", "Hydraulics and Fluid Mechanics Lab",
            "lab", 1, 3, "group", ("CE-2A",), "G1",
            ("Eng Instructor Three",), 25, "hydraulics_lab", (), 6,
        ),
        Session(
            "CENG205-LAB-G2", "CENG205", "Hydraulics and Fluid Mechanics Lab",
            "lab", 1, 3, "group", ("CE-2A",), "G2",
            ("Eng Instructor Three",), 25, "hydraulics_lab", (), 7,
        ),
    )
    return ImportData(settings, blocks, teachers, rooms, sections, courses, sessions)


def _synthetic_electrical_data() -> ImportData:
    """Synthetic Electrical faculty with custom lab room types, duplicate names, and 1-period sessions."""
    settings = Settings(
        title="Electrical and Computer Engineering Timetable",
        working_days=(1, 2, 3, 4, 5),
        ethiopian_time_labels=True,
        band_mode=True,
        allow_single_period_in_band_mode=True,
        solver_time_limit_seconds=20,
        random_seed=1,
    )
    blocks = (
        TimeBlock("P1", 480, 540, "teaching", 2, band=1),
        TimeBlock("P2", 540, 600, "teaching", 3, band=1),
        TimeBlock("P3", 600, 660, "teaching", 4, band=2),
        TimeBlock("P4", 660, 720, "teaching", 5, band=2),
        TimeBlock("P5", 720, 780, "teaching", 6, band=2),
        TimeBlock("LUNCH", 780, 840, "lunch", 7),
        TimeBlock("P6", 840, 900, "teaching", 8, band=3),
        TimeBlock("P7", 900, 960, "teaching", 9, band=3),
        TimeBlock("P8", 960, 1020, "teaching", 10, band=3),
    )
    teachers = {
        normalize_key("EE Instructor Alpha"): Teacher(
            "EE Instructor Alpha", "Lecturer", (1, 2, 3, 4, 5), None, None, 240, 1200, 2
        ),
        normalize_key("EE Instructor Beta"): Teacher(
            "EE Instructor Beta", "Dr.", (1, 2, 3, 4, 5), None, None, 240, 1200, 3
        ),
    }
    rooms = {
        normalize_key("EE-LH1"): Room(
            "EE-LH1", "EE Block", 60, "lecture_hall", (), 2, display_name="EE Lecture Hall 1"
        ),
        normalize_key("HV-1"): Room(
            "HV-1", "Power Annex", 30, "high_voltage_lab", (), 3, display_name="High Voltage Lab 1"
        ),
        normalize_key("CSL-1"): Room(
            "CSL-1", "Control Wing", 30, "control_systems_lab", (), 4, display_name="Control Systems Lab 1"
        ),
        normalize_key("CSL-2"): Room(
            "CSL-2", "Control Wing", 30, "control_systems_lab", (), 5, display_name="Control Systems Lab 1"
        ),
    }
    sections = {
        normalize_key("EE-3A"): Section(
            "EE-3A", "Regular", "EE", 3, 50, 25, 25, 2, display_name="EE 3rd A", home_room="EE-LH1"
        ),
    }
    courses = {
        normalize_key("ECEG301"): Course(
            "ECEG301", "High Voltage Power Engineering and Insulation", 4, 2
        ),
        normalize_key("ECEG302"): Course(
            "ECEG302", "Modern Control Systems Engineering", 4, 3
        ),
    }
    sessions = (
        Session(
            "ECEG301-LEC", "ECEG301", "High Voltage Power Engineering and Insulation",
            "lecture", 1, 2, "whole_section", ("EE-3A",), None,
            ("EE Instructor Alpha",), 50, "lecture_hall", (), 2,
        ),
        Session(
            "ECEG301-TUT", "ECEG301", "High Voltage Power Engineering (Tut)",
            "tutorial", 1, 1, "whole_section", ("EE-3A",), None,
            ("EE Instructor Alpha",), 50, "lecture_hall", (), 3,
        ),
        Session(
            "ECEG301-LAB", "ECEG301", "High Voltage Lab",
            "lab", 1, 2, "group", ("EE-3A",), "G1",
            ("EE Instructor Alpha",), 25, "high_voltage_lab", (), 4,
        ),
        Session(
            "ECEG302-LAB-1", "ECEG302", "Control Systems Lab",
            "lab", 1, 2, "group", ("EE-3A",), "G1",
            ("EE Instructor Beta",), 25, "control_systems_lab", (), 5,
        ),
        Session(
            "ECEG302-LAB-2", "ECEG302", "Control Systems Lab",
            "lab", 1, 2, "group", ("EE-3A",), "G2",
            ("EE Instructor Beta",), 25, "control_systems_lab", (), 6,
        ),
    )
    return ImportData(settings, blocks, teachers, rooms, sections, courses, sessions)


def test_pdf_no_overflow_computing_sample() -> None:
    parsed = read_workbook(SAMPLE_COMPUTING)
    assert parsed.ok and parsed.data is not None
    data = parsed.data
    solved = solve(data, SolveOptions(time_limit_seconds=30, random_seed=1))
    assert solved.status in {"OPTIMAL", "FEASIBLE"}, solved.diagnostics
    assert validate(data, solved.placements).ok
    used_rooms = {normalize_key(p.room_code) for p in solved.placements}
    expected_pages = len(data.sections) + len(data.teachers) + len(used_rooms)

    blob = export_pdf(
        data,
        solved.placements,
        ExportOptions.from_scope("full"),
        version=1,
        faculty_name="Faculty of Computing",
    )
    _assert_no_pdf_border_overflow(blob, expected_pages=expected_pages, label="Computing")


def test_pdf_no_overflow_civil_water_6day_with_single_period_tutorials() -> None:
    data = _synthetic_civil_water_6day_data()
    # Explicit placement puts 1-period long tutorials inside multi-period bands
    placements = (
        Placement("CENG201-LEC", 0, 1, 8 * 60, 10 * 60, "NDB-201"),
        Placement("CENG201-TUT", 0, 5, 12 * 60, 13 * 60, "NDB-201"),
        Placement("CENG501-LEC", 0, 2, 8 * 60, 10 * 60, "NDB-201"),
        Placement("CENG501-TUT", 0, 3, 10 * 60, 11 * 60, "NDB-201"),
        Placement("CENG205-LAB-G1", 0, 4, 10 * 60, 13 * 60, "KOR-DUAL-1"),
        Placement("CENG205-LAB-G2", 0, 6, 14 * 60, 17 * 60, "KOR-DUAL-1"),
    )
    report = validate(data, placements)
    assert report.ok, report.violations
    used_rooms = {normalize_key(p.room_code) for p in placements}
    expected_pages = len(data.sections) + len(data.teachers) + len(used_rooms)

    blob = export_pdf(
        data,
        placements,
        ExportOptions.from_scope("full"),
        version=1,
        faculty_name="Civil and Water Engineering",
    )
    texts = _assert_no_pdf_border_overflow(
        blob, expected_pages=expected_pages, label="CivilWater-6day"
    )
    joined = " ".join(" ".join(texts).split())
    # Verify course, room, and teacher text are ALL still present (nothing dropped/truncated).
    assert "Engineering Mechanics I (Statics)" in joined
    assert "Construction Management" in joined
    assert "Eng Instructor One Longname" in joined
    assert "Dr. Eng Instructor Two" in joined
    assert "NDB-201" in joined
    assert "Korea Dual-Use Hydraulics & Materials Lab" in joined
    assert "Saturday" in joined


def test_pdf_no_overflow_electrical_custom_room_types_and_duplicates() -> None:
    data = _synthetic_electrical_data()
    solved = solve(data, SolveOptions(time_limit_seconds=20, random_seed=1))
    assert solved.status in {"OPTIMAL", "FEASIBLE"}, solved.diagnostics
    assert validate(data, solved.placements).ok
    used_rooms = {normalize_key(p.room_code) for p in solved.placements}
    expected_pages = len(data.sections) + len(data.teachers) + len(used_rooms)

    blob = export_pdf(
        data,
        solved.placements,
        ExportOptions.from_scope("full"),
        version=1,
        faculty_name="Electrical Engineering",
    )
    texts = _assert_no_pdf_border_overflow(
        blob, expected_pages=expected_pages, label="Electrical"
    )
    joined = " ".join(" ".join(texts).split())
    assert "High Voltage Power Engineering" in joined
    assert "EE Instructor Alpha" in joined
    assert "High Voltage Lab 1" in joined
    assert "EE-LH1" in joined
    # Duplicate "Control Systems Lab 1" rooms must be disambiguated when both used.
    if normalize_key("CSL-1") in used_rooms and normalize_key("CSL-2") in used_rooms:
        assert "Control Systems Lab 1 (CSL-1)" in joined
        assert "Control Systems Lab 1 (CSL-2)" in joined
