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
    room_churn_metrics,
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
    assert any("not same half-day" in msg for msg in report.messages("pair"))


def test_validator_pair_ok_baseline():
    data = pair_tiny()
    placements = (
        Placement("A-LEC", 0, 1, 8 * 60, 10 * 60, "R1"),
        Placement("A-LAB-G1", 0, 2, 8 * 60, 10 * 60, "R2"),
        Placement("A-LAB-G2", 0, 2, 10 * 60, 13 * 60, "R2"),
    )
    report = validate(data, placements)
    assert report.ok, report.as_dict()
    assert report.count("pair") == 0


def test_validator_pair_not_back_to_back_same_half():
    base = pair_tiny()
    sessions = tuple(
        replace(s, consecutive_periods=2) if s.code == "A-LAB-G2" else s
        for s in base.sessions
    )
    data = replace(base, sessions=sessions)
    # P1-P2 (08:00-10:00) and P4-P5 (11:00-13:00): same day, same morning half-day, 1-hour gap
    placements = (
        Placement("A-LEC", 0, 1, 8 * 60, 10 * 60, "R1"),
        Placement("A-LAB-G1", 0, 2, 8 * 60, 10 * 60, "R2"),
        Placement("A-LAB-G2", 0, 2, 11 * 60, 13 * 60, "R2"),
    )
    report = validate(data, placements)
    assert report.count("pair") >= 1, report.as_dict()
    assert any("back-to-back" in msg for msg in report.messages("pair"))


def test_home_room_busy_falls_back_metric_2():
    base = pair_tiny(home_room="R1")
    rooms = {
        **base.rooms,
        normalize_key("R1B"): Room("R1B", "", 100, "lecture_hall", (), 3, ""),
    }
    data = replace(base, rooms=rooms)
    # Two lectures for SE-3A placed in R1 and R1B
    lec2 = Session(
        "A-LEC-2", "C1", "Data Structures 2", "lecture", 1, 2,
        "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 4,
    )
    data = replace(data, sessions=(*data.sessions, lec2))
    placements = (
        Placement("A-LEC", 0, 1, 8 * 60, 10 * 60, "R1"),
        Placement("A-LEC-2", 0, 1, 10 * 60, 12 * 60, "R1B"),
        Placement("A-LAB-G1", 0, 2, 8 * 60, 10 * 60, "R2"),
        Placement("A-LAB-G2", 0, 2, 10 * 60, 13 * 60, "R2"),
    )
    rows = rooms_per_section(data, placements)
    assert rows[0]["distinct_rooms"] == 2
    assert rows[0]["uses_home_room"] is True


def test_rooms_per_section_excludes_lab_and_combined():
    base = pair_tiny(home_room="R1")
    sections = {
        **base.sections,
        normalize_key("SE-3B"): Section("SE-3B", "SE", "C", 3, 60, 30, 30, 4, "", "R1"),
    }
    rooms = {
        **base.rooms,
        normalize_key("HALL-BIG"): Room("HALL-BIG", "", 150, "lecture_hall", (), 3, ""),
    }
    combined = Session(
        "CMB-LEC", "C1", "Combined", "lecture", 1, 2,
        "whole_section", ("SE-3A", "SE-3B"), None, ("Alice",), 100, "lecture_hall", (), 4,
    )
    data = replace(base, sections=sections, rooms=rooms, sessions=(*base.sessions, combined))
    placements = (
        Placement("A-LEC", 0, 1, 8 * 60, 10 * 60, "R1"),
        Placement("CMB-LEC", 0, 3, 8 * 60, 10 * 60, "HALL-BIG"),
        Placement("A-LAB-G1", 0, 2, 8 * 60, 10 * 60, "R2"),
        Placement("A-LAB-G2", 0, 2, 10 * 60, 13 * 60, "R2"),
    )
    rows = {row["section"]: row for row in rooms_per_section(data, placements)}
    assert rows["SE-3A"]["rooms"] == ["r1"]
    assert rows["SE-3A"]["distinct_rooms"] == 1
    assert rows["SE-3B"]["distinct_rooms"] == 0


