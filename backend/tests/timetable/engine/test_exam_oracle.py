"""Randomized oracle test & Stage B -> joint fallback tests for the exam CP-SAT solver."""

from __future__ import annotations

import random

from app.modules.timetable.engine.exam import (
    ExamImportData,
    ExamInvigilator,
    ExamItem,
    ExamPlacement,
    ExamRoom,
    ExamSection,
    ExamSettings,
    ExamSlot,
    ExamSolveResult,
    solve_exams,
    solve_exams_joint,
    validate_exams,
)
import app.modules.timetable.engine.exam.solver as exam_solver
from app.modules.timetable.engine.keys import normalize_key


def _make_random_instance(rng: random.Random, idx: int) -> ExamImportData:
    n_days = rng.randint(1, 3)
    days = tuple(f"{7 + d}/3/2019" for d in range(n_days))

    # Mix disjoint shifts and 2-way/3-way overlapping start times
    slot_palette = [
        ("S1", "2:00 EC", 480),
        ("S2", "3:30 EC", 570),
        ("S3", "4:30 EC", 630),
        ("S4", "8:00 EC", 840),
    ]
    n_slots = rng.randint(2, 4)
    chosen_slots = rng.sample(slot_palette, k=n_slots)
    chosen_slots.sort(key=lambda x: x[2])
    slots = tuple(
        ExamSlot(code=c, label=lbl, order=o, row=o + 2, start_minute=sm, duration_minutes=180)
        for o, (c, lbl, sm) in enumerate(chosen_slots)
    )

    n_rooms = rng.randint(2, 4)
    rooms = {
        normalize_key(f"R{r}"): ExamRoom(
            code=f"R{r}",
            building="B1",
            capacity=rng.choice([30, 45, 60, 80, 100]),
            row=r + 2,
        )
        for r in range(n_rooms)
    }

    n_secs = rng.randint(2, 5)
    sec_list = []
    sections: dict[str, ExamSection] = {}
    for s in range(n_secs):
        sc = f"S{s}"
        sec_list.append(sc)
        sections[normalize_key(sc)] = ExamSection(
            code=sc,
            program="CS",
            year=2 + (s % 3),
            enrollment=rng.choice([25, 40, 55, 75, 90]),
            display_name=sc,
            row=s + 2,
        )

    n_inv = rng.randint(0, 2)
    inv_list = []
    invigilators: dict[str, ExamInvigilator] = {}
    for iv in range(n_inv):
        name = f"Inv{iv}"
        inv_list.append(name)
        avail = tuple(rng.sample(days, k=rng.randint(1, len(days)))) if rng.random() < 0.4 else ()
        invigilators[normalize_key(name)] = ExamInvigilator(name=name, available_days=avail, row=iv + 2)

    n_exams = rng.randint(2, 6)
    slot_codes = [sl.code for sl in slots]
    exams: list[ExamItem] = []
    for e in range(n_exams):
        sc = rng.choice(sec_list)
        cmn = ""
        if rng.random() < 0.25:
            cmn = f"G{rng.randint(0, 1)}"
        allowed: tuple[str, ...] = ()
        if rng.random() < 0.3:
            allowed = tuple(rng.sample(slot_codes, k=rng.randint(1, len(slot_codes))))
        invs: tuple[str, ...] = ()
        if inv_list and rng.random() < 0.35:
            invs = (rng.choice(inv_list),)
        exams.append(
            ExamItem(
                code=f"EX-{idx}-{e}",
                course_code=f"C{e}",
                course_name=f"Course {e}",
                section_codes=(sc,),
                common_group=cmn,
                invigilators=invs,
                min_capacity=0,
                row=e + 2,
                allowed_slot_codes=allowed,
            )
        )

    min_rest = rng.choice([0, 0, 1])
    min_rest_hard = bool(min_rest > 0 and rng.random() < 0.5)
    return ExamImportData(
        settings=ExamSettings(
            title=f"Oracle #{idx}",
            exam_days=days,
            exam_duration_minutes=180,
            w_exam_room_stability=30,
            min_rest_days=min_rest,
            min_rest_days_hard=min_rest_hard,
            seating_ratio=1.0,
        ),
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators=invigilators,
        exams=tuple(exams),
    )


