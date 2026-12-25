"""Pure exam engine tests (solver, 11-kind validator, AST isolation, 30-section benchmark)."""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

from app.modules.timetable.engine.exam import (
    EXAM_VALIDATOR_KINDS,
    ExamImportData,
    ExamInvigilator,
    ExamItem,
    ExamPlacement,
    ExamRoom,
    ExamSection,
    ExamSettings,
    ExamSlot,
    exam_summary,
    solve_exams,
    validate_exams,
)
from app.modules.timetable.engine.keys import normalize_key


def _small_exam_data() -> ExamImportData:
    """4 sections, 8 exams (4 in COMMON-ECON), 2 slots, 4 rooms, 4 invigilators."""
    days = ("Day 1", "Day 2", "Day 3", "Day 4", "Day 5")
    slots = (
        ExamSlot("MORNING", "2:30-5:30 (Morning)", 0, 2),
        ExamSlot("AFTERNOON", "8:00-11:00 (Afternoon)", 1, 3),
    )
    rooms = {
        normalize_key("R1"): ExamRoom("R1", "Main", 80, 2),
        normalize_key("R2"): ExamRoom("R2", "Main", 70, 3),
        normalize_key("R3"): ExamRoom("R3", "Main", 60, 4),
        normalize_key("R4"): ExamRoom("R4", "Annex", 50, 5),
    }
    sections = {
        normalize_key("CS-2A"): ExamSection("CS-2A", "CS", 2, 50, "CS 2nd A", 2),
        normalize_key("CS-2B"): ExamSection("CS-2B", "CS", 2, 50, "CS 2nd B", 3),
        normalize_key("SE-2A"): ExamSection("SE-2A", "SE", 2, 50, "SE 2nd A", 4),
        normalize_key("SE-2B"): ExamSection("SE-2B", "SE", 2, 50, "SE 2nd B", 5),
    }
    invigilators = {
        normalize_key("Inv 1"): ExamInvigilator("Inv 1", ("Day 1", "Day 2", "Day 3"), 2),
        normalize_key("Inv 2"): ExamInvigilator("Inv 2", (), 3),
        normalize_key("Inv 3"): ExamInvigilator("Inv 3", (), 4),
        normalize_key("Inv 4"): ExamInvigilator("Inv 4", (), 5),
    }
    exams = (
        ExamItem("EX-ECON-CS2A", "ECON101", "Economics", ("CS-2A",), "COMMON-ECON", ("Inv 1",), 50, 2),
        ExamItem("EX-ECON-CS2B", "ECON101", "Economics", ("CS-2B",), "COMMON-ECON", ("Inv 2",), 50, 3),
        ExamItem("EX-ECON-SE2A", "ECON101", "Economics", ("SE-2A",), "COMMON-ECON", ("Inv 3",), 50, 4),
        ExamItem("EX-ECON-SE2B", "ECON101", "Economics", ("SE-2B",), "COMMON-ECON", ("Inv 4",), 50, 5),
        ExamItem("EX-DB-CS2A", "CS201", "Database Systems", ("CS-2A",), "", ("Inv 1",), 50, 6),
        ExamItem("EX-DB-CS2B", "CS201", "Database Systems", ("CS-2B",), "", ("Inv 2",), 50, 7),
        ExamItem("EX-SE-SE2A", "SE201", "Software Eng", ("SE-2A",), "", ("Inv 3",), 50, 8),
        ExamItem("EX-SE-SE2B", "SE201", "Software Eng", ("SE-2B",), "", ("Inv 4",), 50, 9),
    )
    return ExamImportData(
        settings=ExamSettings("Small Exam Schedule", days, 10, 1),
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators=invigilators,
        exams=exams,
    )


def test_exam_engine_has_no_web_db_excel_or_pdf_imports():
    """Hard boundary check: engine/exam/ must stay pure Python + OR-Tools only."""
    exam_dir = (
        Path(__file__).resolve().parents[3]
        / "app"
        / "modules"
        / "timetable"
        / "engine"
        / "exam"
    )
    forbidden = ("fastapi", "sqlalchemy", "alembic", "starlette", "openpyxl", "reportlab")
    py_files = list(exam_dir.glob("*.py"))
    assert len(py_files) >= 4
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not any(bad in alias.name.lower() for bad in forbidden), (
                        f"{path.name} imports forbidden module {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").lower()
                assert not any(bad in mod for bad in forbidden), (
                    f"{path.name} imports from forbidden module {node.module}"
                )