def test_early_slot_penalty_removed_in_band_mode():
    base = pair_tiny()
    data = replace(
        base,
        settings=replace(
            base.settings,
            working_days=(1,),
            band_mode=True,
            w_gap=0,
            w_day_length=0,
            w_home_room=0,
            w_afternoon=0,
            w_start=0,
        ),
        sessions=(base.sessions[0],),  # single 2-period lecture on 1 working day
    )
    result = solve(data, SolveOptions(time_limit_seconds=5))
    assert result.status in {"OPTIMAL", "FEASIBLE"}
    # With all weights 0, 1 working day (no unused days), and band_mode=True
    # (early/late slot penalty disabled), objective must be 0.
    assert result.objective_value == 0.0


def test_objective_bound_and_gap_reported():
    data = pair_tiny()
    result = solve(data, SolveOptions(time_limit_seconds=5))
    assert result.status in {"OPTIMAL", "FEASIBLE"}
    assert result.objective_value is not None
    assert result.objective_bound is not None
    assert result.objective_gap_percent is not None
    assert result.objective_gap_percent >= 0.0


def test_group_day_metrics_shape_and_math():
    data = pair_tiny()
    placements = (
        Placement("A-LEC", 0, 1, 8 * 60, 10 * 60, "R1"),
        Placement("A-LAB-G1", 0, 2, 8 * 60, 10 * 60, "R2"),
        Placement("A-LAB-G2", 0, 2, 10 * 60, 13 * 60, "R2"),
    )
    m = group_day_metrics(data, placements)
    for key in (
        "group_days",
        "average_periods_per_group_day",
        "group_days_over_8_periods",
        "days_starting_after_first_band",
        "total_leading_empty_periods",
        "group_days_with_L_gt_0",
        "group_days_with_L_5",
        "average_last_period_index",
        "group_days_with_2plus_afternoon_nonlab",
        "group_days_with_exactly_1_afternoon_nonlab",
        "average_afternoon_periods_per_group_day",
        "groups_with_2plus_afternoon",
        "section_half_days_with_multiple_lab_blocks",
        "section_half_days_with_lab_block",
    ):
        assert key in m
    # Day 1: G1(2), G2(2); Day 2: G1(2), G2(3) -> 4 group-days, 9 periods total
    assert m["group_days"] == 4
    assert abs(m["average_periods_per_group_day"] - 2.25) < 1e-9
    assert m["group_days_over_8_periods"] == 0


def test_afternoon_penalty_metric_math_and_labs_excluded():
    base = pair_tiny()
    lec2 = Session(
        "A-LEC-2", "C1", "Data Structures 2", "lecture", 1, 3,
        "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 4,
    )
    data = replace(base, sessions=(*base.sessions, lec2))
    # Day 1 afternoon: 2 non-lab lectures (A-LEC + A-LEC-2) -> A=2 for both G1 and G2.
    # Day 2 afternoon: 2 lab sessions (A-LAB-G1 + A-LAB-G2) -> labs excluded, A=0.
    placements = (
        Placement("A-LEC", 0, 1, 14 * 60, 16 * 60, "R1"),
        Placement("A-LEC-2", 0, 1, 16 * 60, 19 * 60, "R1"),
        Placement("A-LAB-G1", 0, 2, 14 * 60, 16 * 60, "R2"),
        Placement("A-LAB-G2", 0, 2, 16 * 60, 19 * 60, "R2"),
    )
    m = afternoon_metrics(data, placements)
    assert m["group_days_with_2plus_afternoon_nonlab"] == 2
    assert m["group_days_with_exactly_1_afternoon_nonlab"] == 0
    assert abs(m["average_afternoon_periods_per_group_day"] - 2.5) < 1e-9
    assert len(m["groups_with_2plus_afternoon"]) == 2


