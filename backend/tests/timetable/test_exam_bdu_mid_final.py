"""Tests for BDU mid & final exam scheduling rules (requirements 1–8).

All fixtures are strictly synthetic (no real student/staff data).
"""

from __future__ import annotations

from io import BytesIO
import os
from pathlib import Path
import time

from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
from app.core.roles import ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import app, create_app
from tests.core.conftest import SyncASGIClient
from app.modules.timetable.engine.ethiopian import (
    ethiopian_to_jdn,
    ethiopian_weekday,
    parse_ethiopian_date,
)
from app.modules.timetable.engine.exam import (
    DEFAULT_BDU_YEAR_USUAL_SLOTS,
    ExamImportData,
    ExamItem,
    ExamPlacement,
    ExamRoom,
    ExamSection,
    ExamSettings,
    ExamSlot,
    analyze_exam_schedule,
    find_cross_year_common_groups,
    move_exam,
    solve_exams,
    validate_exams,
)
from app.modules.timetable.exam_importer import analyze_bdu_flat_exam_sheet
from app.modules.timetable.models import (
    TTCourse,
    TTDepartment,
    TTOffering,
    TTRoom,
    TTSection,
    TTTerm,
)
from tests.core.conftest import SyncASGIClient

# Tir 2019 EC: 4/5..17/5 skipping Sundays 9/5 & 16/5 (Saturdays 8/5 & 15/5 included)
FINAL_DAYS_12 = (
    "4/5/2019",
    "5/5/2019",
    "6/5/2019",
    "7/5/2019",
    "8/5/2019",
    "10/5/2019",
    "11/5/2019",
    "12/5/2019",
    "13/5/2019",
    "14/5/2019",
    "15/5/2019",
    "17/5/2019",
)

BDU_FINAL_SLOTS = (
    ExamSlot("AM", "Morning (2:30-5:30 EC)", 0, 2, start_minute=510, duration_minutes=180, is_exception_only=False),
    ExamSlot("EX4", "Exception (4:00-7:00 EC)", 1, 3, start_minute=600, duration_minutes=180, is_exception_only=True),
    ExamSlot("PM", "Afternoon (8:00-11:00 EC)", 2, 4, start_minute=840, duration_minutes=180, is_exception_only=False),
)


@pytest.fixture()
def env():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db = SessionLocal()
    fac = get_or_create_default_faculty(db)
    officer = User(
        username="bdu_officer",
        password_hash=hash_password("pw"),
        role=ROLE_TIMETABLE_OFFICER,
        faculty_id=fac.id,
        is_active=True,
    )
    db.add(officer)
    db.commit()

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = SyncASGIClient(app)
    hdr = {"Authorization": f"Bearer {create_access_token(officer)}"}
    try:
        yield db, client, hdr, fac
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()


