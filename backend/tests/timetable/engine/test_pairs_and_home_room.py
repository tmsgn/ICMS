"""Lab pairs (hard constraint + pair validator), home room soft preference, and afternoon preference."""

from __future__ import annotations

from dataclasses import replace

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
from app.modules.timetable.engine.rules import (
    afternoon_metrics,
    group_day_metrics,
    rooms_per_section,
)
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import KINDS, validate

from .test_lab_half_day import pair_tiny


def test_pair_kind_registered():
    assert "pair" in KINDS


def test_solver_places_lab_pair_same_day_half_day_back_to_back_same_room():
    data = pair_tiny()
    result = solve(data, SolveOptions(time_limit_seconds=5))
    assert result.status in {"OPTIMAL", "FEASIBLE"}, result.diagnostics
    report = validate(data, result.placements)
    assert report.ok, report.as_dict()

    g1 = next(p for p in result.placements if p.session_code == "A-LAB-G1")
    g2 = next(p for p in result.placements if p.session_code == "A-LAB-G2")
    assert g1.day == g2.day
    assert g1.room_code == g2.room_code
    assert g1.end == g2.start or g2.end == g1.start


def test_validator_catches_broken_pair_different_days():
    data = pair_tiny()
    placements = (
        Placement("A-LEC", 0, 1, 8 * 60, 10 * 60, "R1"),
        Placement("A-LAB-G1", 0, 2, 8 * 60, 10 * 60, "R2"),
        Placement("A-LAB-G2", 0, 3, 10 * 60, 13 * 60, "R2"),
    )
    report = validate(data, placements)
    assert report.count("pair") >= 1, report.as_dict()


def test_validator_catches_broken_pair_different_rooms():
    base = pair_tiny()
    rooms = {
        **base.rooms,
        normalize_key("R3"): Room("R3", "", 60, "project_lab", (), 3, ""),
    }
    data = replace(base, rooms=rooms)
    placements = (
        Placement("A-LEC", 0, 1, 8 * 60, 10 * 60, "R1"),
        Placement("A-LAB-G1", 0, 2, 8 * 60, 10 * 60, "R2"),
        Placement("A-LAB-G2", 0, 2, 10 * 60, 13 * 60, "R3"),
    )
    report = validate(data, placements)
    assert report.count("pair") >= 1, report.as_dict()
    assert any("different rooms" in msg for msg in report.messages("pair"))


def test_validator_catches_broken_pair_with_gap():
    data = pair_tiny()
    placements = (
        Placement("A-LEC", 0, 1, 8 * 60, 10 * 60, "R1"),
        Placement("A-LAB-G1", 0, 2, 8 * 60, 10 * 60, "R2"),
        Placement("A-LAB-G2", 0, 2, 14 * 60, 17 * 60, "R2"),
    )
    report = validate(data, placements)
    assert report.count("pair") >= 1, report.as_dict()


def test_home_room_soft_preference_prefers_home_room():
    base = pair_tiny(home_room="R1")
    rooms = {
        **base.rooms,
        normalize_key("R1B"): Room("R1B", "", 100, "lecture_hall", (), 3, ""),
    }
    data = replace(base, rooms=rooms)
    result = solve(data, SolveOptions(time_limit_seconds=5))
    assert result.status in {"OPTIMAL", "FEASIBLE"}
    assert validate(data, result.placements).ok
    lec = next(p for p in result.placements if p.session_code == "A-LEC")
    assert lec.room_code == "R1"
    rows = rooms_per_section(data, result.placements)
    assert len(rows) == 1
    assert rows[0]["uses_home_room"] is True
    assert rows[0]["distinct_rooms"] == 1


def test_home_room_is_soft_never_causes_infeasibility():
    # Home room R1 is too small (20 seats) for A-LEC (50 seats), R1B fits.
    base = pair_tiny(home_room="R1")
    rooms = {
        normalize_key("R1"): Room("R1", "", 20, "lecture_hall", (), 1, ""),
        normalize_key("R1B"): Room("R1B", "", 100, "lecture_hall", (), 3, ""),
        normalize_key("R2"): Room("R2", "", 60, "project_lab", (), 2, ""),
    }
    data = replace(base, rooms=rooms)
    result = solve(data, SolveOptions(time_limit_seconds=5))
    assert result.status in {"OPTIMAL", "FEASIBLE"}, result.diagnostics
    assert validate(data, result.placements).ok
    lec = next(p for p in result.placements if p.session_code == "A-LEC")
    assert lec.room_code == "R1B"


def test_afternoon_preference_avoids_two_afternoon_lectures_and_exempts_labs():
    settings = Settings(
        "Afternoon Test",
        (1,),
        solver_time_limit_seconds=5,
        band_mode=True,
        w_gap=0,
        w_day_length=0,
        w_home_room=0,
        w_afternoon=20,
        w_start=0,
    )
    blocks = (
        TimeBlock("P1", 8 * 60, 9 * 60, "teaching", 1, 1),
        TimeBlock("P2", 9 * 60, 10 * 60, "teaching", 2, 1),
        TimeBlock("P3", 10 * 60, 11 * 60, "teaching", 3, 2),
        TimeBlock("P4", 11 * 60, 12 * 60, "teaching", 4, 2),
        TimeBlock("P5", 12 * 60, 13 * 60, "teaching", 5, 2),
        TimeBlock("LUNCH", 13 * 60, 14 * 60, "lunch", 6, None),
        TimeBlock("P6", 14 * 60, 15 * 60, "teaching", 7, 3),
        TimeBlock("P7", 15 * 60, 16 * 60, "teaching", 8, 3),
        TimeBlock("P8", 16 * 60, 17 * 60, "teaching", 9, 4),
        TimeBlock("P9", 17 * 60, 18 * 60, "teaching", 10, 4),
        TimeBlock("P10", 18 * 60, 19 * 60, "teaching", 11, 4),
    )
    teachers = {
        normalize_key("Alice"): Teacher("Alice", "", (1,), None, None, None, None, 1),
        normalize_key("Bob"): Teacher("Bob", "", (1,), None, None, None, None, 2),
    }
    rooms = {
        normalize_key("R1"): Room("R1", "", 100, "lecture_hall", (), 1, ""),
        normalize_key("R2"): Room("R2", "", 60, "project_lab", (), 2, ""),
    }
    sections = {
        normalize_key("SE-3A"): Section("SE-3A", "SE", "C", 3, 60, 30, 30, 1),
    }
    courses = {
        normalize_key("C1"): Course("C1", "Course 1", 3, 1),
        normalize_key("C2"): Course("C2", "Course 2", 3, 2),
    }
    sessions = (
        Session("LEC-1", "C1", "Course 1", "lecture", 1, 2, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 1),
        Session("LEC-2", "C2", "Course 2", "lecture", 1, 3, "whole_section", ("SE-3A",), None, ("Bob",), 50, "lecture_hall", (), 2),
    )
    data = ImportData(settings, blocks, teachers, rooms, sections, courses, sessions)
    result = solve(data, SolveOptions(time_limit_seconds=5))
    assert result.status in {"OPTIMAL", "FEASIBLE"}
    assert validate(data, result.placements).ok
    metrics = afternoon_metrics(data, result.placements)
    assert metrics["group_days_with_2plus_afternoon_nonlab"] == 0
    g_metrics = group_day_metrics(data, result.placements)
    assert g_metrics["group_days"] == 2
