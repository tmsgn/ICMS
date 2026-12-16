"""Pure-Python tests for fast incremental feasibility, equivalence with validator, and performance."""

from __future__ import annotations

import ast
import time
from pathlib import Path

import pytest

from app.modules.timetable.engine.adjust import (
    find_pair_partner_index,
    move_lab_pair,
    move_session,
    swap_sessions,
)
from app.modules.timetable.engine.feasibility import (
    check_candidate_fast,
    compute_feasible_moves,
    resolve_pair_window,
)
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
from app.modules.timetable.engine.rules import is_lab_session, room_fits
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import validate
from app.modules.timetable.engine.versions import version_metrics
from app.modules.timetable.importer import read_workbook

REPO_ROOT = Path(__file__).resolve().parents[4]
REAL_SAMPLE = REPO_ROOT / "docs" / "sample_data" / "sample_input_real.xlsx"
ENGINE_DIR = REPO_ROOT / "backend" / "app" / "modules" / "timetable" / "engine"

FORBIDDEN_IMPORTS = {"fastapi", "sqlalchemy", "openpyxl", "reportlab", "starlette"}


def test_feasibility_and_adjust_have_no_web_or_db_imports() -> None:
    for fname in ("feasibility.py", "adjust.py"):
        tree = ast.parse((ENGINE_DIR / fname).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in FORBIDDEN_IMPORTS
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in FORBIDDEN_IMPORTS


def _standard_blocks() -> tuple[TimeBlock, ...]:
    return (
        TimeBlock("P1", 480, 540, "teaching", row=2, band=1),
        TimeBlock("P2", 540, 600, "teaching", row=3, band=1),
        TimeBlock("P3", 600, 660, "teaching", row=4, band=2),
        TimeBlock("P4", 660, 720, "teaching", row=5, band=2),
        TimeBlock("P5", 720, 780, "teaching", row=6, band=2),
        TimeBlock("LUNCH", 780, 840, "lunch", row=7, band=None),
        TimeBlock("P6", 840, 900, "teaching", row=8, band=3),
        TimeBlock("P7", 900, 960, "teaching", row=9, band=3),
        TimeBlock("P8", 960, 1020, "teaching", row=10, band=4),
        TimeBlock("P9", 1020, 1080, "teaching", row=11, band=4),
        TimeBlock("P10", 1080, 1140, "teaching", row=12, band=4),
    )


def _rich_synthetic_data(*, band_mode: bool) -> ImportData:
    """Fixture exercising every validator rule: lab pairs, combined lectures, co-teachers,
    weekly_frequency=2, teacher availability & daily/weekly workload, room features/capacity/type,
    one_lab_per_half_day, home rooms, and band_mode.
    """
    settings = Settings(
        title="Rich Feasibility Test",
        working_days=(1, 2, 3, 4, 5),
        solver_time_limit_seconds=10,
        ethiopian_time_labels=True,
        band_mode=band_mode,
        one_lab_per_half_day=True,
    )
    teachers = {
        normalize_key("Dr. Ada"): Teacher(
            name="Dr. Ada",
            title="Dr.",
            available_days=(1, 2, 3, 4),  # unavailable Friday
            available_from=480,
            available_to=1020,  # unavailable after P8 (1020)
            max_minutes_per_day=300,
            max_minutes_per_week=900,
            row=2,
        ),
        normalize_key("Mr. Bekele"): Teacher(
            name="Mr. Bekele",
            title="Mr.",
            available_days=(1, 2, 3, 4, 5),
            available_from=480,
            available_to=1140,
            max_minutes_per_day=360,
            max_minutes_per_week=1200,
            row=3,
        ),
        normalize_key("Ms. Chaltu"): Teacher(
            name="Ms. Chaltu",
            title="Ms.",
            available_days=(1, 2, 3, 4, 5),
            available_from=540,  # unavailable at P1 (480)
            available_to=1140,
            max_minutes_per_day=360,
            max_minutes_per_week=1200,
            row=4,
        ),
    }
    rooms = {
        normalize_key("LH-1"): Room(
            code="LH-1", building="B1", capacity=60, room_type="lecture", features=("projector",), row=2
        ),
        normalize_key("LH-2"): Room(
            code="LH-2", building="B1", capacity=110, room_type="lecture", features=("projector",), row=3
        ),
        normalize_key("LH-SMALL"): Room(
            code="LH-SMALL", building="B1", capacity=35, room_type="lecture", features=(), row=4
        ),
        normalize_key("LAB-1"): Room(
            code="LAB-1", building="B2", capacity=35, room_type="lab", features=("computers",), row=5
        ),
        normalize_key("LAB-2"): Room(
            code="LAB-2", building="B2", capacity=35, room_type="lab", features=("computers",), row=6
        ),
    }
    sections = {
        normalize_key("SE-1A"): Section(
            code="SE-1A",
            program="Software Engineering",
            department="Computing",
            year=1,
            enrollment=50,
            group1_enrollment=25,
            group2_enrollment=25,
            row=2,
            home_room="LH-1",
        ),
        normalize_key("SE-1B"): Section(
            code="SE-1B",
            program="Software Engineering",
            department="Computing",
            year=1,
            enrollment=50,
            group1_enrollment=25,
            group2_enrollment=25,
            row=3,
            home_room="LH-2",
        ),
    }
    courses = {
        normalize_key("CS101"): Course("CS101", "Intro to Programming", 4, row=2),
        normalize_key("CS102"): Course("CS102", "Discrete Mathematics", 3, row=3),
        normalize_key("CS103"): Course("CS103", "Computer Architecture", 3, row=4),
        normalize_key("CS104"): Course("CS104", "Database Lab", 2, row=5),
    }
    sessions = (
        # weekly_frequency = 2 (tests repeated_day!)
        Session(
            code="SE1A-CS101-LEC",
            course_code="CS101",
            name="Intro Lecture",
            session_type="lecture",
            weekly_frequency=2,
            consecutive_periods=2,
            scope="section",
            section_codes=("SE-1A",),
            group="",
            teachers=("Dr. Ada",),
            min_capacity=50,
            required_room_type="lecture",
            required_features=("projector",),
            row=2,
        ),
        # Combined lecture across TWO sections + TWO co-teachers!
        Session(
            code="COMB-CS102-LEC",
            course_code="CS102",
            name="Discrete Combined",
            session_type="lecture",
            weekly_frequency=1,
            consecutive_periods=2,
            scope="section",
            section_codes=("SE-1A", "SE-1B"),
            group="",
            teachers=("Mr. Bekele", "Ms. Chaltu"),
            min_capacity=100,
            required_room_type="lecture",
            required_features=("projector",),
            row=3,
        ),
        # Regular 2-period lecture for SE-1B (swap candidate!)
        Session(
            code="SE1B-CS103-LEC",
            course_code="CS103",
            name="Architecture Lecture",
            session_type="lecture",
            weekly_frequency=1,
            consecutive_periods=2,
            scope="section",
            section_codes=("SE-1B",),
            group="",
            teachers=("Dr. Ada",),
            min_capacity=50,
            required_room_type="lecture",
            required_features=(),
            row=4,
        ),
        # 3-period lecture for SE-1A (Band 2 / Band 4)
        Session(
            code="SE1A-CS103-LEC3",
            course_code="CS103",
            name="Architecture Deep Dive",
            session_type="lecture",
            weekly_frequency=1,
            consecutive_periods=3,
            scope="section",
            section_codes=("SE-1A",),
            group="",
            teachers=("Mr. Bekele",),
            min_capacity=50,
            required_room_type="lecture",
            required_features=(),
            row=5,
        ),
        # Lab pair (G1 = 3 periods, G2 = 2 periods, pair_key="SE1A-DB")
        Session(
            code="SE1A-CS104-LAB-G1",
            course_code="CS104",
            name="DB Lab G1",
            session_type="lab",
            weekly_frequency=1,
            consecutive_periods=3,
            scope="group",
            section_codes=("SE-1A",),
            group="G1",
            teachers=("Mr. Bekele",),
            min_capacity=25,
            required_room_type="lab",
            required_features=("computers",),
            row=6,
            pair_key="SE1A-DB",
        ),
        Session(
            code="SE1A-CS104-LAB-G2",
            course_code="CS104",
            name="DB Lab G2",
            session_type="lab",
            weekly_frequency=1,
            consecutive_periods=2,
            scope="group",
            section_codes=("SE-1A",),
            group="G2",
            teachers=("Mr. Bekele",),
            min_capacity=25,
            required_room_type="lab",
            required_features=("computers",),
            row=7,
            pair_key="SE1A-DB",
        ),
        # Standalone single lab for SE-1A (tests one_lab_per_half_day / lab_mix!)
        Session(
            code="SE1A-CS101-LAB",
            course_code="CS101",
            name="Intro Single Lab",
            session_type="lab",
            weekly_frequency=1,
            consecutive_periods=2,
            scope="group",
            section_codes=("SE-1A",),
            group="G1",
            teachers=("Ms. Chaltu",),
            min_capacity=25,
            required_room_type="lab",
            required_features=("computers",),
            row=8,
        ),
    )
    return ImportData(
        settings=settings,
        time_blocks=_standard_blocks(),
        teachers=teachers,
        rooms=rooms,
        sections=sections,
        courses=courses,
        sessions=sessions,
    )


@pytest.mark.parametrize("band_mode", [False, True])
def test_exhaustive_equivalence_synthetic_all_rules(band_mode: bool) -> None:
    """Every candidate (day, block, room) for every session MUST agree 100% with full validator."""
    data = _rich_synthetic_data(band_mode=band_mode)
    solved = solve(data, SolveOptions(time_limit_seconds=10, random_seed=42))
    assert solved.status in {"OPTIMAL", "FEASIBLE"}
    base_report = validate(data, solved.placements)
    assert base_report.ok, base_report.violations

    teaching_blocks = [b for b in data.time_blocks if b.kind == "teaching"]
    all_rooms = list(data.rooms.values())
    sessions_by_key = {normalize_key(s.code): s for s in data.sessions}

    # 1. Exhaustive check_candidate_fast vs full move_session / move_lab_pair + validate()
    checked_candidates = 0
    for p in solved.placements:
        partner_idx = find_pair_partner_index(data, solved.placements, p.session_code, p.occurrence)
        for day in data.settings.working_days:
            for blk_idx, blk in enumerate(data.time_blocks):
                if blk.kind != "teaching":
                    continue
                for room in all_rooms:
                    if partner_idx is not None:
                        # Test single-member move (must reject breaking pair unless unchanged!)
                        fast_ok_single, _ = check_candidate_fast(
                            data,
                            solved.placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=day,
                            start_block=blk.code,
                            room_code=room.code,
                            partner_start_block=None,
                        )
                        full_single = move_session(
                            data,
                            solved.placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=day,
                            start_block=blk.code,
                            room_code=room.code,
                        )
                        assert fast_ok_single == full_single.ok, (
                            f"Single-pair mismatch band_mode={band_mode} {p.session_code} "
                            f"day={day} blk={blk.code} room={room.code}: "
                            f"fast={fast_ok_single} vs full={full_single.ok} ({full_single.report.violations})"
                        )
                        checked_candidates += 1
                    else:
                        fast_ok, fast_reasons = check_candidate_fast(
                            data,
                            solved.placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=day,
                            start_block=blk.code,
                            room_code=room.code,
                        )
                        full = move_session(
                            data,
                            solved.placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=day,
                            start_block=blk.code,
                            room_code=room.code,
                        )
                        assert fast_ok == full.ok, (
                            f"Mismatch band_mode={band_mode} {p.session_code}:{p.occurrence} "
                            f"day={day} blk={blk.code} room={room.code}: "
                            f"fast={fast_ok} ({fast_reasons}) vs full={full.ok} ({full.report.violations})"
                        )
                        checked_candidates += 1

    assert checked_candidates >= 1000

    # 2. Full compute_feasible_moves verification (valid rooms, blocked slots, swaps, quality deltas)
    base_metrics = version_metrics(data, solved.placements)
    base_total_distinct = sum(r["distinct_rooms"] for r in base_metrics["rooms_per_section"])

    for p in solved.placements:
        feas = compute_feasible_moves(
            data, solved.placements, session_code=p.session_code, occurrence=p.occurrence
        )
        sess = sessions_by_key[normalize_key(p.session_code)]
        compatible = [r for r in all_rooms if room_fits(r, sess)]

        for slot in feas.slots:
            valid_room_codes = {vr.room_code for vr in slot.valid_rooms}
            if feas.is_lab_pair:
                if slot.valid:
                    assert slot.partner_start_block is not None
                    for vr in slot.valid_rooms:
                        full = move_lab_pair(
                            data,
                            solved.placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=slot.day,
                            primary_start_block=slot.primary_start_block,
                            partner_start_block=slot.partner_start_block,
                            room_code=vr.room_code,
                        )
                        assert full.ok, f"Pair valid room failed full validator: {full.report.violations}"
                elif slot.partner_start_block is not None:
                    # Slot was blocked for all compatible rooms -> confirm none passes full validator
                    for room in compatible:
                        full = move_lab_pair(
                            data,
                            solved.placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=slot.day,
                            primary_start_block=slot.primary_start_block,
                            partner_start_block=slot.partner_start_block,
                            room_code=room.code,
                        )
                        assert not full.ok, (
                            f"Blocked pair slot unexpectedly passed full validator: "
                            f"{p.session_code} day={slot.day} {slot.primary_start_block}/{slot.partner_start_block} {room.code}"
                        )
            else:
                for room in compatible:
                    full = move_session(
                        data,
                        solved.placements,
                        session_code=p.session_code,
                        occurrence=p.occurrence,
                        day=slot.day,
                        start_block=slot.start_block,
                        room_code=room.code,
                    )
                    assert (room.code in valid_room_codes) == full.ok, (
                        f"compute_feasible_moves mismatch band_mode={band_mode} {p.session_code}:{p.occurrence} "
                        f"day={slot.day} {slot.start_block} {room.code}: "
                        f"in_valid={room.code in valid_room_codes} vs full={full.ok}"
                    )
                    if room.code in valid_room_codes:
                        vr = next(v for v in slot.valid_rooms if v.room_code == room.code)
                        new_m = version_metrics(data, full.placements)
                        new_distinct = sum(r["distinct_rooms"] for r in new_m["rooms_per_section"])
                        assert vr.quality_delta.idle_periods_delta == (
                            new_m["total_gaps"] - base_metrics["total_gaps"]
                        )
                        assert vr.quality_delta.long_days_delta == (
                            new_m["group_days_over_8_periods"]
                            - base_metrics["group_days_over_8_periods"]
                        )
                        assert vr.quality_delta.room_changes_delta == (
                            new_distinct - base_total_distinct
                        )

            # Verify every swap candidate passes full swap_sessions() with 0 violations
            for sc in slot.swap_candidates:
                sw = swap_sessions(
                    data,
                    solved.placements,
                    first_session_code=p.session_code,
                    first_occurrence=p.occurrence,
                    second_session_code=sc.session_code,
                    second_occurrence=sc.occurrence,
                )
                assert sw.ok, f"Swap candidate failed full validator: {sw.report.violations}"
                sw_m = version_metrics(data, sw.placements)
                assert sc.quality_delta.idle_periods_delta == (
                    sw_m["total_gaps"] - base_metrics["total_gaps"]
                )
                assert sc.quality_delta.long_days_delta == (
                    sw_m["group_days_over_8_periods"] - base_metrics["group_days_over_8_periods"]
                )


def test_special_cases_pair_combined_repeated_day_home_room_ranking() -> None:
    data = _rich_synthetic_data(band_mode=True)
    solved = solve(data, SolveOptions(time_limit_seconds=10, random_seed=7))
    assert validate(data, solved.placements).ok

    # 1. Lab pair reports is_lab_pair=True and moves both G1 & G2 atomically
    g1_place = next(p for p in solved.placements if p.session_code == "SE1A-CS104-LAB-G1")
    feas_pair = compute_feasible_moves(data, solved.placements, session_code=g1_place.session_code)
    assert feas_pair.is_lab_pair is True
    assert feas_pair.partner_session_code == "SE1A-CS104-LAB-G2"
    valid_other = [s for s in feas_pair.slots if s.valid and not s.is_current]
    assert valid_other, "Expected at least one valid half-day for lab pair move"
    target = valid_other[0]
    assert target.partner_start_block is not None
    moved_pair = move_lab_pair(
        data,
        solved.placements,
        session_code=g1_place.session_code,
        day=target.day,
        primary_start_block=target.primary_start_block,
        partner_start_block=target.partner_start_block,
        room_code=target.valid_rooms[0].room_code,
    )
    assert moved_pair.ok
    new_g1 = next(p for p in moved_pair.placements if p.session_code == "SE1A-CS104-LAB-G1")
    new_g2 = next(p for p in moved_pair.placements if p.session_code == "SE1A-CS104-LAB-G2")
    assert new_g1.day == target.day and new_g2.day == target.day
    assert new_g1.room_code == new_g2.room_code == target.valid_rooms[0].room_code

    # 2. Combined lecture with co-teachers reports is_combined=True and both sections/teachers
    feas_comb = compute_feasible_moves(data, solved.placements, session_code="COMB-CS102-LEC")
    assert feas_comb.is_combined is True
    assert set(feas_comb.section_codes) == {"SE-1A", "SE-1B"}
    assert set(feas_comb.teachers) == {"Mr. Bekele", "Ms. Chaltu"}
    # Ms. Chaltu unavailable at P1 -> all P1 slots must have 'availability' blocking reason
    p1_slots = [s for s in feas_comb.slots if s.start_block == "P1"]
    assert all(not s.valid for s in p1_slots)
    assert all(any(r.kind == "availability" for r in s.blocking_reasons) for s in p1_slots)

    # 3. weekly_frequency=2 blocks repeated_day on the other occurrence's day
    occ0 = next(p for p in solved.placements if p.session_code == "SE1A-CS101-LEC" and p.occurrence == 0)
    occ1 = next(p for p in solved.placements if p.session_code == "SE1A-CS101-LEC" and p.occurrence == 1)
    assert occ0.day != occ1.day
    feas_rep = compute_feasible_moves(data, solved.placements, session_code="SE1A-CS101-LEC", occurrence=0)
    same_day_as_occ1 = [s for s in feas_rep.slots if s.day == occ1.day and s.start_block in {"P1", "P6"}]
    assert all(not s.valid for s in same_day_as_occ1)
    assert all(any(r.kind == "repeated_day" for r in s.blocking_reasons) for s in same_day_as_occ1)

    # 4. Home room ranked FIRST among valid rooms when free
    valid_rep = [s for s in feas_rep.slots if s.valid and len(s.valid_rooms) >= 2]
    for s in valid_rep:
        room_codes = [vr.room_code for vr in s.valid_rooms]
        if "LH-1" in room_codes:
            assert s.valid_rooms[0].room_code == "LH-1"
            assert s.valid_rooms[0].is_home_room is True

    # 5. Lab pair accepts drops on EITHER band cell (G2 band P1/P6 AND G1 band P3/P8) for BOTH G1 and G2
    for member_code in ("SE1A-CS104-LAB-G1", "SE1A-CS104-LAB-G2"):
        feas_m = compute_feasible_moves(data, solved.placements, session_code=member_code)
        valid_by_day_half: dict[tuple[int, str], set[str]] = {}
        for s in feas_m.slots:
            if s.valid and not s.is_current:
                half = "am" if s.start_block in {"P1", "P2", "P3", "P4", "P5"} else "pm"
                valid_by_day_half.setdefault((s.day, half), set()).add(s.start_block)
        assert valid_by_day_half, f"Expected at least one valid half-day for {member_code}"
        for (d, half), start_codes in valid_by_day_half.items():
            expected_pair_bands = {"P1", "P3"} if half == "am" else {"P6", "P8"}
            assert expected_pair_bands.issubset(start_codes), (
                f"{member_code} day={d} {half} should accept both band cells {expected_pair_bands}, got {start_codes}"
            )

    # 6. Whole-section student group clashes merge G1 & G2 into one clean line; band & block wording is concise
    sec1a_lec = next(p for p in solved.placements if p.session_code == "SE1A-CS101-LEC" and p.occurrence == 0)
    sec1a_lec3 = next(p for p in solved.placements if p.session_code == "SE1A-CS103-LEC3")
    feas_w = compute_feasible_moves(data, solved.placements, session_code=sec1a_lec.session_code, occurrence=0)
    # Check band message on P3 (2-period session cannot start at 3-period band P3)
    p3_slot = next(s for s in feas_w.slots if s.day == sec1a_lec.day and s.start_block == "P3")
    band_reasons = [r for r in p3_slot.blocking_reasons if r.kind == "band"]
    assert band_reasons
    assert "must start at" in band_reasons[0].message.lower()
    assert "outside the allowed" not in band_reasons[0].message.lower()
    # Check block message on P10 (only 1 period remaining for 2-period lecture)
    p10_slot = next(s for s in feas_w.slots if s.day == sec1a_lec.day and s.start_block == "P10")
    block_reasons = [r for r in p10_slot.blocking_reasons if r.kind == "block"]
    assert block_reasons and "consecutive periods" in block_reasons[0].message.lower()
    # Check merged whole-section group clash on another whole-section class of SE-1A
    # (Find a slot where SE-1A's 2-period combined lecture sits, or force check via check_candidate_fast)
    comb_place = next(p for p in solved.placements if p.session_code == "COMB-CS102-LEC")
    comb_blk = next(b.code for b in data.time_blocks if b.kind == "teaching" and b.start == comb_place.start)
    clash_slot = next(s for s in feas_w.slots if s.day == comb_place.day and s.start_block == comb_blk)
    gc_reasons = [r for r in clash_slot.blocking_reasons if r.kind == "group_clash"]
    assert len(gc_reasons) == 1, f"Expected merged group clash, got {gc_reasons}"
    assert "SE-1A has Discrete Mathematics then." == gc_reasons[0].message
    assert "G1" not in gc_reasons[0].message and "G2" not in gc_reasons[0].message
    void = sec1a_lec3
    assert void is not None


@pytest.fixture(scope="module")
def real_sample_solved():
    assert REAL_SAMPLE.exists(), f"Missing real sample at {REAL_SAMPLE}"
    parsed = read_workbook(REAL_SAMPLE)
    assert parsed.ok and parsed.data is not None
    result = solve(parsed.data, SolveOptions(time_limit_seconds=30, random_seed=101))
    assert result.status in {"OPTIMAL", "FEASIBLE"}
    report = validate(parsed.data, result.placements)
    assert report.ok, f"Real sample solve had violations: {report.violations}"
    return parsed.data, result.placements


def test_real_sample_equivalence_across_diverse_sessions(real_sample_solved) -> None:
    """Critical correctness test on the real 386-session sample: fast checker agrees 100% with validator."""
    data, placements = real_sample_solved
    sessions_by_key = {normalize_key(s.code): s for s in data.sessions}

    # Select 20 diverse sessions: lectures, tutorials, lab pairs (G1 & G2), single labs, co-teacher labs
    lectures = [p for p in placements if sessions_by_key[normalize_key(p.session_code)].session_type == "lecture"][:8]
    lab_pairs = [
        p for p in placements
        if find_pair_partner_index(data, placements, p.session_code, p.occurrence) is not None
    ][:6]
    co_teacher = [
        p for p in placements
        if len(sessions_by_key[normalize_key(p.session_code)].teachers) > 1
    ][:4]
    single_labs = [
        p for p in placements
        if is_lab_session(sessions_by_key[normalize_key(p.session_code)])
        and find_pair_partner_index(data, placements, p.session_code, p.occurrence) is None
    ][:2]

    sample = []
    seen = set()
    for p in (*lectures, *lab_pairs, *co_teacher, *single_labs):
        k = (p.session_code, p.occurrence)
        if k not in seen:
            seen.add(k)
            sample.append(p)
    assert len(sample) >= 16

    verified_slots = 0
    for p in sample:
        feas = compute_feasible_moves(data, placements, session_code=p.session_code, occurrence=p.occurrence)
        sess = sessions_by_key[normalize_key(p.session_code)]
        compatible = [r for r in data.rooms.values() if room_fits(r, sess)]

        for slot in feas.slots:
            verified_slots += 1
            valid_codes = {vr.room_code for vr in slot.valid_rooms}
            if feas.is_lab_pair:
                if slot.valid:
                    assert slot.partner_start_block is not None
                    # Verify first and last valid room against full validator
                    check_rooms = [slot.valid_rooms[0].room_code]
                    if len(slot.valid_rooms) > 1:
                        check_rooms.append(slot.valid_rooms[-1].room_code)
                    for rc in check_rooms:
                        full = move_lab_pair(
                            data,
                            placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=slot.day,
                            primary_start_block=slot.primary_start_block,
                            partner_start_block=slot.partner_start_block,
                            room_code=rc,
                        )
                        assert full.ok, f"Real sample pair valid mismatch: {full.report.violations}"
                elif slot.partner_start_block is not None:
                    # Verify blocked slot fails for compatible rooms
                    for r in compatible[:4]:
                        full = move_lab_pair(
                            data,
                            placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=slot.day,
                            primary_start_block=slot.primary_start_block,
                            partner_start_block=slot.partner_start_block,
                            room_code=r.code,
                        )
                        assert not full.ok, f"Real sample pair blocked mismatch on {p.session_code} {slot}"
            else:
                if slot.valid:
                    for vr in slot.valid_rooms[:3]:
                        full = move_session(
                            data,
                            placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=slot.day,
                            start_block=slot.start_block,
                            room_code=vr.room_code,
                        )
                        assert full.ok, f"Real sample valid mismatch: {full.report.violations}"
                else:
                    # Check at least 3 compatible rooms (including current room) fail full validator
                    probe_rooms = [p.room_code] + [r.code for r in compatible[:3] if r.code != p.room_code]
                    for rc in probe_rooms:
                        full = move_session(
                            data,
                            placements,
                            session_code=p.session_code,
                            occurrence=p.occurrence,
                            day=slot.day,
                            start_block=slot.start_block,
                            room_code=rc,
                        )
                        assert not full.ok, (
                            f"Real sample blocked slot passed full validator: "
                            f"{p.session_code} day={slot.day} {slot.start_block} {rc} reasons={slot.blocking_reasons}"
                        )
            for sc in slot.swap_candidates:
                sw = swap_sessions(
                    data,
                    placements,
                    first_session_code=p.session_code,
                    first_occurrence=p.occurrence,
                    second_session_code=sc.session_code,
                    second_occurrence=sc.occurrence,
                )
                assert sw.ok, f"Real sample swap mismatch: {sw.report.violations}"

    assert verified_slots >= 800


def test_real_sample_feasibility_performance_under_500ms(real_sample_solved) -> None:
    """Performance test on the 386-session real sample: target strictly < 500 ms per session."""
    data, placements = real_sample_solved
    assert len(placements) == 386

    # Pick 12 sessions: 6 lectures + 6 lab pairs
    sessions_by_key = {normalize_key(s.code): s for s in data.sessions}
    probes = (
        [p for p in placements if sessions_by_key[normalize_key(p.session_code)].session_type == "lecture"][:6]
        + [
            p for p in placements
            if find_pair_partner_index(data, placements, p.session_code, p.occurrence) is not None
        ][:6]
    )

    timings_ms: list[float] = []
    for p in probes:
        t0 = time.perf_counter()
        res = compute_feasible_moves(data, placements, session_code=p.session_code, occurrence=p.occurrence)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        timings_ms.append(elapsed_ms)
        assert len(res.slots) == 50  # 5 working days x 10 teaching periods

    max_ms = max(timings_ms)
    mean_ms = sum(timings_ms) / len(timings_ms)
    print(f"\n[PERF 386-session real sample] mean={mean_ms:.2f}ms max={max_ms:.2f}ms samples={[round(x, 2) for x in timings_ms]}")
    assert max_ms < 500.0, f"Feasibility exceeded 500ms target: max={max_ms:.2f}ms"