def test_exam_validator_has_all_19_kinds():
    assert len(EXAM_VALIDATOR_KINDS) == 21
    assert "unknown_section" in EXAM_VALIDATOR_KINDS
    assert "unknown_invigilator" in EXAM_VALIDATOR_KINDS
    assert "room_time_overlap" in EXAM_VALIDATOR_KINDS
    assert "invigilator_time_overlap" in EXAM_VALIDATOR_KINDS
    assert "allowed_slot" in EXAM_VALIDATOR_KINDS
    assert "fixed_slot" in EXAM_VALIDATOR_KINDS
    assert "sunday_exam" in EXAM_VALIDATOR_KINDS
    assert "min_rest_days" in EXAM_VALIDATOR_KINDS
    assert "external_room_clash" in EXAM_VALIDATOR_KINDS
    assert "external_invigilator_clash" in EXAM_VALIDATOR_KINDS


def test_small_exam_schedule_solves_with_zero_violations_and_common_course_sync():
    data = _small_exam_data()
    summary = exam_summary(data)
    assert summary["exams"] == 8
    assert summary["common_groups"] == 1

    result = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert result.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, result.diagnostics
    assert len(result.placements) == len(data.exams)

    report = validate_exams(data, result.placements)
    assert report.ok, report.as_dict()
    assert len(report.violations) == 0

    by_code = {p.exam_code: p for p in result.placements}
    econ_slots = {
        (by_code[c].day, by_code[c].slot_code)
        for c in ("EX-ECON-CS2A", "EX-ECON-CS2B", "EX-ECON-SE2A", "EX-ECON-SE2B")
    }
    assert len(econ_slots) == 1, f"Common course not synchronized: {econ_slots}"

    exams_by_code = {e.code: e for e in data.exams}
    seen_sec_day: set[tuple[str, str]] = set()
    for p in result.placements:
        for sec in exams_by_code[p.exam_code].section_codes:
            key = (sec, p.day)
            assert key not in seen_sec_day, f"Section {sec} has >1 exam on {p.day}"
            seen_sec_day.add(key)


def test_exam_validator_catches_all_11_hard_rule_violations():
    data = _small_exam_data()
    result = solve_exams(data, time_limit_seconds=5, random_seed=1)
    base = list(result.placements)
    assert validate_exams(data, tuple(base)).ok

    idx_econ = next(i for i, p in enumerate(base) if p.exam_code == "EX-ECON-CS2A")
    other_slot = next(s.code for s in data.slots if s.code != base[idx_econ].slot_code)

    # 1. common_course_sync
    broken = list(base)
    broken[idx_econ] = replace(base[idx_econ], slot_code=other_slot)
    assert validate_exams(data, tuple(broken)).count("common_course_sync") >= 1

    # 2. section_daily_limit
    idx_db = next(i for i, p in enumerate(base) if p.exam_code == "EX-DB-CS2A")
    broken = list(base)
    broken[idx_db] = replace(base[idx_db], day=base[idx_econ].day, slot_code=other_slot)
    assert validate_exams(data, tuple(broken)).count("section_daily_limit") >= 1

    # 3. room_clash
    idx_other = next(i for i, p in enumerate(base) if p.exam_code == "EX-ECON-CS2B")
    broken = list(base)
    broken[idx_other] = replace(
        base[idx_other],
        day=base[idx_econ].day,
        slot_code=base[idx_econ].slot_code,
        room_code=base[idx_econ].room_code,
    )
    assert validate_exams(data, tuple(broken)).count("room_clash") >= 1

    # 4. invigilator_availability (Inv 1 only available Day 1..3; move to Day 5)
    broken = list(base)
    broken[idx_db] = replace(base[idx_db], day="Day 5")
    assert validate_exams(data, tuple(broken)).count("invigilator_availability") >= 1

    # 5. invigilator_clash (Inv 1 on two exams at same day & slot)
    broken = list(base)
    broken[idx_db] = replace(
        base[idx_db],
        day=base[idx_econ].day,
        slot_code=base[idx_econ].slot_code,
        room_code="R4",
    )
    assert validate_exams(data, tuple(broken)).count("invigilator_clash") >= 1

    # 6. room_capacity (require 90 seats, max room is 80)
    big_exams = tuple(
        replace(e, min_capacity=90) if e.code == "EX-DB-CS2A" else e for e in data.exams
    )
    assert validate_exams(replace(data, exams=big_exams), tuple(base)).count("room_capacity") >= 1

    # 7. room (unknown room)
    broken = list(base)
    broken[idx_db] = replace(base[idx_db], room_code="NO-SUCH-ROOM")
    assert validate_exams(data, tuple(broken)).count("room") >= 1

    # 8. day (unknown day)
    broken = list(base)
    broken[idx_db] = replace(base[idx_db], day="Day 99")
    assert validate_exams(data, tuple(broken)).count("day") >= 1

    # 9. slot (unknown slot)
    broken = list(base)
    broken[idx_db] = replace(base[idx_db], slot_code="MIDNIGHT")
    assert validate_exams(data, tuple(broken)).count("slot") >= 1

    # 10. occurrence (missing exam placement)
    assert validate_exams(data, tuple(base[:-1])).count("occurrence") >= 1

    # 11. unknown_exam
    broken = [*base, ExamPlacement("GHOST-EXAM", "Day 1", "MORNING", "R1")]
    assert validate_exams(data, tuple(broken)).count("unknown_exam") >= 1