def test_w_afternoon_setting_defaults_and_zero_override_feasible():
    defaults = Settings("Defaults", (1, 2, 3, 4, 5))
    assert defaults.w_gap == 10
    assert defaults.w_day_length == 1
    assert defaults.w_home_room == 120
    assert defaults.w_extra_room == 80
    assert defaults.w_room_switch == 60
    assert defaults.w_afternoon == 20
    assert defaults.w_start == 8
    assert defaults.one_lab_per_half_day is True

    base = pair_tiny()
    for weight in (0, 20):
        data = replace(base, settings=replace(base.settings, w_afternoon=weight))
        res = solve(data, SolveOptions(time_limit_seconds=5))
        assert res.status in {"OPTIMAL", "FEASIBLE"}
        assert validate(data, res.placements).ok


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


def _morning_and_afternoon_blocks() -> tuple[TimeBlock, ...]:
    return (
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


def test_section_stays_in_home_room_over_other_rooms():
    settings = Settings("Home Room Adherence", (1, 2, 3), solver_time_limit_seconds=5, band_mode=True)
    teachers = {
        normalize_key("Alice"): Teacher("Alice", "", (1, 2, 3), None, None, None, None, 1),
    }
    rooms = {
        normalize_key("R1"): Room("R1", "", 100, "lecture_hall", (), 1, ""),
        normalize_key("R1B"): Room("R1B", "", 100, "lecture_hall", (), 2, ""),
    }
    sections = {
        normalize_key("SE-3A"): Section("SE-3A", "SE", "C", 3, 60, 30, 30, 1, "", "R1"),
    }
    courses = {
        normalize_key("C1"): Course("C1", "Course 1", 3, 1),
        normalize_key("C2"): Course("C2", "Course 2", 3, 2),
        normalize_key("C3"): Course("C3", "Course 3", 3, 3),
    }
    sessions = (
        Session("LEC-1", "C1", "Course 1", "lecture", 1, 2, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 1),
        Session("LEC-2", "C2", "Course 2", "lecture", 1, 3, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 2),
        Session("LEC-3", "C3", "Course 3", "tutorial", 1, 2, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 3),
    )
    data = ImportData(settings, _morning_and_afternoon_blocks(), teachers, rooms, sections, courses, sessions)
    result = solve(data, SolveOptions(time_limit_seconds=5, random_seed=7))
    assert result.status in {"OPTIMAL", "FEASIBLE"}, result.diagnostics
    assert validate(data, result.placements).ok
    churn = room_churn_metrics(data, result.placements)
    assert churn["non_home_room_sessions"] == 0
    assert churn["mid_half_day_room_switches"] == 0
    assert rooms_per_section(data, result.placements)[0]["distinct_rooms"] == 1


def test_overloaded_shared_home_room_spills_gracefully_and_valid():
    # Two sections share R1 on 1 working day (only 2 two-period slots exist in R1),
    # with 3 two-period lectures -> 2 must use R1 and 1 unavoidable spill uses R1B.
    settings = Settings(
        "Overloaded Home Room",
        (1,),
        solver_time_limit_seconds=5,
        band_mode=True,
        w_afternoon=0,
    )
    teachers = {
        normalize_key("Alice"): Teacher("Alice", "", (1,), None, None, None, None, 1),
        normalize_key("Bob"): Teacher("Bob", "", (1,), None, None, None, None, 2),
    }
    rooms = {
        normalize_key("R1"): Room("R1", "", 100, "lecture_hall", (), 1, ""),
        normalize_key("R1B"): Room("R1B", "", 100, "lecture_hall", (), 2, ""),
    }
    sections = {
        normalize_key("SE-3A"): Section("SE-3A", "SE", "C", 3, 60, 30, 30, 1, "", "R1"),
        normalize_key("SE-3B"): Section("SE-3B", "SE", "C", 3, 60, 30, 30, 2, "", "R1"),
    }
    courses = {
        normalize_key("C1"): Course("C1", "Course 1", 2, 1),
        normalize_key("C2"): Course("C2", "Course 2", 2, 2),
        normalize_key("C3"): Course("C3", "Course 3", 2, 3),
    }
    sessions = (
        Session("A-LEC-1", "C1", "Course 1", "lecture", 1, 2, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 1),
        Session("A-LEC-2", "C2", "Course 2", "lecture", 1, 2, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 2),
        Session("B-LEC-1", "C3", "Course 3", "lecture", 1, 2, "whole_section", ("SE-3B",), None, ("Bob",), 50, "lecture_hall", (), 3),
    )
    data = ImportData(settings, _morning_and_afternoon_blocks(), teachers, rooms, sections, courses, sessions)
    result = solve(data, SolveOptions(time_limit_seconds=5, random_seed=3))
    assert result.status in {"OPTIMAL", "FEASIBLE"}, result.diagnostics
    report = validate(data, result.placements)
    assert report.ok, report.as_dict()
    assert room_churn_metrics(data, result.placements)["non_home_room_sessions"] == 1
    assert sorted(p.room_code for p in result.placements) == ["R1", "R1", "R1B"]


def test_no_home_room_avoids_multiple_lecture_rooms():
    settings = Settings(
        "No Home Room Consolidate",
        (1, 2),
        solver_time_limit_seconds=5,
        band_mode=True,
        w_extra_room=80,
    )
    teachers = {
        normalize_key("Alice"): Teacher("Alice", "", (1, 2), None, None, None, None, 1),
    }
    rooms = {
        normalize_key("R1"): Room("R1", "", 100, "lecture_hall", (), 1, ""),
        normalize_key("R1B"): Room("R1B", "", 100, "lecture_hall", (), 2, ""),
    }
    sections = {
        normalize_key("SE-3A"): Section("SE-3A", "SE", "C", 3, 60, 30, 30, 1, "", ""),
    }
    courses = {normalize_key("C1"): Course("C1", "Course 1", 2, 1)}
    sessions = (
        Session("LEC-1", "C1", "Course 1", "lecture", 1, 2, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 1),
        Session("LEC-2", "C1", "Course 1", "lecture", 1, 3, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 2),
    )
    data = ImportData(settings, _morning_and_afternoon_blocks(), teachers, rooms, sections, courses, sessions)
    result = solve(data, SolveOptions(time_limit_seconds=5, random_seed=5))
    assert result.status in {"OPTIMAL", "FEASIBLE"}
    assert validate(data, result.placements).ok
    assert rooms_per_section(data, result.placements)[0]["distinct_rooms"] == 1


def test_mid_half_day_room_switch_avoided_and_forced_switch_stays_valid():
    morning_only = _morning_and_afternoon_blocks()[:5]
    teachers = {
        normalize_key("Alice"): Teacher("Alice", "", (1,), None, None, None, None, 1),
        normalize_key("Bob"): Teacher("Bob", "", (1,), None, None, None, None, 2),
    }
    rooms = {
        normalize_key("R1"): Room("R1", "", 100, "lecture_hall", (), 1, ""),
        normalize_key("R1B"): Room("R1B", "", 100, "lecture_hall", (), 2, ""),
    }
    sections = {
        normalize_key("SE-3A"): Section("SE-3A", "SE", "C", 3, 60, 30, 30, 1, "", "R1"),
        normalize_key("SE-3B"): Section("SE-3B", "SE", "C", 3, 60, 30, 30, 2, "", "R1"),
    }
    courses = {normalize_key("C1"): Course("C1", "Course 1", 3, 1)}
    sessions = (
        Session("A-2P", "C1", "Course A2", "lecture", 1, 2, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 1),
        Session("A-3P", "C1", "Course A3", "lecture", 1, 3, "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 2),
        Session("B-2P", "C1", "Course B2", "lecture", 1, 2, "whole_section", ("SE-3B",), None, ("Bob",), 50, "lecture_hall", (), 3),
        Session("B-3P", "C1", "Course B3", "lecture", 1, 3, "whole_section", ("SE-3B",), None, ("Bob",), 50, "lecture_hall", (), 4),
    )
    # Isolate w_room_switch: one section must stay [R1, R1] and the other [R1B, R1B] -> 0 switches
    settings = Settings(
        "No Switch",
        (1,),
        solver_time_limit_seconds=5,
        band_mode=True,
        w_gap=0,
        w_day_length=0,
        w_home_room=120,
        w_afternoon=0,
        w_start=0,
        w_extra_room=0,
        w_room_switch=60,
    )
    data = ImportData(settings, morning_only, teachers, rooms, sections, courses, sessions)
    result = solve(data, SolveOptions(time_limit_seconds=5, random_seed=1))
    assert result.status in {"OPTIMAL", "FEASIBLE"}, result.diagnostics
    assert validate(data, result.placements).ok
    assert room_churn_metrics(data, result.placements)["mid_half_day_room_switches"] == 0

    # Forced mid-half-day switch (A-3P needs cap 80 so only R1B fits, while A-2P prefers R1): still valid
    tight_rooms = {
        normalize_key("R1"): Room("R1", "", 50, "lecture_hall", (), 1, ""),
        normalize_key("R1B"): Room("R1B", "", 100, "lecture_hall", (), 2, ""),
    }
    forced_sessions = (
        Session("A-2P", "C1", "Course A2", "lecture", 1, 2, "whole_section", ("SE-3A",), None, ("Alice",), 40, "lecture_hall", (), 1),
        Session("A-3P", "C1", "Course A3", "lecture", 1, 3, "whole_section", ("SE-3A",), None, ("Alice",), 80, "lecture_hall", (), 2),
    )
    forced_data = ImportData(
        settings,
        morning_only,
        {normalize_key("Alice"): teachers[normalize_key("Alice")]},
        tight_rooms,
        {normalize_key("SE-3A"): sections[normalize_key("SE-3A")]},
        courses,
        forced_sessions,
    )
    forced_res = solve(forced_data, SolveOptions(time_limit_seconds=5, random_seed=1))
    assert forced_res.status in {"OPTIMAL", "FEASIBLE"}
    assert validate(forced_data, forced_res.placements).ok
    assert room_churn_metrics(forced_data, forced_res.placements)["mid_half_day_room_switches"] == 1


def test_room_churn_metrics_excludes_labs_and_combined():
    base = pair_tiny(home_room="R1")
    sections = {
        **base.sections,
        normalize_key("SE-3B"): Section("SE-3B", "SE", "C", 3, 60, 30, 30, 4, "", "R1"),
    }
    rooms = {
        **base.rooms,
        normalize_key("R1B"): Room("R1B", "", 150, "lecture_hall", (), 3, ""),
    }
    lec2 = Session(
        "A-LEC-2", "C1", "Data Structures 2", "tutorial", 1, 3,
        "whole_section", ("SE-3A",), None, ("Alice",), 50, "lecture_hall", (), 4,
    )
    combined = Session(
        "CMB-LEC", "C1", "Combined", "lecture", 1, 2,
        "whole_section", ("SE-3A", "SE-3B"), None, ("Alice",), 100, "lecture_hall", (), 5,
    )
    data = replace(base, sections=sections, rooms=rooms, sessions=(*base.sessions, lec2, combined))
    placements = (
        Placement("A-LEC", 0, 1, 8 * 60, 10 * 60, "R1"),
        Placement("A-LEC-2", 0, 1, 10 * 60, 13 * 60, "R1B"),  # switches R1 -> R1B mid-morning
        Placement("CMB-LEC", 0, 1, 14 * 60, 16 * 60, "R1B"),  # combined excluded
        Placement("A-LAB-G1", 0, 2, 8 * 60, 10 * 60, "R2"),  # labs excluded
        Placement("A-LAB-G2", 0, 2, 10 * 60, 13 * 60, "R2"),
    )
    churn = room_churn_metrics(data, placements)
    assert churn["non_home_room_sessions"] == 1
    assert churn["mid_half_day_room_switches"] == 1