def _wait_job(client, hdr, job_id: int, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        st = client.get(f"/timetable/jobs/{job_id}", headers=hdr).json()
        if st["status"] in {"done", "failed", "cancelled"}:
            return st
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s")


def test_parse_ethiopian_date_accepts_ec_suffix() -> None:
    ed = parse_ethiopian_date("08/05/2019 E.C")
    assert (ed.day, ed.month, ed.year) == (8, 5, 2019)
    assert ethiopian_weekday(ed) == "Saturday"
    assert parse_ethiopian_date("17/05/2019 EC").day == 17
    assert parse_ethiopian_date("4/5/2019 E.C.").day == 4


def test_usual_time_per_year_400_exception_only_and_no_balance_preference() -> None:
    """Req #2: Year 2 -> 8:00, Year 3+ -> 2:30, 4:00 exception-only, editable, no AM/PM balance."""
    rooms = {
        "r1": ExamRoom("R1", "B1", 60, 2),
        "r2": ExamRoom("R2", "B1", 60, 3),
        "r3": ExamRoom("R3", "B1", 60, 4),
    }
    sections = {
        "cs-2a": ExamSection("CS-2A", "CS", 2, 40, "CS 2nd A", 2),
        "cs-3a": ExamSection("CS-3A", "CS", 3, 40, "CS 3rd A", 3),
        "cs-4a": ExamSection("CS-4A", "CS", 4, 40, "CS 4th A", 4),
    }
    exams = tuple(
        [
            ExamItem(f"EX-2-{i}", f"C20{i}", f"Y2 Course {i}", ("CS-2A",), "", (), 40, i + 2)
            for i in range(1, 5)
        ]
        + [
            ExamItem(f"EX-3-{i}", f"C30{i}", f"Y3 Course {i}", ("CS-3A",), "", (), 40, i + 10)
            for i in range(1, 5)
        ]
        + [
            ExamItem(f"EX-4-{i}", f"C40{i}", f"Y4 Course {i}", ("CS-4A",), "", (), 40, i + 20)
            for i in range(1, 5)
        ]
    )
    data = ExamImportData(
        settings=ExamSettings(
            title="Synthetic Final",
            exam_kind="final",
            exam_days=FINAL_DAYS_12,
            exam_duration_minutes=180,
            min_rest_days=1,
            min_rest_days_hard=True,
            year_usual_slots=DEFAULT_BDU_YEAR_USUAL_SLOTS,
        ),
        slots=BDU_FINAL_SLOTS,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    res = solve_exams(data, time_limit_seconds=10, random_seed=7)
    assert res.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, res.diagnostics
    report = validate_exams(data, res.placements)
    assert report.ok, report.violations

    # Every Year 2 exam is at PM (8:00), every Year 3 and Year 4 exam is at AM (2:30), ZERO at EX4 (4:00)
    by_code = {p.exam_code: p for p in res.placements}
    for i in range(1, 5):
        assert by_code[f"EX-2-{i}"].slot_code == "PM"
        assert by_code[f"EX-3-{i}"].slot_code == "AM"
        assert by_code[f"EX-4-{i}"].slot_code == "AM"

    # Unapproved placement in 4:00 or non-usual time is caught by independent validator
    bad_exc = list(res.placements)
    bad_exc[0] = ExamPlacement(bad_exc[0].exam_code, bad_exc[0].day, "EX4", bad_exc[0].room_code)
    rep_exc = validate_exams(data, tuple(bad_exc))
    assert any(v.kind == "exception_slot_unapproved" for v in rep_exc.violations)

    bad_yr = list(res.placements)
    bad_yr[0] = ExamPlacement("EX-2-1", by_code["EX-2-1"].day, "AM", by_code["EX-2-1"].room_code)
    rep_yr = validate_exams(data, tuple(bad_yr))
    assert any(v.kind == "year_usual_time" for v in rep_yr.violations)

    # Editable per term: swap Year 2 -> 2:30 and Year 3+ -> 8:00
    swapped_data = ExamImportData(
        settings=ExamSettings(
            title="Custom Year Times",
            exam_kind="final",
            exam_days=FINAL_DAYS_12,
            exam_duration_minutes=180,
            min_rest_days=1,
            min_rest_days_hard=True,
            year_usual_slots=(("2", "2:30"), ("3+", "8:00")),
        ),
        slots=BDU_FINAL_SLOTS,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    res2 = solve_exams(swapped_data, time_limit_seconds=10, random_seed=7)
    assert res2.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}
    by_code2 = {p.exam_code: p for p in res2.placements}
    assert all(by_code2[f"EX-2-{i}"].slot_code == "AM" for i in range(1, 5))
    assert all(by_code2[f"EX-3-{i}"].slot_code == "PM" for i in range(1, 5))


def test_finals_hard_rest_day_and_infeasibility_diagnostics() -> None:
    """Req #3 & #6: Hard >= 1 free day on finals; never silently relaxed; actionable diagnostics."""
    rooms = {"r1": ExamRoom("R1", "B1", 60, 2)}
    sections = {"cs-3a": ExamSection("CS-3A", "CS", 3, 40, "CS 3rd A", 2)}
    # 5 exams in 6 consecutive non-Sunday days (4/5..8/5, 10/5): max spaced with 1 free day = 4 (4,6,8,10)!
    tight_days = ("4/5/2019", "5/5/2019", "6/5/2019", "7/5/2019", "8/5/2019", "10/5/2019")
    exams = tuple(
        ExamItem(f"EX-{i}", f"C30{i}", f"Course {i}", ("CS-3A",), "", (), 40, i + 2)
        for i in range(1, 6)
    )
    data = ExamImportData(
        settings=ExamSettings(
            title="Tight Final",
            exam_kind="final",
            exam_days=tight_days,
            exam_duration_minutes=180,
            min_rest_days=1,
            min_rest_days_hard=True,
            year_usual_slots=DEFAULT_BDU_YEAR_USUAL_SLOTS,
        ),
        slots=BDU_FINAL_SLOTS,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    res = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res.status == "INFEASIBLE"
    assert res.placements == ()
    diag_txt = " ".join(res.diagnostics)
    assert "CS-3A" in diag_txt
    assert "free day" in diag_txt.lower() or "rest" in diag_txt.lower()

    # With an explicit officer rest-day exception on ONE exam, it fits AND analytics reports the exception
    exams_with_exc = list(exams)
    exams_with_exc[-1] = ExamItem(
        "EX-5",
        "C305",
        "Course 5",
        ("CS-3A",),
        "",
        (),
        40,
        7,
        rest_day_exception=True,
        rest_day_exception_reason="Dean approved tight window",
    )
    data_exc = ExamImportData(
        settings=data.settings,
        slots=data.slots,
        rooms=data.rooms,
        sections=data.sections,
        invigilators={},
        exams=tuple(exams_with_exc),
    )
    res_ok = solve_exams(data_exc, time_limit_seconds=5, random_seed=1)
    assert res_ok.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, res_ok.diagnostics
    assert validate_exams(data_exc, res_ok.placements).ok
    summary = analyze_exam_schedule(data_exc, res_ok.placements)
    assert len(summary["exceptions"]["rest_day_exceptions"]) >= 1
    assert summary["exceptions"]["rest_day_exceptions"][0]["reason"] == "Dean approved tight window"

    # Sunday exam day is rejected directly in solver
    sun_data = ExamImportData(
        settings=ExamSettings(
            title="Sunday Bad",
            exam_kind="final",
            exam_days=("8/5/2019", "9/5/2019", "10/5/2019"),
            exam_duration_minutes=180,
            min_rest_days=1,
            min_rest_days_hard=True,
        ),
        slots=BDU_FINAL_SLOTS,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=(exams[0],),
    )
    res_sun = solve_exams(sun_data, time_limit_seconds=5, random_seed=1)
    assert res_sun.status == "INFEASIBLE"
    assert any("Sunday" in d for d in res_sun.diagnostics)


def test_cross_year_common_exam_requires_officer_time_choice() -> None:
    """Req #7: Common exams across conflicting years ask the officer which time."""
    rooms = {
        "r1": ExamRoom("R1", "B1", 60, 2),
        "r2": ExamRoom("R2", "B1", 60, 3),
    }
    sections = {
        "se-2a": ExamSection("SE-2A", "SE", 2, 30, "SE 2nd A", 2),
        "cs-3a": ExamSection("CS-3A", "CS", 3, 40, "CS 3rd A", 3),
    }
    exams = (
        ExamItem("EX-SE2-DM", "Math2041", "Discrete Math", ("SE-2A",), "CMN-DM", (), 30, 2),
        ExamItem("EX-CS3-DM", "Math3041", "Discrete Math", ("CS-3A",), "CMN-DM", (), 40, 3),
    )
    data = ExamImportData(
        settings=ExamSettings(
            title="Cross Year Final",
            exam_kind="final",
            exam_days=FINAL_DAYS_12,
            exam_duration_minutes=180,
            min_rest_days=1,
            min_rest_days_hard=True,
            year_usual_slots=DEFAULT_BDU_YEAR_USUAL_SLOTS,
        ),
        slots=BDU_FINAL_SLOTS,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    groups = find_cross_year_common_groups(data)
    assert len(groups) == 1
    assert groups[0]["needs_officer_choice"] is True
    assert groups[0]["years"] == [2, 3]

    # Solver refuses cleanly until officer picks a time
    res_block = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res_block.status == "INFEASIBLE"
    assert any("CMN-DM" in d and "Choose a single time" in d for d in res_block.diagnostics)

    # Once officer chooses 4:00 (EX4), solver places both together at EX4 and surfaces it in exceptions
    chosen_exams = tuple(
        ExamItem(
            e.code,
            e.course_code,
            e.course_name,
            e.section_codes,
            e.common_group,
            e.invigilators,
            e.min_capacity,
            e.row,
            allowed_slot_codes=("EX4",),
        )
        for e in exams
    )
    data_chosen = ExamImportData(
        settings=data.settings,
        slots=data.slots,
        rooms=data.rooms,
        sections=data.sections,
        invigilators={},
        exams=chosen_exams,
    )
    assert find_cross_year_common_groups(data_chosen)[0]["needs_officer_choice"] is False
    res_ok = solve_exams(data_chosen, time_limit_seconds=5, random_seed=1)
    assert res_ok.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, res_ok.diagnostics
    assert all(p.slot_code == "EX4" for p in res_ok.placements)
    assert len({p.day for p in res_ok.placements}) == 1
    summary = analyze_exam_schedule(data_chosen, res_ok.placements)
    assert len(summary["exceptions"]["unusual_time_exceptions"]) == 2


def test_one_room_per_section_and_capacity_move_explanation() -> None:
    """Req #4: Each section keeps 1 room when capacity allows; if not, report moved exam and why."""
    rooms = {
        "small-1": ExamRoom("SMALL-1", "B1", 40, 2),
        "big-1": ExamRoom("BIG-1", "B1", 100, 3),
    }
    sections = {
        "cs-3a": ExamSection("CS-3A", "CS", 3, 35, "CS 3rd A", 2, home_room="SMALL-1"),
    }
    exams = (
        ExamItem("EX-1", "C1", "Course 1", ("CS-3A",), "", (), 35, 2),
        ExamItem("EX-2", "C2", "Course 2", ("CS-3A",), "", (), 35, 3),
        ExamItem("EX-3", "C3", "Large Joint Exam", ("CS-3A",), "", (), 80, 4),
    )
    data = ExamImportData(
        settings=ExamSettings(
            title="Room Stability",
            exam_kind="final",
            exam_days=FINAL_DAYS_12,
            exam_duration_minutes=180,
            min_rest_days=1,
            min_rest_days_hard=True,
            year_usual_slots=DEFAULT_BDU_YEAR_USUAL_SLOTS,
        ),
        slots=BDU_FINAL_SLOTS,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    # When BIG-1 fits all 3 exams, solver keeps CS-3A in ONE room (BIG-1)!
    res = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}
    summary_stable = analyze_exam_schedule(data, res.placements)
    assert summary_stable["room_summary"]["sections_moved"] == 0

    # If CS-3A uses SMALL-1 for 2 exams and must move to BIG-1 for the 80-seat exam, report explains capacity!
    forced_placements = (
        ExamPlacement("EX-1", "4/5/2019", "AM", "SMALL-1"),
        ExamPlacement("EX-2", "6/5/2019", "AM", "SMALL-1"),
        ExamPlacement("EX-3", "8/5/2019", "AM", "BIG-1"),
    )
    summary_moved = analyze_exam_schedule(data, forced_placements)
    assert summary_moved["room_summary"]["sections_moved"] == 1
    moved = summary_moved["room_summary"]["section_rooms"][0]["moved_exams"]
    assert len(moved) == 1
    assert moved[0]["exam_code"] == "EX-3"
    assert moved[0]["primary_room"] == "SMALL-1"
    assert moved[0]["room_code"] == "BIG-1"
    assert moved[0]["reason_code"] == "capacity"
    assert "40" in moved[0]["reason"] and "80" in moved[0]["reason"]


def test_bdu_flat_sheet_validator_handles_finals_all_four_checks() -> None:
    """Req #8: Finals validator catches missing rest day, unusual time, room clash/overlap, and out-of-period dates."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Final Exam"
    ws.append(["Synthetic Faculty 2019 Semester I Final Exam Schedule"])
    ws.append(["Department", "Year", "Sem.", "Sec", "Course Code", "Course Title", "Date", "Time", "Room"])
    # Rows 3–4: CS 3rd A on consecutive days 04/05 and 05/05 -> missing rest day!
    ws.append(["CS", 3, "I", "A", "CS301", "Algorithms", "04/05/2019 E.C", "2:30", "H-1"])
    ws.append(["CS", 3, "I", "A", "CS302", "OS", "05/05/2019 E.C", "2:30", "H-1"])
    # Row 5: CS 3rd A with date outside exam period (month 07 typo)
    ws.append(["CS", 3, "I", "A", "CS303", "DB", "15/07/2019 E.C", "2:30", "H-1"])
    # Row 6: CS 3rd B exact room clash with CS 3rd A in H-1 on 04/05 at 2:30
    ws.append(["CS", 3, "I", "B", "CS301", "Algorithms", "04/05/2019 E.C", "2:30", "H-1"])
    # Row 7: SE 2nd A at unusual time 4:00 overlapping CS 3rd A in H-1 on 05/05 (2:30-5:30 vs 4:00-7:00 = 180m!)
    ws.append(["SE", 2, "I", "A", "Math204", "Discrete Math", "05/05/2019 E.C", "4:00", "H-1"])
    # Row 8: SE 2nd A normal exam at 8:00 on 08/05 (Saturday allowed)
    ws.append(["SE", 2, "I", "A", "SE201", "Programming", "08/05/2019 E.C", "8:00", "H-2"])

    buf = BytesIO()
    wb.save(buf)

    report = analyze_bdu_flat_exam_sheet(
        buf.getvalue(),
        term_sections=[],
        term_rooms=[],
        exam_kind="final",
        period_start="4/5/2019",
        period_end="17/5/2019",
    )
    assert report["ok"] is False
    assert report["exam_kind"] == "final"
    assert report["exam_duration_minutes"] == 180

    v_kinds = {v["kind"] for v in report["violations"]}
    i_kinds = {i["kind"] for i in report["issues"]}
    assert "min_rest_days" in v_kinds
    assert "room_clash" in v_kinds
    assert "room_time_overlap" in v_kinds
    assert "unusual_time" in i_kinds
    assert "date_outside_exam_period" in i_kinds


def test_api_separate_mid_and_final_same_term_publish_pdf_and_public(env) -> None:
    """Req #1, #3, #7 end-to-end API test: separate mid & final schedules in the same term."""
    db, client, hdr, fac = env
    tid = client.post(
        "/timetable/terms",
        headers=hdr,
        json={"name": "2019 Sem I", "academic_year": "2019", "semester": "I"},
    ).json()["id"]
    dept = TTDepartment(faculty_id=fac.id, code="CS", name="Computer Science")
    db.add(dept)
    db.flush()
    s2 = TTSection(term_id=tid, department_id=dept.id, code="CS-2A", program="CS", year=2, enrollment=35)
    s3 = TTSection(term_id=tid, department_id=dept.id, code="CS-3A", program="CS", year=3, enrollment=40)
    r1 = TTRoom(term_id=tid, code="H-1", capacity=60, room_type="lecture_hall")
    r2 = TTRoom(term_id=tid, code="H-2", capacity=60, room_type="lecture_hall")
    c_dm2 = TTCourse(term_id=tid, code="Math2041", name="Discrete Mathematics")
    c_dm3 = TTCourse(term_id=tid, code="Math3041", name="Discrete Mathematics")
    c_y2 = TTCourse(term_id=tid, code="CS201", name="Programming II")
    c_y3 = TTCourse(term_id=tid, code="CS301", name="Algorithms")
    db.add_all([s2, s3, r1, r2, c_dm2, c_dm3, c_y2, c_y3])
    db.flush()

    for code, crs, sec in [
        ("O1", c_dm2, s2),
        ("O2", c_dm3, s3),
        ("O3", c_y2, s2),
        ("O4", c_y3, s3),
    ]:
        off = TTOffering(
            term_id=tid,
            course_id=crs.id,
            code=code,
            name=crs.name,
            session_type="lecture",
            consecutive_periods=2,
            weekly_frequency=1,
            required_room_type="lecture_hall",
        )
        off.sections = [sec]
        db.add(off)
    db.commit()

    # 1. Derive & confirm MID exams (choosing EX4 for cross-year Discrete Math)
    prev_mid = client.post(
        f"/timetable/terms/{tid}/exams/from-offerings/preview?exam_kind=mid", headers=hdr
    )
    assert prev_mid.status_code == 200
    assert prev_mid.json()["cross_year_common_groups"][0]["needs_officer_choice"] is True
    cg_name = prev_mid.json()["cross_year_common_groups"][0]["common_group"]

    conf_mid = client.post(
        f"/timetable/terms/{tid}/exams/from-offerings/confirm?exam_kind=mid",
        headers=hdr,
        json={"common_group_slot_choices": {cg_name: "EX4"}},
    )
    assert conf_mid.status_code == 200, conf_mid.text

    # 2. Derive & confirm FINAL exams in the SAME term (different days/duration/rules!)
    conf_fin = client.post(
        f"/timetable/terms/{tid}/exams/from-offerings/confirm?exam_kind=final",
        headers=hdr,
        json={},
    )
    assert conf_fin.status_code == 200, conf_fin.text

    # Final setup shows unresolved cross-year common exam; assign EX4 via dedicated endpoint
    setup_fin = client.get(f"/timetable/terms/{tid}/exams/setup?exam_kind=final", headers=hdr).json()
    assert setup_fin["exam_kind"] == "final"
    assert setup_fin["exam_duration_minutes"] == 180
    assert setup_fin["min_rest_days"] == 1
    assert setup_fin["min_rest_days_hard"] is True
    assert setup_fin["cross_year_common_groups"][0]["needs_officer_choice"] is True

    set_cg = client.post(
        f"/timetable/terms/{tid}/exams/common-group-time",
        headers=hdr,
        json={"common_group": cg_name, "slot_code": "EX4", "exam_kind": "final"},
    )
    assert set_cg.status_code == 200, set_cg.text

    # 3. Generate & publish BOTH Mid and Final independently in the same term
    mid_job = _wait_job(
        client,
        hdr,
        client.post(
            f"/timetable/terms/{tid}/exams/generate?exam_kind=mid",
            headers=hdr,
            json={"time_limit_seconds": 10, "random_seed": 3},
        ).json()["job_id"],
    )
    assert mid_job["status"] == "done", mid_job
    mid_vid = mid_job["version_id"]

    fin_job = _wait_job(
        client,
        hdr,
        client.post(
            f"/timetable/terms/{tid}/exams/generate?exam_kind=final",
            headers=hdr,
            json={"time_limit_seconds": 10, "random_seed": 5},
        ).json()["job_id"],
    )
    assert fin_job["status"] == "done", fin_job
    fin_vid = fin_job["version_id"]

    # Check final version detail: exceptions + room_summary + gap_summary >= 1 free day
    fin_ver = client.get(f"/timetable/versions/{fin_vid}", headers=hdr).json()
    assert fin_ver["exam_kind"] == "final"
    assert fin_ver["exam_duration_minutes"] == 180
    assert fin_ver["exceptions"]["total_count"] == 2  # Discrete Math at 4:00 for 2 sections
    assert fin_ver["room_summary"]["sections_moved"] == 0
    assert fin_ver["gap_summary"]["min_free_days_overall"] >= 1

    # Publish BOTH mid and final -> both remain published simultaneously!
    assert client.post(f"/timetable/versions/{mid_vid}/publish", headers=hdr).status_code == 200
    assert client.post(f"/timetable/versions/{fin_vid}/publish", headers=hdr).status_code == 200
    assert client.get(f"/timetable/versions/{mid_vid}", headers=hdr).json()["status"] == "published"
    assert client.get(f"/timetable/versions/{fin_vid}", headers=hdr).json()["status"] == "published"

    # Separate PDFs with distinct filenames
    mid_pdf = client.get(f"/timetable/versions/{mid_vid}/export/exam-pdf?layout=bdu", headers=hdr)
    fin_pdf = client.get(f"/timetable/versions/{fin_vid}/export/exam-pdf?layout=bdu", headers=hdr)
    assert mid_pdf.status_code == 200 and "mid_exam_schedule" in mid_pdf.headers["content-disposition"]
    assert fin_pdf.status_code == 200 and "final_exam_schedule" in fin_pdf.headers["content-disposition"]

    # Public routes expose BOTH mid and final
    pub_facs = client.get("/public/timetable/exams/faculties").json()
    assert pub_facs[0]["available_exam_kinds"] == ["mid", "final"]
    pub_mid = client.get(
        f"/public/timetable/exams/departments/CS/sections/CS-2A?faculty_code={fac.code}&exam_kind=mid"
    ).json()
    pub_fin = client.get(
        f"/public/timetable/exams/departments/CS/sections/CS-2A?faculty_code={fac.code}&exam_kind=final"
    ).json()
    assert pub_mid["exam_kind"] == "mid"
    assert pub_fin["exam_kind"] == "final"
    assert pub_mid["exams"][0]["date"] != pub_fin["exams"][0]["date"]


def test_api_early_exam_before_period_allowed_marked_exception_and_exported(env) -> None:
    """Officer can fix one exam before the normal exam period; it solves, validates, shows as an exception, and exports in PDF/Excel/public."""
    from openpyxl import load_workbook
    import pymupdf

    db, client, hdr, fac = env
    tid = client.post(
        "/timetable/terms",
        headers=hdr,
        json={"name": "2019 Sem I Early Test", "academic_year": "2019", "semester": "I"},
    ).json()["id"]
    dept = TTDepartment(faculty_id=fac.id, code="CS", name="Computer Science")
    db.add(dept)
    db.flush()
    s3 = TTSection(term_id=tid, department_id=dept.id, code="CS-3A", program="CS", year=3, enrollment=40)
    r1 = TTRoom(term_id=tid, code="H-1", capacity=60, room_type="lecture_hall")
    db.add_all([s3, r1])
    db.commit()

    # Normal final period starts Tuesday 4/5/2019:
    # 1/5/2019 = Saturday (valid early), 2/5/2019 = Sunday (must reject!), 3/5/2019 = Monday (valid early)
    normal_days = ["4/5/2019", "5/5/2019", "6/5/2019", "8/5/2019"]
    slots = [
        {"code": "AM", "label": "Morning (2:30 EC)", "sort_order": 0, "start_time": "2:30", "duration_minutes": 180, "is_exception_only": False},
        {"code": "EX4", "label": "Exception (4:00 EC)", "sort_order": 1, "start_time": "4:00", "duration_minutes": 180, "is_exception_only": True},
        {"code": "PM", "label": "Afternoon (8:00 EC)", "sort_order": 2, "start_time": "8:00", "duration_minutes": 180, "is_exception_only": False},
    ]

    def _setup(fixed_day: str):
        return client.post(
            f"/timetable/terms/{tid}/exams/setup?exam_kind=final",
            headers=hdr,
            json={
                "exam_kind": "final",
                "exam_days": normal_days,
                "exam_duration_minutes": 180,
                "min_rest_days": 1,
                "min_rest_days_hard": True,
                "year_usual_slots": {"2": "8:00", "3+": "2:30"},
                "slots": slots,
                "invigilators": [],
                "exams": [
                    {
                        "code": "EX-EARLY",
                        "course_code": "CS301",
                        "course_name": "Algorithms",
                        "section_codes": ["CS-3A"],
                        "common_group": "",
                        "invigilators": [],
                        "min_capacity": 40,
                        "fixed_day": fixed_day,
                    },
                    {
                        "code": "EX-NORM-1",
                        "course_code": "CS302",
                        "course_name": "Operating Systems",
                        "section_codes": ["CS-3A"],
                        "common_group": "",
                        "invigilators": [],
                        "min_capacity": 40,
                    },
                    {
                        "code": "EX-NORM-2",
                        "course_code": "CS303",
                        "course_name": "Compilers",
                        "section_codes": ["CS-3A"],
                        "common_group": "",
                        "invigilators": [],
                        "min_capacity": 40,
                    },
                ],
            },
        )

    # 1. Early Sunday (2/5/2019) MUST be rejected
    bad_sun = _setup("2/5/2019")
    assert bad_sun.status_code == 400
    assert "sunday" in bad_sun.json()["detail"].lower()

    # 2. Date AFTER exam period (20/5/2019) MUST still be rejected
    bad_after = _setup("20/5/2019")
    assert bad_after.status_code == 400

    # 3. Valid early Monday (3/5/2019, 1 day before 4/5/2019) is accepted AND respects min_rest_days against 4/5/2019!
    ok_early = _setup("3/5/2019")
    assert ok_early.status_code == 200, ok_early.text

    job = _wait_job(
        client,
        hdr,
        client.post(
            f"/timetable/terms/{tid}/exams/generate?exam_kind=final",
            headers=hdr,
            json={"time_limit_seconds": 10, "random_seed": 7},
        ).json()["job_id"],
    )
    assert job["status"] == "done", job
    vid = job["version_id"]

    ver = client.get(f"/timetable/versions/{vid}", headers=hdr).json()
    assert len(ver["violations"]) == 0
    assert ver["exam_days"][0] == "3/5/2019"
    assert ver["normal_exam_days"] == normal_days

    by_code = {p["exam_code"]: p for p in ver["placements"]}
    assert by_code["EX-EARLY"]["day"] == "3/5/2019"
    assert by_code["EX-EARLY"]["is_early_exception"] is True
    # Unpinned exams stay inside normal_days AND respect >= 1 free day after 3/5/2019 (so NOT on 4/5/2019!)
    for code in ("EX-NORM-1", "EX-NORM-2"):
        assert by_code[code]["day"] in normal_days
        assert by_code[code]["day"] != "4/5/2019"
        assert by_code[code]["is_early_exception"] is False

    # Clearly marked in Officer Exceptions before publishing
    early_excs = ver["exceptions"]["early_date_exceptions"]
    assert len(early_excs) == 1
    assert early_excs[0]["exam_code"] == "EX-EARLY"
    assert early_excs[0]["day"] == "3/5/2019"
    assert early_excs[0]["days_early"] == 1
    assert ver["exceptions"]["total_count"] >= 1

    # Export BDU PDF + Full PDF + BDU Excel -> all include the early exam and clearly mark '(Early exam)'
    for layout in ("bdu", "full", "master", "sections"):
        pdf_res = client.get(f"/timetable/versions/{vid}/export/exam-pdf?layout={layout}", headers=hdr)
        assert pdf_res.status_code == 200, (layout, pdf_res.text)
        with pymupdf.open(stream=pdf_res.content, filetype="pdf") as doc:
            pdf_text = "\n".join(page.get_text("text") for page in doc)
        assert "Algorithms" in pdf_text
        assert "Early exam" in pdf_text

    xlsx_res = client.get(f"/timetable/versions/{vid}/export/exam-excel?layout=bdu", headers=hdr)
    assert xlsx_res.status_code == 200, xlsx_res.text
    wb = load_workbook(BytesIO(xlsx_res.content))
    ws = wb.active
    date_vals = [str(ws.cell(r, 7).value or "") for r in range(2, ws.max_row + 1)]
    assert any("Early exam" in v for v in date_vals), date_vals

    # Publish & verify public exam view shows early exam first with is_early_exception=True
    assert client.post(f"/timetable/versions/{vid}/publish", headers=hdr).status_code == 200
    pub = client.get(
        f"/public/timetable/exams/departments/CS/sections/CS-3A?faculty_code={fac.code}&exam_kind=final"
    ).json()
    assert pub["exams"][0]["course_code"] == "CS301"
    assert pub["exams"][0]["is_early_exception"] is True
    assert pub["exams"][1]["is_early_exception"] is False


def _verify_migration_0010_to_0011_preserves_published_mid(db_url: str, *, is_postgres: bool) -> None:
    """Upgrade a DB at 0010 that already has published mid exams to 0011 and verify zero data loss."""
    import json
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    backend_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    eng = build_engine(db_url)
    prev_db_env = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db_url
    try:
        if is_postgres:
            with eng.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

        command.upgrade(cfg, "0010_class_engine_gaps")

        snapshot = {
            "settings": {
                "title": "2019 Sem I — Mid Exam",
                "exam_days": ["7/3/2019", "8/3/2019"],
                "exam_duration_minutes": 90,
                "min_rest_days": 0,
                "min_rest_days_hard": False,
                "seating_ratio": 1.0,
                "use_ethiopian_clock": True,
                "semester": "I",
            },
            "slots": [
                {"code": "AM", "label": "Morning (2:30 EC)", "order": 0, "start_minute": 510, "duration_minutes": 90},
                {"code": "EX4", "label": "Exception (4:00 EC)", "order": 1, "start_minute": 600, "duration_minutes": 90},
                {"code": "PM", "label": "Afternoon (8:00 EC)", "order": 2, "start_minute": 840, "duration_minutes": 90},
            ],
            "rooms": [{"code": "H-1", "building": "Main", "capacity": 60}],
            "sections": [
                {"code": "CS-2A", "program": "CS", "year": 2, "enrollment": 40, "display_name": "CS Year 2 A", "department": "Computer Science"}
            ],
            "invigilators": [{"name": "Inv 1", "available_days": []}],
            "exams": [
                {
                    "code": "EX-OLD-1",
                    "course_code": "CS201",
                    "course_name": "Data Structures",
                    "section_codes": ["CS-2A"],
                    "common_group": "",
                    "invigilators": ["Inv 1"],
                    "min_capacity": 40,
                }
            ],
        }

        with eng.begin() as conn:
            fac_id = conn.execute(
                text("SELECT id FROM faculties WHERE code = 'DEFAULT' LIMIT 1")
            ).scalar()
            if fac_id is None:
                fac_id = conn.execute(
                    text(
                        "INSERT INTO faculties (code, name, created_at) "
                        "VALUES ('DEFAULT', 'Faculty of Computing', CURRENT_TIMESTAMP) RETURNING id"
                    )
                ).scalar()

            term_id = conn.execute(
                text(
                    "INSERT INTO tt_terms (name, academic_year, semester, working_days, default_settings, faculty_id, created_at, updated_at) "
                    "VALUES (:name, :ay, :sem, :wd, :ds, :fid, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) RETURNING id"
                ),
                {
                    "name": "2019 Sem I",
                    "ay": "2019",
                    "sem": "I",
                    "wd": json.dumps([1, 2, 3, 4, 5]),
                    "ds": json.dumps({"exam_days": ["7/3/2019", "8/3/2019"]}),
                    "fid": fac_id,
                },
            ).scalar()

            dept_id = conn.execute(
                text(
                    "INSERT INTO tt_departments (faculty_id, code, name) "
                    "VALUES (:fid, 'CS', 'Computer Science') RETURNING id"
                ),
                {"fid": fac_id},
            ).scalar()

            sec_id = conn.execute(
                text(
                    "INSERT INTO tt_sections (term_id, department_id, code, program, year_of_study_label, year, enrollment, group1_enrollment, group2_enrollment, display_name) "
                    "VALUES (:tid, :did, 'CS-2A', 'CS', 'Year 2', 2, 40, 20, 20, 'CS Year 2 A') RETURNING id"
                ),
                {"tid": term_id, "did": dept_id},
            ).scalar()

            room_id = conn.execute(
                text(
                    "INSERT INTO tt_rooms (term_id, code, building, capacity, room_type, is_lab, has_projector, features, display_name) "
                    "VALUES (:tid, 'H-1', 'Main', 60, 'lecture_hall', :fls, :fls, :feat, 'Hall 1') RETURNING id"
                ),
                {"tid": term_id, "fls": False, "feat": json.dumps([])},
            ).scalar()

            slot_am_id = conn.execute(
                text(
                    "INSERT INTO tt_exam_slots (term_id, code, label, sort_order, start_minute, duration_minutes) "
                    "VALUES (:tid, 'AM', 'Morning (2:30 EC)', 0, 510, 90) RETURNING id"
                ),
                {"tid": term_id},
            ).scalar()
            conn.execute(
                text(
                    "INSERT INTO tt_exam_slots (term_id, code, label, sort_order, start_minute, duration_minutes) "
                    "VALUES (:tid, 'EX4', 'Exception (4:00 EC)', 1, 600, 90)"
                ),
                {"tid": term_id},
            )
            slot_pm_id = conn.execute(
                text(
                    "INSERT INTO tt_exam_slots (term_id, code, label, sort_order, start_minute, duration_minutes) "
                    "VALUES (:tid, 'PM', 'Afternoon (8:00 EC)', 2, 840, 90) RETURNING id"
                ),
                {"tid": term_id},
            ).scalar()

            inv_id = conn.execute(
                text(
                    "INSERT INTO tt_exam_invigilators (term_id, name, available_days) "
                    "VALUES (:tid, 'Inv 1', :days) RETURNING id"
                ),
                {"tid": term_id, "days": json.dumps([])},
            ).scalar()

            exam_id = conn.execute(
                text(
                    "INSERT INTO tt_exams (term_id, code, course_code, course_name, common_group, min_capacity) "
                    "VALUES (:tid, 'EX-OLD-1', 'CS201', 'Data Structures', '', 40) RETURNING id"
                ),
                {"tid": term_id},
            ).scalar()
            conn.execute(
                text("INSERT INTO tt_exam_sections (exam_id, section_id) VALUES (:eid, :sid)"),
                {"eid": exam_id, "sid": sec_id},
            )
            conn.execute(
                text("INSERT INTO tt_exam_invigilator_links (exam_id, invigilator_id) VALUES (:eid, :iid)"),
                {"eid": exam_id, "iid": inv_id},
            )

            ver_id = conn.execute(
                text(
                    "INSERT INTO tt_versions "
                    "(term_id, schedule_type, version_number, status, solver_status, settings_json, metrics_json, manually_edited, published_at, created_at, exam_snapshot_json) "
                    "VALUES (:tid, 'exam', 1, 'published', 'OPTIMAL', :empty, :empty, :me, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, :snap) RETURNING id"
                ),
                {"tid": term_id, "empty": json.dumps({}), "me": False, "snap": json.dumps(snapshot)},
            ).scalar()

            conn.execute(
                text(
                    "INSERT INTO tt_exam_placements (version_id, exam_id, day_label, slot_id, room_id) "
                    "VALUES (:vid, :eid, '7/3/2019', :sid, :rid)"
                ),
                {"vid": ver_id, "eid": exam_id, "sid": slot_pm_id, "rid": room_id},
            )

        # Upgrade 0010 -> 0011 (head)
        command.upgrade(cfg, "head")

        # Verify zero data loss & mid backfill
        with eng.connect() as conn:
            v_row = conn.execute(
                text("SELECT status, exam_kind, exam_snapshot_json FROM tt_versions WHERE id = :vid"),
                {"vid": ver_id},
            ).fetchone()
            assert v_row is not None
            assert v_row[0] == "published"
            assert v_row[1] == "mid"
            assert v_row[2] is not None

            slots_rows = conn.execute(
                text("SELECT code, exam_kind, is_exception_only FROM tt_exam_slots WHERE term_id = :tid ORDER BY sort_order"),
                {"tid": term_id},
            ).fetchall()
            assert len(slots_rows) == 3
            assert all(r[1] == "mid" for r in slots_rows)
            exc_map = {r[0]: bool(r[2]) for r in slots_rows}
            assert exc_map == {"AM": False, "EX4": True, "PM": False}

            inv_rows = conn.execute(
                text("SELECT name, exam_kind FROM tt_exam_invigilators WHERE term_id = :tid"),
                {"tid": term_id},
            ).fetchall()
            assert inv_rows == [("Inv 1", "mid")]

            ex_rows = conn.execute(
                text("SELECT code, exam_kind, rest_day_exception FROM tt_exams WHERE term_id = :tid"),
                {"tid": term_id},
            ).fetchall()
            assert len(ex_rows) == 1
            assert ex_rows[0][0] == "EX-OLD-1"
            assert ex_rows[0][1] == "mid"
            assert bool(ex_rows[0][2]) is False

            pl_count = conn.execute(
                text("SELECT COUNT(*) FROM tt_exam_placements WHERE version_id = :vid"),
                {"vid": ver_id},
            ).scalar()
            assert pl_count == 1

            # Verify a separate 'final' version can be published simultaneously in the same term!
            fin_ver_id = conn.execute(
                text(
                    "INSERT INTO tt_versions "
                    "(term_id, schedule_type, exam_kind, version_number, status, solver_status, settings_json, metrics_json, manually_edited, published_at, created_at) "
                    "VALUES (:tid, 'exam', 'final', 1, 'published', 'OPTIMAL', :empty, :empty, :me, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) RETURNING id"
                ),
                {"tid": term_id, "empty": json.dumps({}), "me": False},
            ).scalar()
            assert fin_ver_id is not None

        # Verify through the live FastAPI public endpoint that the upgraded mid exam still shows as 'mid'
        Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
        app = create_app()

        def _override():
            s: Session = Local()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _override
        client = SyncASGIClient(app)
        pub_mid = client.get("/public/timetable/exams/departments/CS/sections/CS-2A?exam_kind=mid")
        assert pub_mid.status_code == 200, pub_mid.text
        body = pub_mid.json()
        assert body["exam_kind"] == "mid"
        assert "mid" in body["available_exam_kinds"]
        assert len(body["exams"]) == 1
        assert body["exams"][0]["course_code"] == "CS201"
        assert body["exams"][0]["room"] == "H-1"
        assert slot_am_id is not None
    finally:
        if prev_db_env is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_env
        if is_postgres:
            with eng.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        eng.dispose()


def test_migration_0010_to_0011_preserves_published_mid_exams_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_0010_0011.db"
    _verify_migration_0010_to_0011_preserves_published_mid(
        f"sqlite:///{db_file.as_posix()}", is_postgres=False
    )


def test_migration_0010_to_0011_preserves_published_mid_exams_postgres() -> None:
    pg_url = os.environ.get("TEST_DATABASE_URL", "")
    if not pg_url.startswith("postgresql"):
        pytest.skip("Set TEST_DATABASE_URL to PostgreSQL 16 to verify PG16 0010->0011 upgrade.")
    _verify_migration_0010_to_0011_preserves_published_mid(pg_url, is_postgres=True)


def test_program_year_usual_slots_override_year_default_and_persist(env) -> None:
    """Scope #1: Usual exam time per (program, year) overrides year default, keeping year as fallback."""
    db, client, hdr, fac = env
    rooms = {
        "ndd-3": ExamRoom("NDD-3", "ND", 80, 2),
        "glr-103": ExamRoom("GLR-103", "G", 80, 3),
        "hall-1a": ExamRoom("Hall-1A", "H", 80, 4),
    }
    sections = {
        "ee-3a": ExamSection("EE-3A", "EE", 3, 40, "EE 3rd A", 2, department="EE"),
        "ce-3a": ExamSection("CE-3A", "CE", 3, 40, "CE 3rd A", 3, department="CE"),
        "cs-3a": ExamSection("CS-3A", "CS", 3, 40, "CS 3rd A", 4, department="CS"),
        "ce-2a": ExamSection("CE-2A", "CE", 2, 40, "CE 2nd A", 5, department="CE"),
    }
    exams = (
        ExamItem("EX-EE3", "EE301", "EM Fields", ("EE-3A",), "", (), 40, 2),
        ExamItem("EX-CE3", "CE301", "Data Structures", ("CE-3A",), "", (), 40, 3),
        ExamItem("EX-CS3", "CS301", "Algorithms", ("CS-3A",), "", (), 40, 4),
        ExamItem("EX-CE2", "CE201", "Circuits", ("CE-2A",), "", (), 40, 5),
    )
    overrides = (("CE:3", "8:00"), ("EE:3", "2:30"))
    data = ExamImportData(
        settings=ExamSettings(
            title="Synthetic Program-Year Final",
            exam_kind="final",
            exam_days=FINAL_DAYS_12[:6],
            exam_duration_minutes=180,
            min_rest_days=1,
            min_rest_days_hard=True,
            year_usual_slots=DEFAULT_BDU_YEAR_USUAL_SLOTS,
            program_year_usual_slots=overrides,
        ),
        slots=BDU_FINAL_SLOTS,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    res = solve_exams(data, time_limit_seconds=10, random_seed=11)
    assert res.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, res.diagnostics
    assert validate_exams(data, res.placements).ok
    by_code = {p.exam_code: p for p in res.placements}
    assert by_code["EX-EE3"].slot_code == "AM"  # EE:3 override -> 2:30
    assert by_code["EX-CE3"].slot_code == "PM"  # CE:3 override -> 8:00
    assert by_code["EX-CS3"].slot_code == "AM"  # no override -> fallback 3+ -> 2:30
    assert by_code["EX-CE2"].slot_code == "PM"  # no override -> fallback 2 -> 8:00

    analytics = analyze_exam_schedule(data, res.placements)
    assert analytics["exceptions"]["unusual_time_exceptions"] == []

    # Same-year cross-program common exam (3rd EE 2:30 vs 3rd CE 8:00) asks officer
    conflict_data = ExamImportData(
        settings=data.settings,
        slots=BDU_FINAL_SLOTS,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=(
            ExamItem("EX-SIG-EE3", "ECE310", "Signals", ("EE-3A",), "CMN-SIG", (), 40, 2),
            ExamItem("EX-SIG-CE3", "ECE310", "Signals", ("CE-3A",), "CMN-SIG", (), 40, 3),
        ),
    )
    groups = find_cross_year_common_groups(conflict_data)
    assert len(groups) == 1
    assert groups[0]["common_group"] == "CMN-SIG"
    assert groups[0]["years"] == [3]
    assert groups[0]["needs_officer_choice"] is True

    blocked = solve_exams(conflict_data, time_limit_seconds=5, random_seed=3)
    assert blocked.status == "INFEASIBLE"
    assert any("CMN-SIG" in d and "different usual times" in d for d in blocked.diagnostics)

    # Once officer chooses PM (8:00), it solves cleanly
    resolved_data = ExamImportData(
        settings=data.settings,
        slots=BDU_FINAL_SLOTS,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=(
            ExamItem("EX-SIG-EE3", "ECE310", "Signals", ("EE-3A",), "CMN-SIG", (), 40, 2, allowed_slot_codes=("PM",)),
            ExamItem("EX-SIG-CE3", "ECE310", "Signals", ("CE-3A",), "CMN-SIG", (), 40, 3, allowed_slot_codes=("PM",)),
        ),
    )
    ok_res = solve_exams(resolved_data, time_limit_seconds=10, random_seed=3)
    assert ok_res.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, ok_res.diagnostics
    assert all(p.slot_code == "PM" for p in ok_res.placements)

    # API persistence via POST/GET /terms/{id}/exams/setup
    term = TTTerm(name="Synth ProgYear", academic_year="2019", semester="I", faculty_id=fac.id)
    db.add(term)
    db.flush()
    dept_ee = TTDepartment(faculty_id=fac.id, code="EE", name="Electrical")
    dept_ce = TTDepartment(faculty_id=fac.id, code="CE", name="Computer")
    db.add_all([dept_ee, dept_ce])
    db.flush()
    db.add_all(
        [
            TTSection(term_id=term.id, department_id=dept_ee.id, code="EE-3A", program="EE", year=3, enrollment=40, display_name="EE 3A"),
            TTSection(term_id=term.id, department_id=dept_ce.id, code="CE-3A", program="CE", year=3, enrollment=40, display_name="CE 3A"),
            TTRoom(term_id=term.id, code="NDD-3", building="ND", capacity=80, room_type="lecture"),
        ]
    )
    db.commit()

    setup_resp = client.post(
        f"/timetable/terms/{term.id}/exams/setup?exam_kind=mid",
        headers=hdr,
        json={
            "exam_kind": "mid",
            "exam_days": ["7/3/2019", "8/3/2019"],
            "year_usual_slots": {"2": "8:00", "3+": "2:30"},
            "program_year_usual_slots": {"EE:3": "2:30", "CE:3": "8:00"},
            "slots": [
                {"code": "AM", "label": "Morning", "sort_order": 0, "start_time": "2:30", "duration_minutes": 90},
                {"code": "PM", "label": "Afternoon", "sort_order": 1, "start_time": "8:00", "duration_minutes": 90},
            ],
            "invigilators": [],
            "exams": [
                {"code": "EX-1", "course_code": "EE301", "course_name": "EM", "section_codes": ["EE-3A"], "common_group": "", "invigilators": [], "min_capacity": 40},
                {"code": "EX-2", "course_code": "CE301", "course_name": "DS", "section_codes": ["CE-3A"], "common_group": "", "invigilators": [], "min_capacity": 40},
            ],
        },
    )
    assert setup_resp.status_code == 200, setup_resp.text
    get_resp = client.get(f"/timetable/terms/{term.id}/exams/setup?exam_kind=mid", headers=hdr)
    assert get_resp.status_code == 200
    body = get_resp.json()
    assert body["program_year_usual_slots"] == {"CE:3": "8:00", "EE:3": "2:30"}
    assert body["programs"] == ["CE", "EE"]


def test_bdu_sheet_validator_honors_program_year_usual_slots() -> None:
    """3rd CE at 8:00 is normal when CE:3=8:00; 3rd EE at 8:00 is flagged unusual when EE:3=2:30."""
    wb = Workbook()
    ws = wb.active
    ws.append(["Department", "Year", "Sem", "Sec", "Course Code", "Course Title", "Date", "Time", "Room"])
    ws.append(["CE", 3, 1, "A", "CE301", "Data Structures", "04/05/2019", "8:00", "GLR-103"])
    ws.append(["EE", 3, 1, "A", "EE301", "EM Fields", "06/05/2019", "8:00", "NDD-3"])
    buf = BytesIO()
    wb.save(buf)

    term = TTTerm(id=1, name="T", academic_year="2019", semester="I")
    dept_ce = TTDepartment(id=1, code="CE", name="CE")
    dept_ee = TTDepartment(id=2, code="EE", name="EE")
    sec_ce = TTSection(id=1, term_id=1, department_id=1, code="CE-3A", program="CE", year=3, enrollment=40, display_name="CE 3A", department=dept_ce)
    sec_ee = TTSection(id=2, term_id=1, department_id=2, code="EE-3A", program="EE", year=3, enrollment=40, display_name="EE 3A", department=dept_ee)
    rooms = [
        TTRoom(id=1, term_id=1, code="GLR-103", building="G", capacity=80),
        TTRoom(id=2, term_id=1, code="NDD-3", building="ND", capacity=80),
    ]
    res = analyze_bdu_flat_exam_sheet(
        buf.getvalue(),
        term_sections=[sec_ce, sec_ee],
        term_rooms=rooms,
        exam_kind="final",
        year_usual_slots=DEFAULT_BDU_YEAR_USUAL_SLOTS,
        program_year_usual_slots=(("CE:3", "8:00"), ("EE:3", "2:30")),
    )
    unusual = [i for i in res["issues"] if i["kind"] == "unusual_time"]
    assert len(unusual) == 1
    assert unusual[0]["row"] == 3  # EE row flagged; CE row accepted as usual
    assert "EE301" in unusual[0]["message"]


def test_two_different_exams_never_share_a_room_automatically() -> None:
    """Scope #2: Two different exams cannot share a room in either solver or validator."""
    rooms = {"ndb-3": ExamRoom("NDB-3", "NB", 200, 2)}
    sections = {
        "pwr-5": ExamSection("PWR-5", "Power", 5, 30, "5th Power", 2),
        "ctl-5": ExamSection("CTL-5", "Control", 5, 30, "5th Control", 3),
    }
    exams = (
        ExamItem("EX-PWR", "EE501", "Power Systems", ("PWR-5",), "", (), 30, 2),
        ExamItem("EX-CTL", "EE502", "Artificial Intelligence", ("CTL-5",), "", (), 30, 3),
    )
    one_slot = (
        ExamSlot("PM", "Afternoon (8:00 EC)", 0, 2, start_minute=840, duration_minutes=90),
    )
    tight_data = ExamImportData(
        settings=ExamSettings(
            title="Room Share Block Test",
            exam_kind="mid",
            exam_days=("10/3/2019",),
            exam_duration_minutes=90,
            year_usual_slots=(),
        ),
        slots=one_slot,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    # Only 1 room, 1 day, 1 slot: solver MUST report INFEASIBLE rather than sharing NDB-3
    infeas = solve_exams(tight_data, time_limit_seconds=5, random_seed=1)
    assert infeas.status == "INFEASIBLE"
    assert not infeas.placements

    # Validator rejects two different exams sharing NDB-3 in the same slot
    bad_same = (
        ExamPlacement("EX-PWR", "10/3/2019", "PM", "NDB-3"),
        ExamPlacement("EX-CTL", "10/3/2019", "PM", "NDB-3"),
    )
    rep_same = validate_exams(tight_data, bad_same)
    assert not rep_same.ok
    assert any(v.kind == "room_clash" for v in rep_same.violations)

    # Validator also rejects overlapping start times in the same room
    overlap_slots = (
        ExamSlot("S1", "7:45 EC", 0, 2, start_minute=825, duration_minutes=90),
        ExamSlot("S2", "8:00 EC", 1, 3, start_minute=840, duration_minutes=90),
    )
    overlap_data = ExamImportData(
        settings=tight_data.settings,
        slots=overlap_slots,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    bad_ov = (
        ExamPlacement("EX-PWR", "10/3/2019", "S1", "NDB-3"),
        ExamPlacement("EX-CTL", "10/3/2019", "S2", "NDB-3"),
    )
    rep_ov = validate_exams(overlap_data, bad_ov)
    assert not rep_ov.ok
    assert any(v.kind == "room_time_overlap" for v in rep_ov.violations)

    # With 2 slots available on the same day, solver separates them into distinct slots
    two_slots = (
        ExamSlot("AM", "Morning (2:30 EC)", 0, 2, start_minute=510, duration_minutes=90),
        ExamSlot("PM", "Afternoon (8:00 EC)", 1, 3, start_minute=840, duration_minutes=90),
    )
    ok_data = ExamImportData(
        settings=tight_data.settings,
        slots=two_slots,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    solved = solve_exams(ok_data, time_limit_seconds=10, random_seed=1)
    assert solved.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}
    assert len({p.slot_code for p in solved.placements}) == 2
    assert validate_exams(ok_data, solved.placements).ok