def test_infeasible_exam_schedule_returns_diagnostics():
    base = _small_exam_data()
    # Require capacity 500 -> no fitting room
    exams = tuple(
        replace(e, min_capacity=500) if e.code == "EX-DB-CS2A" else e for e in base.exams
    )
    result = solve_exams(replace(base, exams=exams), time_limit_seconds=5, random_seed=1)
    assert result.status == "INFEASIBLE"
    assert result.placements == ()
    assert result.diagnostics
    assert any("EX-DB-CS2A" in msg for msg in result.diagnostics)


def test_large_synthetic_exam_schedule_30_sections_40_exams_4_common_groups():
    """Benchmark exam solver on 30 sections, 40 exams, and 4 common groups."""
    days = tuple(f"Day {d}" for d in range(1, 11))
    slots = (
        ExamSlot("MORNING", "2:30-5:30 (Morning)", 0, 2),
        ExamSlot("AFTERNOON", "8:00-11:00 (Afternoon)", 1, 3),
    )
    rooms = {
        normalize_key(f"R-{i:02d}"): ExamRoom(f"R-{i:02d}", "Main", 70, i + 1)
        for i in range(1, 16)
    }
    sections = {
        normalize_key(f"SEC-{i:02d}"): ExamSection(
            f"SEC-{i:02d}", "Computing", (i % 4) + 2, 50, f"Section {i:02d}", i + 1
        )
        for i in range(1, 31)
    }
    invigilators = {
        normalize_key(f"Invigilator {i:02d}"): ExamInvigilator(
            f"Invigilator {i:02d}", (), i + 1
        )
        for i in range(1, 21)
    }

    exams: list[ExamItem] = []
    row_idx = 2
    for g in range(1, 5):
        for offset in range(5):
            sec_num = (g - 1) * 5 + offset + 1
            sec_code = f"SEC-{sec_num:02d}"
            exams.append(
                ExamItem(
                    code=f"EX-CMN{g}-{sec_code}",
                    course_code=f"CMN10{g}",
                    course_name=f"Common Course {g}",
                    section_codes=(sec_code,),
                    common_group=f"COMMON-{g}",
                    invigilators=(f"Invigilator {((g - 1) * 5 + offset) % 20 + 1:02d}",),
                    min_capacity=50,
                    row=row_idx,
                )
            )
            row_idx += 1

    for idx in range(1, 21):
        sec_num = ((idx - 1) % 30) + 1
        sec_code = f"SEC-{sec_num:02d}"
        exams.append(
            ExamItem(
                code=f"EX-DEPT-{idx:02d}",
                course_code=f"DEPT3{idx:02d}",
                course_name=f"Department Course {idx}",
                section_codes=(sec_code,),
                common_group="",
                invigilators=(f"Invigilator {(idx % 20) + 1:02d}",),
                min_capacity=50,
                row=row_idx,
            )
        )
        row_idx += 1

    assert len(sections) == 30
    assert len(exams) == 40
    data = ExamImportData(
        settings=ExamSettings("Synthetic 30-Section Exam Schedule", days, 30, 1),
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators=invigilators,
        exams=tuple(exams),
    )

    result = solve_exams(data, time_limit_seconds=30, random_seed=1)
    assert result.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, result.diagnostics
    assert len(result.placements) == 40

    report = validate_exams(data, result.placements)
    assert report.ok, report.as_dict()
    assert len(report.violations) == 0

    by_code = {p.exam_code: p for p in result.placements}
    for g in range(1, 5):
        slots_used = {
            (by_code[e.code].day, by_code[e.code].slot_code)
            for e in data.exams
            if e.common_group == f"COMMON-{g}"
        }
        assert len(slots_used) == 1, f"COMMON-{g} not synced: {slots_used}"