def test_randomized_300_instances_match_joint_oracle() -> None:
    """Compare two-stage + fallback solver against the pure joint CP-SAT oracle on 300 instances."""
    rng = random.Random(202604)
    n_instances = 300
    feasible_count = 0
    infeasible_count = 0
    for idx in range(n_instances):
        data = _make_random_instance(rng, idx)
        oracle = solve_exams_joint(data, time_limit_seconds=5, random_seed=1)
        actual = solve_exams(data, time_limit_seconds=5, random_seed=1)

        assert oracle.status in {"OPTIMAL", "FEASIBLE", "INFEASIBLE"}, (idx, oracle.status)
        assert actual.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE", "INFEASIBLE"}, (
            idx,
            actual.status,
            actual.diagnostics,
        )
        oracle_feas = oracle.status in {"OPTIMAL", "FEASIBLE"}
        actual_feas = actual.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}
        assert actual_feas == oracle_feas, (
            f"Mismatch on instance #{idx}: oracle={oracle.status}, actual={actual.status}, "
            f"diag={actual.diagnostics}"
        )
        if actual_feas:
            feasible_count += 1
            rep = validate_exams(data, actual.placements)
            assert rep.ok, f"Validator failed on instance #{idx}: {rep.as_dict()}"
        else:
            infeasible_count += 1

    # Ensure both feasible and infeasible cases were thoroughly exercised
    assert feasible_count > 50, feasible_count
    assert infeasible_count > 50, infeasible_count


def test_stage_b_failure_triggers_joint_fallback_and_handles_timeout_and_infeasible(monkeypatch) -> None:
    """Verify fallback returns OPTIMAL on success, UNKNOWN on timeout, INFEASIBLE only if proven."""
    days = ("7/3/2019", "8/3/2019")
    slots = (ExamSlot("AM", "2:30 EC", 0, 2, start_minute=510, duration_minutes=180),)
    rooms = {
        normalize_key("R1"): ExamRoom("R1", "B1", 60, 2),
        normalize_key("R2"): ExamRoom("R2", "B1", 60, 3),
    }
    sections = {
        normalize_key("CS-2A"): ExamSection("CS-2A", "CS", 2, 40, "CS-2A", 2),
        normalize_key("CS-2B"): ExamSection("CS-2B", "CS", 2, 40, "CS-2B", 3),
    }
    exams = (
        ExamItem("E1", "C1", "Course 1", ("CS-2A",), "", (), 0, 2),
        ExamItem("E2", "C2", "Course 2", ("CS-2B",), "", (), 0, 3),
    )
    data = ExamImportData(
        settings=ExamSettings("Fallback Test", days, exam_duration_minutes=180),
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )

    # 1. Force Stage B failure -> fallback solves globally and returns plain OPTIMAL (NOT STAGE_OPTIMAL)
    monkeypatch.setattr(
        exam_solver,
        "_solve_rooms_for_schedule",
        lambda *args, **kwargs: ("INFEASIBLE", None, 0.0),
    )
    res_ok = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res_ok.status == "OPTIMAL"
    assert validate_exams(data, res_ok.placements).ok

    # 2. Force joint fallback timeout -> UNKNOWN with plain message (NOT INFEASIBLE)
    monkeypatch.setattr(
        exam_solver,
        "solve_exams_joint",
        lambda *args, **kwargs: ExamSolveResult(
            "UNKNOWN", (), 100, None, ("Exam solver reached its time limit before finding a valid schedule.",), 1
        ),
    )
    res_to = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res_to.status == "UNKNOWN"
    assert "time limit" in res_to.diagnostics[0].lower()

    # 3. Force joint fallback proven INFEASIBLE -> INFEASIBLE
    monkeypatch.setattr(
        exam_solver,
        "solve_exams_joint",
        lambda *args, **kwargs: ExamSolveResult(
            "INFEASIBLE", (), 50, None, ("No valid exam schedule could satisfy all hard constraints.",), 1
        ),
    )
    res_inf = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res_inf.status == "INFEASIBLE"


def test_validator_always_forbids_room_sharing_and_overlap() -> None:
    days = ("7/3/2019",)
    slots = (
        ExamSlot("S230", "2:30 EC", 0, 2, start_minute=510, duration_minutes=180),
        ExamSlot("S400", "4:00 EC", 1, 3, start_minute=600, duration_minutes=180),
    )
    rooms = {normalize_key("HALL"): ExamRoom("HALL", "B1", 500, 2)}
    sections = {
        normalize_key("A"): ExamSection("A", "CS", 2, 20, "A", 2),
        normalize_key("B"): ExamSection("B", "CS", 2, 20, "B", 3),
    }
    exams = (
        ExamItem("E1", "C1", "C1", ("A",), "", (), 0, 2),
        ExamItem("E2", "C2", "C2", ("B",), "", (), 0, 3),
    )
    data = ExamImportData(
        settings=ExamSettings("No Shared Room", days, exam_duration_minutes=180),
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    # Even with huge capacity (500 >= 20+20), sharing same slot is ALWAYS a room_clash
    rep_same = validate_exams(
        data,
        (ExamPlacement("E1", "7/3/2019", "S230", "HALL"), ExamPlacement("E2", "7/3/2019", "S230", "HALL")),
    )
    assert rep_same.count("room_clash") == 1
    # Overlapping slots in same room is ALWAYS a room_time_overlap
    rep_ov = validate_exams(
        data,
        (ExamPlacement("E1", "7/3/2019", "S230", "HALL"), ExamPlacement("E2", "7/3/2019", "S400", "HALL")),
    )
    assert rep_ov.count("room_time_overlap") == 1
