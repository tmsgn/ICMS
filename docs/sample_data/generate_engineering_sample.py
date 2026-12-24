"""Generate the 100% synthetic engineering sample workbook for Stage 4 tests.

Usage (from repo root):
    python docs/sample_data/generate_engineering_sample.py

Contains ZERO real names, real staff IDs, or real university exports.
Exercises all Stage 3 engineering class engine capabilities:
- 3+2 bands with custom period labels (e.g. ``3:50-4:40`` vs Computing ``3:50-4:30``)
- Mon-Sat teaching (``working_days = 1,2,3,4,5,6``)
- 1-period session with ``allow_single_period_in_band_mode = yes``
- Cross-band session (P8-P9) with ``allow_cross_band_sessions = yes``
- Parallel rotating G1/G2 labs sharing ``parallel_lab_key`` in different rooms
- Multi-type dual-use room (``KOREA-LAB``: ``computer_lab,lecture_hall``)
- Section ``reserved_slots`` (e.g. ``1:P1-P2(Lab Prep)``)
- Multiple ``home_rooms`` on a section
- ``prac`` session type with ``teacher_roles`` and ``instructor_attends_lab = no``
- Optional ``staff_id`` on Teachers rows
- Shared campus room matching canonical code from ``sample_input_real.xlsx`` (``NDA 5`` -> ``NDA5``)
  plus ``CAMPUS-HALL-1``
- Exact shared service lecturer (``Instructor 005``) and intentionally similar lecturer name
  (``Instructor 1`` vs Computing's ``Instructor 001``) to trigger explicit confirmation.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook

OUT_PATH = Path(__file__).resolve().parent / "sample_engineering_synthetic.xlsx"


def build_engineering_workbook(output_path: Path = OUT_PATH) -> Path:
    wb = Workbook()

    # Settings
    ws = wb.active
    ws.title = "Settings"
    ws.append(["key", "value"])
    for key, value in [
        ("title", "Civil & Water Resources Synthetic Schedule"),
        ("working_days", "1,2,3,4,5,6"),
        ("solver_time_limit_seconds", 30),
        ("ethiopian_time_labels", "no"),
        ("band_mode", "yes"),
        ("allow_single_period_in_band_mode", "yes"),
        ("allow_cross_band_sessions", "yes"),
        ("one_lab_per_half_day", "yes"),
    ]:
        ws.append([key, value])

    # TimeBlocks: 3+2 bands with custom period labels (e.g. 3:50-4:40)
    tb = wb.create_sheet("TimeBlocks")
    tb.append(["code", "start", "end", "kind", "band", "label"])
    for row in [
        ("P1", "08:00", "09:00", "teaching", 1, "2:00-2:50"),
        ("P2", "09:00", "10:00", "teaching", 1, "2:55-3:45"),
        ("P3", "10:00", "11:00", "teaching", 1, "3:50-4:40"),
        ("P4", "11:00", "12:00", "teaching", 2, "4:45-5:35"),
        ("P5", "12:00", "13:00", "teaching", 2, "5:40-6:30"),
        ("LUNCH", "13:00", "14:00", "lunch", None, "6:30-7:30"),
        ("P6", "14:00", "15:00", "teaching", 3, "7:35-8:25"),
        ("P7", "15:00", "16:00", "teaching", 3, "8:30-9:20"),
        ("P8", "16:00", "17:00", "teaching", 3, "9:25-10:15"),
        ("P9", "17:00", "18:00", "teaching", 4, "10:20-11:10"),
        ("P10", "18:00", "19:00", "teaching", 4, "11:15-12:05"),
    ]:
        tb.append(list(row))

    # Teachers (100% synthetic; optional staff_id; 1 exact + 1 similar Computing lecturer)
    tr = wb.create_sheet("Teachers")
    tr.append([
        "name",
        "title",
        "staff_id",
        "available_days",
        "available_from",
        "available_to",
        "max_minutes_per_day",
        "max_minutes_per_week",
    ])
    for row in [
        ("Eng Instructor 001", "Dr.", "ENG-STF-001", "1,2,3,4,5,6", "08:00", "19:00", 480, 1440),
        ("Eng Instructor 002", "Eng.", "ENG-STF-002", "1,2,3,4,5,6", "08:00", "19:00", 480, 1440),
        ("Eng Instructor 003", "Lecturer", "", "1,2,3,4,5,6", "08:00", "19:00", 480, 1440),
        ("Eng Instructor 004", "Dr.", "ENG-STF-004", "1,2,3,4,5,6", "08:00", "19:00", 480, 1440),
        ("Eng Instructor 005", "Eng.", "", "1,2,3,4,5,6", "08:00", "19:00", 480, 1440),
        ("Eng Instructor 006", "Lecturer", "", "1,2,3,4,5,6", "08:00", "19:00", 480, 1440),
        ("Eng TA 001", "TA", "ENG-TA-001", "1,2,3,4,5,6", "08:00", "19:00", 480, 1440),
        # Exact shared service lecturer matching Computing's sample_input_real.xlsx
        ("Instructor 005", "Lecturer", "", "1,2,3,4,5", "08:00", "19:00", 480, 1320),
        # Intentionally similar to Computing's "Instructor 001" -> triggers confirm step!
        ("Instructor 1", "Lecturer", "", "1,2,3,4,5,6", "08:00", "19:00", 480, 1320),
    ]:
        tr.append(list(row))

    # Rooms (includes shared canonical NDA 5 -> NDA5, CAMPUS-HALL-1, and dual-use KOREA-LAB)
    rm = wb.create_sheet("Rooms")
    rm.append(["code", "building", "capacity", "room_type", "room_types", "features", "display_name"])
    for row in [
        ("CIV-101", "Civil Block A", 60, "lecture_hall", "lecture_hall", "PROJECTOR", "CIV-101"),
        ("CIV-102", "Civil Block A", 60, "lecture_hall", "lecture_hall", "PROJECTOR", "CIV-102"),
        ("CIV-103", "Civil Block B", 60, "lecture_hall", "lecture_hall", "PROJECTOR", "CIV-103"),
        ("KOREA-LAB", "Korea Center", 60, "computer_lab", "computer_lab,lecture_hall", "PROJECTOR,CAD", "Korea Dual-Use Lab"),
        ("HYD-LAB-1", "Hydraulics Wing", 35, "hydraulics_lab", "hydraulics_lab", "FLUME", "Hydraulics Lab 1"),
        ("GEO-LAB-1", "Geo Wing", 35, "geotechnical_lab", "geotechnical_lab", "SOIL_RIG", "Geotechnical Lab 1"),
        ("SURV-YARD", "Field Annex", 45, "surveying_field", "surveying_field", "TOTAL_STATION", "Surveying Yard"),
        # Shared campus rooms (NDA 5 matches Computing's NDA-5 canonically)
        ("NDA 5", "BDU-NDA", 45, "lecture_hall", "lecture_hall", "PROJECTOR", "NDA 5"),
        ("CAMPUS-HALL-1", "Central Campus", 120, "lecture_hall", "lecture_hall", "PROJECTOR", "Campus Hall 1"),
    ]:
        rm.append(list(row))

    # Sections (multiple home_rooms + reserved_slots)
    sc = wb.create_sheet("Sections")
    sc.append([
        "code",
        "program",
        "department",
        "year",
        "enrollment",
        "group1_enrollment",
        "group2_enrollment",
        "display_name",
        "home_room",
        "home_rooms",
        "reserved_slots",
    ])
    for row in [
        ("CW-2A", "Civil & Water", "CWR", 2, 42, 21, 21, "CWR 2nd A", "CIV-101", "CIV-101,CIV-102", "1:P1-P2(Lab Prep)"),
        ("CW-2B", "Civil & Water", "CWR", 2, 40, 20, 20, "CWR 2nd B", "CIV-103", "CIV-103,KOREA-LAB", "6:P9-P10(Field Review)"),
    ]:
        sc.append(list(row))

    # Courses
    cs = wb.create_sheet("Courses")
    cs.append(["code", "name", "credits"])
    for row in [
        ("CW201", "Fluid Mechanics", 4),
        ("CW202", "Structural Analysis I", 4),
        ("CW203", "Surveying Practice", 3),
        ("CW204", "Hydraulics and Geotech Lab", 3),
        ("CW205", "Engineering Drawing & CAD", 3),
        ("CW206", "Engineering Economics", 3),
        ("CW207", "Applied Mathematics II", 3),
    ]:
        cs.append(list(row))

    # Sessions
    ss = wb.create_sheet("Sessions")
    ss.append([
        "code",
        "course_code",
        "name",
        "session_type",
        "weekly_frequency",
        "consecutive_periods",
        "scope",
        "section_codes",
        "group",
        "teachers",
        "min_capacity",
        "required_room_type",
        "required_features",
        "pair_key",
        "parallel_lab_key",
        "teacher_roles",
        "instructor_attends_lab",
    ])
    for row in [
        # Whole-section lectures
        ("CW2A-FLUID-LEC", "CW201", "Fluid Mechanics", "lecture", 1, 3, "whole_section", "CW-2A", None, "Eng Instructor 001", 42, "lecture_hall", "PROJECTOR", None, None, None, "yes"),
        ("CW2A-STRUC-LEC", "CW202", "Structural Analysis I", "lecture", 1, 3, "whole_section", "CW-2A", None, "Eng Instructor 002", 42, "lecture_hall", "PROJECTOR", None, None, None, "yes"),
        # 1-hour session (requires allow_single_period_in_band_mode = yes)
        ("CW2A-SURV-TUT", "CW203", "Surveying Tutorial", "tutorial", 1, 1, "whole_section", "CW-2A", None, "Eng Instructor 003", 42, "lecture_hall", "PROJECTOR", None, None, None, "yes"),
        # Cross-band-capable 2-period session (fits P8-P9 when allow_cross_band_sessions = yes, or P4-P5/P9-P10)
        ("CW2A-DRAW-LEC", "CW205", "Engineering Drawing CAD", "lecture", 1, 2, "whole_section", "CW-2A", None, "Eng Instructor 005", 42, "computer_lab", "CAD", None, None, None, "yes"),
        # Prac session with teacher_roles + instructor_attends_lab = no
        ("CW2A-SURV-PRAC", "CW203", "Surveying Field Prac", "prac", 1, 3, "whole_section", "CW-2A", None, "Eng Instructor 004,Eng TA 001", 42, "surveying_field", "TOTAL_STATION", None, None, "Eng Instructor 004:instructor,Eng TA 001:ta", "no"),
        # Parallel rotating G1/G2 labs sharing parallel_lab_key in different rooms
        ("CW2A-PAR-HYD-G1", "CW204", "Hydraulics Lab (G1)", "lab", 1, 3, "group", "CW-2A", "G1", "Eng Instructor 001", 21, "hydraulics_lab", "FLUME", None, "CW2A-ROT-1", None, "yes"),
        ("CW2A-PAR-GEO-G2", "CW204", "Geotech Lab (G2)", "lab", 1, 3, "group", "CW-2A", "G2", "Eng Instructor 006", 21, "geotechnical_lab", "SOIL_RIG", None, "CW2A-ROT-1", None, "yes"),
        # Shared campus service sessions (exact Instructor 005 + similar Instructor 1)
        ("CW2B-ECON-LEC", "CW206", "Engineering Economics", "lecture", 1, 2, "whole_section", "CW-2B", None, "Instructor 005", 40, "lecture_hall", "PROJECTOR", None, None, None, "yes"),
        ("CW2B-MATH-LEC", "CW207", "Applied Mathematics II", "lecture", 1, 2, "whole_section", "CW-2B", None, "Instructor 1", 40, "lecture_hall", "PROJECTOR", None, None, None, "yes"),
        ("CW2B-FLUID-LEC", "CW201", "Fluid Mechanics", "lecture", 1, 3, "whole_section", "CW-2B", None, "Eng Instructor 001", 40, "lecture_hall", "PROJECTOR", None, None, None, "yes"),
        ("CW2B-STRUC-LEC", "CW202", "Structural Analysis I", "lecture", 1, 2, "whole_section", "CW-2B", None, "Eng Instructor 002", 40, "lecture_hall", "PROJECTOR", None, None, None, "yes"),
    ]:
        ss.append(list(row))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path


if __name__ == "__main__":
    path = build_engineering_workbook()
    print(f"Wrote synthetic engineering workbook: {path}")