def test_exam_slot_balance_even_and_odd_counts_prefer_morning_on_tie():
    """Soft slot balance spreads unrestricted exams ~50/50 and leans slightly Morning on odd counts."""
    from collections import Counter

    from app.modules.timetable.engine.exam import solve_exams_joint

    days = ("Day 1", "Day 2", "Day 3")
    slots = (
        ExamSlot("AM", "Morning", 0, 2, start_minute=510, duration_minutes=90),
        ExamSlot("PM", "Afternoon", 1, 3, start_minute=840, duration_minutes=90),
    )
    rooms = {
        normalize_key(f"R{i}"): ExamRoom(f"R{i}", "Main", 60, i + 1) for i in range(1, 7)
    }
    sections = {
        normalize_key(f"S{i}"): ExamSection(f"S{i}", "CS", 2, 40, f"S{i}", i + 1)
        for i in range(1, 13)
    }

    def _make_data(n_exams: int, w_bal: int = 5) -> ExamImportData:
        exams = tuple(
            ExamItem(
                code=f"EX-{i:02d}",
                course_code=f"CS{100 + i}",
                course_name=f"Course {i}",
                section_codes=(f"S{i}",),
                common_group="",
                invigilators=(),
                min_capacity=40,
                row=i + 1,
            )
            for i in range(1, n_exams + 1)
        )
        return ExamImportData(
            settings=ExamSettings(
                "Balance Test",
                days,
                solver_time_limit_seconds=10,
                random_seed=7,
                w_exam_slot_balance=w_bal,
            ),
            slots=slots,
            rooms=rooms,
            sections=sections,
            invigilators={},
            exams=exams,
        )

    # Even count (12 exams, 2 slots -> 6 AM, 6 PM) in both two-stage and joint solvers
    even_data = _make_data(12)
    res_even = solve_exams(even_data, time_limit_seconds=10, random_seed=7)
    assert res_even.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, res_even.diagnostics
    assert validate_exams(even_data, res_even.placements).ok
    c_even = Counter(p.slot_code for p in res_even.placements)
    assert c_even["AM"] == 6 and c_even["PM"] == 6, c_even

    res_even_joint = solve_exams_joint(even_data, time_limit_seconds=10, random_seed=7)
    assert res_even_joint.status in {"OPTIMAL", "FEASIBLE"}, res_even_joint.diagnostics
    assert validate_exams(even_data, res_even_joint.placements).ok
    c_even_j = Counter(p.slot_code for p in res_even_joint.placements)
    assert c_even_j["AM"] == 6 and c_even_j["PM"] == 6, c_even_j

    # Odd count (11 exams -> 6 AM, 5 PM thanks to Morning tie-breaker)
    odd_data = _make_data(11)
    res_odd = solve_exams(odd_data, time_limit_seconds=10, random_seed=7)
    assert res_odd.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, res_odd.diagnostics
    assert validate_exams(odd_data, res_odd.placements).ok
    c_odd = Counter(p.slot_code for p in res_odd.placements)
    assert c_odd["AM"] == 6 and c_odd["PM"] == 5, c_odd


def test_exam_slot_balance_never_breaks_hard_allowed_slot_codes():
    """Hard allowed_slot_codes=('PM',) must stay 100% in PM even with soft slot balance active."""
    from app.modules.timetable.engine.exam import solve_exams_joint

    days = ("Day 1", "Day 2", "Day 3")
    slots = (
        ExamSlot("AM", "Morning", 0, 2, start_minute=510, duration_minutes=90),
        ExamSlot("PM", "Afternoon", 1, 3, start_minute=840, duration_minutes=90),
    )
    rooms = {normalize_key(f"R{i}"): ExamRoom(f"R{i}", "Main", 60, i + 1) for i in range(1, 5)}
    sections = {
        normalize_key(f"S{i}"): ExamSection(f"S{i}", "CS", 2, 40, f"S{i}", i + 1)
        for i in range(1, 7)
    }
    exams = tuple(
        ExamItem(
            code=f"EX-{i:02d}",
            course_code=f"CS{200 + i}",
            course_name=f"Afternoon Course {i}",
            section_codes=(f"S{i}",),
            common_group="",
            invigilators=(),
            min_capacity=40,
            row=i + 1,
            allowed_slot_codes=("PM",),
        )
        for i in range(1, 7)
    )
    data = ExamImportData(
        settings=ExamSettings(
            "PM Only Test",
            days,
            solver_time_limit_seconds=10,
            random_seed=3,
            w_exam_slot_balance=5,
        ),
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )

    for solver_fn in (solve_exams, solve_exams_joint):
        res = solver_fn(data, time_limit_seconds=10, random_seed=3)
        assert res.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, res.diagnostics
        assert validate_exams(data, res.placements).ok
        assert all(p.slot_code == "PM" for p in res.placements), res.placements
