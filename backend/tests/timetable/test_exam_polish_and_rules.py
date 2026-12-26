"""Comprehensive tests for BDU Exam Scheduling polish & rules fixes."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import AuditLog
from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.display import format_exam_violation_display, rule_label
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
    move_exam,
    solve_exams,
    solve_exams_joint,
    swap_exams,
    validate_exams,
)
from app.modules.timetable.exam_export import _short_semester_label, export_exam_pdf
from app.modules.timetable.exam_importer import (
    derive_exams_from_offerings,
    exam_template_bytes,
    read_exam_workbook,
)
from app.modules.timetable.models import (
    TTCourse,
    TTDepartment,
    TTExam,
    TTExamPlacement,
    TTExamSlot,
    TTOffering,
    TTPlacedSession,
    TTRoom,
    TTSection,
    TTTerm,
    TTVersion,
)
from app.modules.timetable.repository import (
    deserialize_exam_import_data,
    serialize_exam_import_data,
)

from tests.core.conftest import SyncASGIClient

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def env(tmp_path: Path):
    db_file = tmp_path / "tt_exam_polish.db"
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    application = create_app()

    def _override():
        s: Session = Local()
        try:
            yield s
        finally:
            s.close()

    application.dependency_overrides[get_db] = _override
    db = Local()
    try:
        computing = get_or_create_default_faculty(db)
        tokens: dict[str, dict[str, str]] = {}
        for role in ALL_ROLES:
            u = User(
                username=f"pol_{role}",
                email=None,
                password_hash=hash_password("Pass!123"),
                role=role,
                faculty_id=computing.id if role == "timetable_officer" else None,
                is_active=True,
            )
            db.add(u)
            db.commit()
            db.refresh(u)
            tokens[role] = {"Authorization": f"Bearer {create_access_token(u)}"}
        yield db, SyncASGIClient(application), tokens
    finally:
        db.close()
        eng.dispose()


def _mini_exam_data() -> ExamImportData:
    settings = ExamSettings(
        title="BDU Mid Exam Test",
        exam_days=("7/3/2019", "8/3/2019", "9/3/2019"),
        solver_time_limit_seconds=5,
        exam_duration_minutes=180,
        use_ethiopian_clock=True,
        semester="Semester I",
    )
    slots = (
        ExamSlot(code="AM", label="Morning (2:30-5:30 EC)", order=0, row=2, start_minute=510, duration_minutes=180),
        ExamSlot(code="PM", label="Afternoon (8:00-11:00 EC)", order=1, row=3, start_minute=840, duration_minutes=180),
    )
    rooms = {
        "r1": ExamRoom(code="R1", building="B1", capacity=80, row=2),
        "r2": ExamRoom(code="R2", building="B1", capacity=80, row=3),
        "r3": ExamRoom(code="R3", building="B1", capacity=40, row=4),
    }
    sections = {
        "se-3a": ExamSection(code="SE-3A", program="SE", year=3, enrollment=50, display_name="SE 3A", row=2, department="Software Engineering"),
        "cs-3a": ExamSection(code="CS-3A", program="CS", year=3, enrollment=50, display_name="CS 3A", row=3, department="Computer Science"),
        "it-3a": ExamSection(code="IT-3A", program="IT", year=3, enrollment=30, display_name="IT 3A", row=4, department="Information Tech"),
    }
    invigs = {
        "instructor 001": ExamInvigilator(name="Instructor 001", available_days=("7/3/2019", "8/3/2019"), row=2),
    }
    exams = (
        ExamItem(
            code="EX-SE3A-CMN",
            course_code="CS301",
            course_name="Algorithms",
            section_codes=("SE-3A",),
            common_group="CMN-CS301",
            invigilators=("Instructor 001",),
            min_capacity=50,
            row=2,
            fixed_day="8/3/2019",
            fixed_slot_code="PM",
        ),
        ExamItem(
            code="EX-CS3A-CMN",
            course_code="CS301",
            course_name="Algorithms",
            section_codes=("CS-3A",),
            common_group="CMN-CS301",
            invigilators=(),
            min_capacity=50,
            row=3,
        ),
        ExamItem(
            code="EX-IT3A-NET",
            course_code="IT302",
            course_name="Networks",
            section_codes=("IT-3A",),
            common_group="",
            invigilators=(),
            min_capacity=30,
            row=4,
        ),
    )
    return ExamImportData(settings, slots, rooms, sections, invigs, exams)


def _bdu_flat_sheet_bytes(rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Mid Exam"
    ws.append(["Department", "Year", "Sem.", "Sec", "Course Code", "Course Title", "Date", "Time", "Room"])
    for r in rows:
        ws.append(r)
    for r_idx in range(2, ws.max_row + 1):
        for c_idx in (7, 8):
            cell = ws.cell(r_idx, c_idx)
            cell.data_type = "s"
            cell.number_format = "@"
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _poll_job(client: SyncASGIClient, headers: dict[str, str], job_id: int, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/timetable/jobs/{job_id}", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in {"done", "failed", "cancelled"}:
            return body
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s")


# ------------------------------------------------------------------ 1. migration 0007


def test_alembic_0007_upgrade_downgrade_upgrade_sqlite(tmp_path: Path) -> None:
    backend_dir = Path(__file__).resolve().parents[2]
    db_file = tmp_path / "mig0007.db"
    env_vars = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file.as_posix()}"}

    def _run_alembic(*args: str) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=str(backend_dir),
            env=env_vars,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"alembic {args} failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"

    _run_alembic("upgrade", "head")
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    cols_up = {c["name"] for c in inspect(eng).get_columns("tt_exams")}
    assert {"fixed_day", "fixed_slot_code"}.issubset(cols_up)
    eng.dispose()

    _run_alembic("downgrade", "0006_tt_exam_calendar_and_rules")
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    cols_down = {c["name"] for c in inspect(eng).get_columns("tt_exams")}
    assert "fixed_day" not in cols_down
    assert "fixed_slot_code" not in cols_down
    eng.dispose()

    _run_alembic("upgrade", "head")
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    cols_reup = {c["name"] for c in inspect(eng).get_columns("tt_exams")}
    assert {"fixed_day", "fixed_slot_code"}.issubset(cols_reup)
    eng.dispose()


# ------------------------------------------------------------------ 2. fixed_day / fixed_slot_code


def test_fixed_slot_solver_validator_snapshot_and_diagnostics() -> None:
    assert "fixed_slot" in EXAM_VALIDATOR_KINDS
    assert rule_label("fixed_slot") == "Exam moved from pinned date/shift"

    data = _mini_exam_data()
    # Roundtrip snapshot preserves fixed_day and fixed_slot_code
    snap = serialize_exam_import_data(data)
    restored = deserialize_exam_import_data(snap)
    assert restored.exams[0].fixed_day == "8/3/2019"
    assert restored.exams[0].fixed_slot_code == "PM"

    # Both two-stage and joint solver obey pin + common_group sync
    for fn in (solve_exams, solve_exams_joint):
        res = fn(data, time_limit_seconds=5, random_seed=3)
        assert res.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, res.diagnostics
        by_code = {p.exam_code: p for p in res.placements}
        assert by_code["EX-SE3A-CMN"].day == "8/3/2019"
        assert by_code["EX-SE3A-CMN"].slot_code == "PM"
        assert by_code["EX-CS3A-CMN"].day == "8/3/2019"
        assert by_code["EX-CS3A-CMN"].slot_code == "PM"
        assert by_code["EX-SE3A-CMN"].room_code != by_code["EX-CS3A-CMN"].room_code
        assert validate_exams(data, res.placements).ok

    # Validator catches fixed_slot violation when day or slot drifts
    bad_placements = (
        ExamPlacement("EX-SE3A-CMN", "7/3/2019", "AM", "R1"),
        ExamPlacement("EX-CS3A-CMN", "7/3/2019", "AM", "R2"),
        ExamPlacement("EX-IT3A-NET", "9/3/2019", "AM", "R3"),
    )
    rep = validate_exams(data, bad_placements)
    assert not rep.ok
    assert sum(1 for v in rep.violations if v.kind == "fixed_slot") == 2

    # Case-insensitive match succeeds
    ci_data = replace(
        data,
        exams=(
            replace(data.exams[0], fixed_day="8/3/2019", fixed_slot_code="pm"),
            data.exams[1],
            data.exams[2],
        ),
    )
    ok_placements = (
        ExamPlacement("EX-SE3A-CMN", "8/3/2019", "PM", "R1"),
        ExamPlacement("EX-CS3A-CMN", "8/3/2019", "PM", "R2"),
        ExamPlacement("EX-IT3A-NET", "9/3/2019", "AM", "R3"),
    )
    assert validate_exams(ci_data, ok_placements).ok

    # Diagnostic for invalid pinned day
    bad_day = replace(data, exams=(replace(data.exams[0], fixed_day="99/3/2019"), *data.exams[1:]))
    r_bad_day = solve_exams(bad_day, time_limit_seconds=3, random_seed=1)
    assert r_bad_day.status == "INFEASIBLE"
    assert any("99/3/2019" in d for d in r_bad_day.diagnostics)

    # Diagnostic for conflict with invigilator availability
    bad_inv = replace(data, exams=(replace(data.exams[0], fixed_day="9/3/2019"), *data.exams[1:]))
    r_bad_inv = solve_exams(bad_inv, time_limit_seconds=3, random_seed=1)
    assert r_bad_inv.status == "INFEASIBLE"
    assert any("invigilator" in d.lower() for d in r_bad_inv.diagnostics)

    # Diagnostic for conflict with allowed_slot_codes
    bad_shift = replace(
        data,
        exams=(replace(data.exams[0], allowed_slot_codes=("AM",), fixed_slot_code="PM"), *data.exams[1:]),
    )
    r_bad_shift = solve_exams(bad_shift, time_limit_seconds=3, random_seed=1)
    assert r_bad_shift.status == "INFEASIBLE"
    assert any("allowed_slot_codes" in d for d in r_bad_shift.diagnostics)


def test_fixed_slot_setup_api_and_excel_roundtrip(env) -> None:
    db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Pin Term"}).json()["id"]
    dept = TTDepartment(code="SE", name="Software Engineering")
    db.add(dept)
    db.flush()
    sec = TTSection(term_id=tid, department_id=dept.id, code="SE-3A", program="SE", year=3, enrollment=45)
    sec2 = TTSection(term_id=tid, department_id=dept.id, code="CS-3A", program="CS", year=3, enrollment=45)
    room = TTRoom(term_id=tid, code="LH-1", building="B1", capacity=60, room_type="lecture_hall")
    db.add_all([sec, sec2, room])
    db.commit()

    # Setup POST/GET roundtrip with fixed_day and fixed_slot_code
    setup_payload = {
        "exam_days": ["7/3/2019", "8/3/2019"],
        "slots": [
            {"code": "AM", "label": "Morning", "start_time": "2:30", "duration_minutes": 180},
            {"code": "PM", "label": "Afternoon", "start_time": "8:00", "duration_minutes": 180},
        ],
        "exams": [
            {
                "code": "EX-SE3A-SE301",
                "course_code": "SE301",
                "course_name": "Databases",
                "section_codes": ["SE-3A"],
                "fixed_day": "8/3/2019",
                "fixed_slot_code": "PM",
            }
        ],
    }
    resp = client.post(f"/timetable/terms/{tid}/exams/setup", headers=hdr, json=setup_payload)
    assert resp.status_code == 200, resp.text
    got = client.get(f"/timetable/terms/{tid}/exams/setup", headers=hdr)
    assert got.status_code == 200
    assert got.json()["exams"][0]["fixed_day"] == "8/3/2019"
    assert got.json()["exams"][0]["fixed_slot_code"] == "PM"

    # Excel template includes optional fixed_date and fixed_slot columns
    tpl = exam_template_bytes()
    wb = load_workbook(BytesIO(tpl))
    hdrs = [wb["Exams"].cell(1, c).value for c in range(1, wb["Exams"].max_column + 1)]
    assert "fixed_date" in hdrs and "fixed_slot" in hdrs

    # Fill a valid pin in the template and verify parse
    wb["Exams"].cell(2, hdrs.index("fixed_date") + 1, "8/3/2019").number_format = "@"
    wb["Exams"].cell(2, hdrs.index("fixed_slot") + 1, "AM")
    buf_pinned = BytesIO()
    wb.save(buf_pinned)
    parsed_pin = read_exam_workbook(
        buf_pinned.getvalue(), term_sections=[sec, sec2], term_rooms=[room]
    )
    assert parsed_pin.ok, parsed_pin.errors
    assert parsed_pin.exams[0]["fixed_day"] == "8/3/2019"
    assert parsed_pin.exams[0]["fixed_slot_code"] == "AM"

    # Remove the two optional columns -> backward-compatible parse
    wb2 = load_workbook(BytesIO(tpl))
    wb2["Exams"].delete_cols(hdrs.index("fixed_date") + 1, 2)
    buf_legacy = BytesIO()
    wb2.save(buf_legacy)
    parsed_leg = read_exam_workbook(
        buf_legacy.getvalue(), term_sections=[sec, sec2], term_rooms=[room]
    )
    assert parsed_leg.ok, parsed_leg.errors
    assert parsed_leg.exams[0]["fixed_day"] == ""
    assert parsed_leg.exams[0]["fixed_slot_code"] == ""


# ------------------------------------------------------------------ 3. validate-sheet duration override


def test_validate_sheet_duration_override(env) -> None:
    _db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Dur Term", "academic_year": "2019"}).json()["id"]

    # Two exams 90 minutes apart (2:30 EC and 4:00 EC) in the SAME room for different sections
    blob = _bdu_flat_sheet_bytes(
        [
            ["CS", 2, "I", "A", "CS201", "Data Structures", "7/3/2019", "2:30", "Room 101"],
            ["SE", 3, "I", "A", "SE301", "Algorithms", "7/3/2019", "4:00", "Room 101"],
        ]
    )
    files = {"file": ("mid.xlsx", blob, XLSX_MIME)}

    r90 = client.post(f"/timetable/terms/{tid}/exams/validate-sheet?duration_minutes=90", headers=hdr, files=files)
    assert r90.status_code == 200, r90.text
    b90 = r90.json()
    assert b90["exam_duration_minutes"] == 90
    assert not any(v["kind"] == "room_time_overlap" for v in b90["violations"])

    r180 = client.post(f"/timetable/terms/{tid}/exams/validate-sheet?duration_minutes=180", headers=hdr, files=files)
    assert r180.status_code == 200, r180.text
    b180 = r180.json()
    assert b180["exam_duration_minutes"] == 180
    assert any(v["kind"] == "room_time_overlap" for v in b180["violations"])


# ------------------------------------------------------------------ 4. cross-dept common groups & exclusions


def test_derive_from_offerings_cross_dept_titles_exclusions_and_confirm_overrides(env) -> None:
    db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Derive Term"}).json()["id"]
    term = db.get(TTTerm, tid)

    d_cs = TTDepartment(code="CS", name="CS")
    d_se = TTDepartment(code="SE", name="SE")
    d_it = TTDepartment(code="IT", name="IT")
    db.add_all([d_cs, d_se, d_it])
    db.flush()

    s_cs = TTSection(term_id=tid, department_id=d_cs.id, code="CS-2A", program="CS", year=2, enrollment=40)
    s_se = TTSection(term_id=tid, department_id=d_se.id, code="SE-2A", program="SE", year=2, enrollment=40)
    s_it = TTSection(term_id=tid, department_id=d_it.id, code="IT-2A", program="IT", year=2, enrollment=40)
    s_cs2 = TTSection(term_id=tid, department_id=d_cs.id, code="CS-2B", program="CS", year=2, enrollment=40)
    db.add_all([s_cs, s_se, s_it, s_cs2])
    db.flush()

    # Cross-dept identical title with different course codes (+ transitive same-code pair)
    c_e1 = TTCourse(term_id=tid, code="Econ2021", name="Economics")
    c_e2 = TTCourse(term_id=tid, code="Econ2013", name="economics!")
    c_e3 = TTCourse(term_id=tid, code="Econ2011", name="Economics")
    c_same = TTCourse(term_id=tid, code="CS205", name="Operating Systems")
    c_sem = TTCourse(term_id=tid, code="SE499", name="Senior Seminar")
    c_proj = TTCourse(term_id=tid, code="SE498", name="Capstone Project")
    c_rm = TTCourse(term_id=tid, code="CS401", name="Research Methods")
    db.add_all([c_e1, c_e2, c_e3, c_same, c_sem, c_proj, c_rm])
    db.flush()

    def _add_off(course, code, sections):
        off = TTOffering(
            term_id=tid,
            course_id=course.id,
            code=code,
            name=course.name,
            session_type="lecture",
            required_room_type="lecture_hall",
        )
        off.sections = sections
        db.add(off)

    _add_off(c_e1, "O-E1", [s_cs, s_cs2])  # 2 sections with Econ2021
    _add_off(c_e2, "O-E2", [s_se])         # 1 section with Econ2013
    _add_off(c_e3, "O-E3", [s_it])         # 1 section with Econ2011
    _add_off(c_same, "O-OS", [s_cs, s_cs2])
    _add_off(c_sem, "O-SEM", [s_se])
    _add_off(c_proj, "O-PRJ", [s_se])
    _add_off(c_rm, "O-RM", [s_cs])
    db.commit()

    derived = derive_exams_from_offerings(db, term)
    by_code = {e["code"]: e for e in derived["exams"]}

    # All 4 Economics rows share ONE cross-dept group with grouping_reason="same_title"
    econ_groups = {
        by_code[c]["common_group"]
        for c in ("EX-CS-2A-Econ2021", "EX-CS-2B-Econ2021", "EX-SE-2A-Econ2013", "EX-IT-2A-Econ2011")
    }
    assert len(econ_groups) == 1
    econ_grp = next(iter(econ_groups))
    assert econ_grp == "CMN-ECONOMICS"
    assert len(econ_grp) <= 28
    assert "TITLE" not in econ_grp
    for c in ("EX-CS-2A-Econ2021", "EX-CS-2B-Econ2021", "EX-SE-2A-Econ2013", "EX-IT-2A-Econ2011"):
        assert by_code[c]["grouping_reason"] == "same_title"

    # Same-code group
    assert by_code["EX-CS-2A-CS205"]["common_group"] == "CMN-CS205"
    assert by_code["EX-CS-2A-CS205"]["grouping_reason"] == "same_code"
    assert by_code["EX-CS-2B-CS205"]["grouping_reason"] == "same_code"

    # Non-grouped single section
    assert by_code["EX-CS-2A-CS401"]["grouping_reason"] is None

    # Exclusions: Seminar & Project flagged; Research Methods NOT flagged
    assert by_code["EX-SE-2A-SE499"]["suggested_exclude"] is True
    assert by_code["EX-SE-2A-SE498"]["suggested_exclude"] is True
    assert by_code["EX-CS-2A-CS401"]["suggested_exclude"] is False

    # Confirm with exclusions + overrides
    conf = client.post(
        f"/timetable/terms/{tid}/exams/from-offerings/confirm",
        headers=hdr,
        json={
            "excluded_codes": ["EX-SE-2A-SE499", "EX-SE-2A-SE498"],
            "common_group_overrides": {"EX-IT-2A-Econ2011": ""},
            "allowed_slots_overrides": {"EX-CS-2A-CS401": ["PM"]},
            "fixed_day_overrides": {"EX-CS-2A-CS401": "7/3/2019"},
            "fixed_slot_overrides": {"EX-CS-2A-CS401": "PM"},
        },
    )
    assert conf.status_code == 200, conf.text
    saved = {e.code: e for e in db.scalars(select(TTExam).where(TTExam.term_id == tid))}
    assert "EX-SE-2A-SE499" not in saved
    assert "EX-SE-2A-SE498" not in saved
    assert saved["EX-IT-2A-Econ2011"].common_group == ""
    assert saved["EX-CS-2A-CS401"].allowed_slot_codes == ["PM"]
    assert saved["EX-CS-2A-CS401"].fixed_day == "7/3/2019"
    assert saved["EX-CS-2A-CS401"].fixed_slot_code == "PM"

    # Backward-compatible empty body still works
    conf_empty = client.post(f"/timetable/terms/{tid}/exams/from-offerings/confirm", headers=hdr)
    assert conf_empty.status_code == 200, conf_empty.text


# ------------------------------------------------------------------ 5. move_exam / swap_exams (pure + API)


def test_exam_adjust_pure_unit_tests() -> None:
    data = _mini_exam_data()
    base = (
        ExamPlacement("EX-SE3A-CMN", "8/3/2019", "PM", "R1"),
        ExamPlacement("EX-CS3A-CMN", "8/3/2019", "PM", "R2"),
        ExamPlacement("EX-IT3A-NET", "9/3/2019", "AM", "R3"),
    )
    assert validate_exams(data, base).ok

    # Valid move of unpinned exam
    res_ok = move_exam(data, base, "EX-IT3A-NET", "7/3/2019", "PM", "R3")
    assert res_ok.ok

    # Moving pinned exam off its pin triggers fixed_slot + common_course_sync
    res_bad = move_exam(data, base, "EX-SE3A-CMN", "7/3/2019", "AM", "R1")
    assert not res_bad.ok
    assert "fixed_slot" in res_bad.violation_kinds
    assert "common_course_sync" in res_bad.violation_kinds

    # move_common_group=True moves partners together keeping their rooms
    unpinned = replace(
        data,
        exams=(
            replace(data.exams[0], fixed_day="", fixed_slot_code=""),
            data.exams[1],
            data.exams[2],
        ),
    )
    res_grp = move_exam(unpinned, base, "EX-SE3A-CMN", "7/3/2019", "AM", "R1", move_common_group=True)
    assert res_grp.ok, res_grp.report.violations
    by_code = {p.exam_code: p for p in res_grp.placements}
    assert by_code["EX-SE3A-CMN"] == ExamPlacement("EX-SE3A-CMN", "7/3/2019", "AM", "R1")
    assert by_code["EX-CS3A-CMN"] == ExamPlacement("EX-CS3A-CMN", "7/3/2019", "AM", "R2")

    # Valid swap on unpinned exams with sufficient capacities
    sw_data = replace(
        unpinned,
        exams=(
            unpinned.exams[0],
            replace(unpinned.exams[1], min_capacity=30),
            replace(unpinned.exams[2], min_capacity=30),
        ),
    )
    sw_ok = swap_exams(sw_data, base, "EX-CS3A-CMN", "EX-IT3A-NET")
    assert not sw_ok.ok  # breaks common_course_sync!
    assert "common_course_sync" in sw_ok.violation_kinds


def test_exam_move_and_swap_api(env) -> None:
    db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Move Term"}).json()["id"]
    dept = TTDepartment(code="CS", name="CS")
    db.add(dept)
    db.flush()
    s1 = TTSection(term_id=tid, department_id=dept.id, code="CS-1A", program="CS", year=1, enrollment=30)
    s2 = TTSection(term_id=tid, department_id=dept.id, code="CS-2A", program="CS", year=2, enrollment=30)
    r1 = TTRoom(term_id=tid, code="R1", building="B1", capacity=50, room_type="lecture_hall")
    r2 = TTRoom(term_id=tid, code="R2", building="B1", capacity=50, room_type="lecture_hall")
    db.add_all([s1, s2, r1, r2])
    db.commit()

    setup = client.post(
        f"/timetable/terms/{tid}/exams/setup",
        headers=hdr,
        json={
            "exam_days": ["7/3/2019", "8/3/2019"],
            "slots": [
                {"code": "AM", "label": "Morning", "start_time": "2:30", "duration_minutes": 180},
                {"code": "PM", "label": "Afternoon", "start_time": "8:00", "duration_minutes": 180},
            ],
            "exams": [
                {"code": "EX-A", "course_code": "C1", "course_name": "C1", "section_codes": ["CS-1A"], "common_group": ""},
                {"code": "EX-B", "course_code": "C2", "course_name": "C2", "section_codes": ["CS-2A"], "common_group": ""},
                {"code": "EX-P1", "course_code": "P1", "course_name": "P1", "section_codes": ["CS-1A"], "common_group": "CMN-P"},
                {"code": "EX-P2", "course_code": "P1", "course_name": "P1", "section_codes": ["CS-2A"], "common_group": "CMN-P"},
            ],
        },
    )
    assert setup.status_code == 200, setup.text

    gen = client.post(f"/timetable/terms/{tid}/exams/generate", headers=hdr, json={"time_limit_seconds": 10, "random_seed": 11})
    assert gen.status_code == 202
    done = _poll_job(client, hdr, gen.json()["job_id"])
    assert done["status"] == "done", done
    vid = done["version_id"]

    # Missing version -> 404
    assert client.post(
        "/timetable/versions/99999/exams/move",
        headers=hdr,
        json={"exam_code": "EX-A", "target_day": "7/3/2019", "target_slot_code": "AM", "target_room_code": "R1"},
    ).status_code == 404

    ver_before = client.get(f"/timetable/versions/{vid}", headers=hdr).json()
    by_code = {p["exam_code"]: p for p in ver_before["placements"]}

    # Invalid move (put EX-A on EX-B's day/slot/room -> room_clash) leaves DB unchanged
    bad = client.post(
        f"/timetable/versions/{vid}/exams/move",
        headers=hdr,
        json={
            "exam_code": "EX-A",
            "target_day": by_code["EX-B"]["day"],
            "target_slot_code": by_code["EX-B"]["slot_code"],
            "target_room_code": by_code["EX-B"]["room_code"],
        },
    )
    assert bad.status_code == 200
    bb = bad.json()
    assert bb["ok"] is False
    assert "room_clash" in bb["violation_kinds"]
    assert all(v["rule_label"] and v["display_message"] for v in bb["violations"])
    v0_disp = bb["violations"][0]["display_message"]
    assert "EX-" not in v0_disp
    assert "'r1'" not in v0_disp and "'r2'" not in v0_disp
    assert "(am)" not in v0_disp and "(pm)" not in v0_disp
    assert "Morning" in v0_disp or "Afternoon" in v0_disp
    assert "R1" in v0_disp or "R2" in v0_disp
    ver_after_bad = client.get(f"/timetable/versions/{vid}", headers=hdr).json()
    assert ver_after_bad["placements"] == ver_before["placements"]
    assert ver_after_bad["manually_edited"] is False

    # Valid swap between EX-A and EX-B persists and audits
    sw = client.post(
        f"/timetable/versions/{vid}/exams/swap",
        headers=hdr,
        json={"exam_code_a": "EX-A", "exam_code_b": "EX-B"},
    )
    assert sw.status_code == 200, sw.text
    assert sw.json()["ok"] is True
    assert "EX-" not in sw.json()["display_message"]
    assert "C1 (CS-1A)" in sw.json()["display_message"]
    assert "C2 (CS-2A)" in sw.json()["display_message"]
    ver_after_sw = client.get(f"/timetable/versions/{vid}", headers=hdr).json()
    assert ver_after_sw["manually_edited"] is True
    after_map = {p["exam_code"]: p for p in ver_after_sw["placements"]}
    assert after_map["EX-A"]["room_code"] == by_code["EX-B"]["room_code"]
    assert after_map["EX-B"]["room_code"] == by_code["EX-A"]["room_code"]

    # Valid move_common_group=True flips EX-P1 & EX-P2 to the other slot on the same day
    # (explicit allow_time_exception=True required because CS-2A is Year 2 whose usual time is 8:00/PM)
    p_day = after_map["EX-P1"]["day"]
    other_slot = "PM" if after_map["EX-P1"]["slot_code"] == "AM" else "AM"
    mg_blocked = client.post(
        f"/timetable/versions/{vid}/exams/move",
        headers=hdr,
        json={
            "exam_code": "EX-P1",
            "target_day": p_day,
            "target_slot_code": other_slot,
            "target_room_code": after_map["EX-P1"]["room_code"],
            "move_common_group": True,
        },
    )
    assert mg_blocked.status_code == 200, mg_blocked.text
    assert mg_blocked.json()["ok"] is False
    assert "year_usual_time" in mg_blocked.json()["violation_kinds"]

    mg = client.post(
        f"/timetable/versions/{vid}/exams/move",
        headers=hdr,
        json={
            "exam_code": "EX-P1",
            "target_day": p_day,
            "target_slot_code": other_slot,
            "target_room_code": after_map["EX-P1"]["room_code"],
            "move_common_group": True,
            "allow_time_exception": True,
        },
    )
    assert mg.status_code == 200, mg.text
    assert mg.json()["ok"] is True
    mg_msg = mg.json()["display_message"]
    assert "EX-" not in mg_msg
    assert "P1 (CS-1A)" in mg_msg
    assert ("Morning" if other_slot == "AM" else "Afternoon") in mg_msg
    after_mg = {p["exam_code"]: p for p in client.get(f"/timetable/versions/{vid}", headers=hdr).json()["placements"]}
    assert after_mg["EX-P1"]["slot_code"] == other_slot
    assert after_mg["EX-P2"]["slot_code"] == other_slot
    assert after_mg["EX-P2"]["room_code"] == after_map["EX-P2"]["room_code"]

    audits = list(db.scalars(select(AuditLog).where(AuditLog.action == "exam_manual_edit", AuditLog.entity_id == vid)))
    assert len(audits) == 2

    # Published version -> 409
    assert client.post(f"/timetable/versions/{vid}/publish", headers=hdr).status_code == 200
    assert client.post(
        f"/timetable/versions/{vid}/exams/move",
        headers=hdr,
        json={"exam_code": "EX-A", "target_day": "7/3/2019", "target_slot_code": "AM", "target_room_code": "R1"},
    ).status_code == 409
    assert client.post(
        f"/timetable/versions/{vid}/exams/swap",
        headers=hdr,
        json={"exam_code_a": "EX-A", "exam_code_b": "EX-B"},
    ).status_code == 409


# ------------------------------------------------------------------ 6. Term rooms management


def test_term_rooms_crud_and_conflict_checks(env) -> None:
    db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Room Term"}).json()["id"]

    # Create & upsert (case-insensitive)
    c1 = client.post(
        f"/timetable/terms/{tid}/rooms",
        headers=hdr,
        json={"code": "LH-201", "building": "Main", "capacity": 80, "room_type": "lecture_hall", "display_name": "Hall 201"},
    )
    assert c1.status_code == 200, c1.text
    rid = c1.json()["id"]

    c_up = client.post(
        f"/timetable/terms/{tid}/rooms",
        headers=hdr,
        json={"code": "lh-201", "building": "New Bldg", "capacity": 120, "room_type": "lecture_hall", "display_name": "Hall 201 Big"},
    )
    assert c_up.status_code == 200
    assert c_up.json()["id"] == rid
    assert c_up.json()["capacity"] == 120
    assert c_up.json()["building"] == "New Bldg"

    c2 = client.post(
        f"/timetable/terms/{tid}/rooms",
        headers=hdr,
        json={"code": "LAB-1", "building": "Tech", "capacity": 40, "room_type": "lab"},
    )
    assert c2.status_code == 200
    listed = client.get(f"/timetable/terms/{tid}/rooms", headers=hdr).json()
    assert [r["code"] for r in listed] == ["LAB-1", "LH-201"]

    # Delete unreferenced room succeeds
    del_ok = client.request("DELETE", f"/timetable/terms/{tid}/rooms/{c2.json()['id']}", headers=hdr)
    assert del_ok.status_code == 200
    assert del_ok.json() == {"deleted": True, "room_id": c2.json()["id"]}

    # Referencing by TTExamPlacement blocks delete with 409
    dept = TTDepartment(code="SE", name="SE")
    db.add(dept)
    db.flush()
    slot = TTExamSlot(term_id=tid, code="AM", label="Morning", sort_order=0)
    exam = TTExam(term_id=tid, code="EX-1", course_code="SE1", course_name="Intro")
    ver = TTVersion(term_id=tid, schedule_type="exam", version_number=1, status="draft")
    db.add_all([slot, exam, ver])
    db.flush()
    db.add(TTExamPlacement(version_id=ver.id, exam_id=exam.id, day_label="7/3/2019", slot_id=slot.id, room_id=rid))
    db.commit()

    assert client.request("DELETE", f"/timetable/terms/{tid}/rooms/{rid}", headers=hdr).status_code == 409

    # Referencing by TTPlacedSession blocks delete with 409
    r_cls = client.post(
        f"/timetable/terms/{tid}/rooms",
        headers=hdr,
        json={"code": "CLS-1", "capacity": 40},
    ).json()["id"]
    course = TTCourse(term_id=tid, code="C1", name="Course 1")
    db.add(course)
    db.flush()
    off = TTOffering(term_id=tid, course_id=course.id, code="O1", name="O1", session_type="lecture", required_room_type="lecture_hall")
    cver = TTVersion(term_id=tid, schedule_type="class", version_number=1, status="draft")
    db.add_all([off, cver])
    db.flush()
    db.add(TTPlacedSession(version_id=cver.id, offering_id=off.id, occurrence=0, day=1, start_minute=480, end_minute=540, room_id=r_cls))
    db.commit()

    assert client.request("DELETE", f"/timetable/terms/{tid}/rooms/{r_cls}", headers=hdr).status_code == 409

    # Audit logs recorded
    assert db.scalars(select(AuditLog).where(AuditLog.action == "room_upsert")).all()
    assert db.scalars(select(AuditLog).where(AuditLog.action == "room_delete")).all()

    # Admin allowed, other roles forbidden
    assert client.get(f"/timetable/terms/{tid}/rooms", headers=tokens[ROLE_ADMIN]).status_code == 200
    assert client.get(f"/timetable/terms/{tid}/rooms").status_code == 401


# ------------------------------------------------------------------ 7. BDU PDF Sem. column fix


def test_bdu_pdf_short_semester_label_never_wraps_mid_word() -> None:
    assert _short_semester_label("Semester I") == "I"
    assert _short_semester_label("Semester II") == "II"
    assert _short_semester_label("Semester III") == "III"
    assert _short_semester_label("Summer") == "Sum."
    assert _short_semester_label("I") == "I"
    assert _short_semester_label("II") == "II"
    assert _short_semester_label("1") == "1"

    data = _mini_exam_data()
    placements = (
        ExamPlacement("EX-SE3A-CMN", "8/3/2019", "PM", "R1"),
        ExamPlacement("EX-CS3A-CMN", "8/3/2019", "PM", "R2"),
        ExamPlacement("EX-IT3A-NET", "9/3/2019", "AM", "R3"),
    )
    pdf_bytes = export_exam_pdf(data, placements, version=1, layout="bdu")
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    full_text = "\n".join(page.get_text() for page in doc)
    doc.close()

    assert "Semest" not in full_text
    assert "Semester I" not in full_text
    assert "Sem." in full_text
    assert "\nI\n" in full_text or " I " in full_text or "I" in full_text.split()


# ------------------------------------------------------------------ 8. Human-readable exam violations & concise CMN-* slugs


def test_format_exam_violation_display_resolves_canonical_labels() -> None:
    data = ExamImportData(
        settings=ExamSettings(title="Test", exam_days=("7/3/2019", "8/3/2019")),
        slots=(
            ExamSlot(code="S1", label="Morning 1 (2:30-4:00 EC)", order=0, row=2),
            ExamSlot(code="S3", label="Afternoon (8:00-9:30 EC)", order=1, row=3),
        ),
        rooms={
            "ndc-11": ExamRoom(code="NDC-11", building="NDC", capacity=60, row=2),
            "nda-1": ExamRoom(code="NDA-1", building="NDA", capacity=60, row=3),
        },
        sections={
            "cs-2a": ExamSection(code="CS-2A", program="CS", year=2, enrollment=40, display_name="CS 2A", row=2),
            "it-2a": ExamSection(code="IT-2A", program="IT", year=2, enrollment=40, display_name="IT 2A", row=3),
        },
        invigilators={
            "dr. abebe kebede": ExamInvigilator(name="Dr. Abebe Kebede", available_days=(), row=2),
        },
        exams=(
            ExamItem(
                code="EX-CS-2A-CS2-DCCN",
                course_code="CS2-DCCN",
                course_name="Data Comm",
                section_codes=("CS-2A",),
                common_group="CMN-CS2-DCCN",
                invigilators=("Dr. Abebe Kebede",),
                min_capacity=40,
                row=2,
            ),
            ExamItem(
                code="EX-IT-2A-IT2-DB",
                course_code="IT2-DB",
                course_name="Databases",
                section_codes=("IT-2A",),
                common_group="",
                invigilators=(),
                min_capacity=40,
                row=3,
            ),
        ),
    )

    room_clash = format_exam_violation_display(
        "room_clash",
        "Room 'ndc-11' is double-booked on 7/3/2019 (s3): EX-CS-2A-CS2-DCCN, EX-IT-2A-IT2-DB.",
        data,
    )
    assert "NDC-11" in room_clash and "'ndc-11'" not in room_clash
    assert "Afternoon (8:00-9:30 EC)" in room_clash and "(s3)" not in room_clash
    assert "CS2-DCCN (CS-2A)" in room_clash and "EX-CS-2A-CS2-DCCN" not in room_clash
    assert "IT2-DB (IT-2A)" in room_clash and "EX-IT-2A-IT2-DB" not in room_clash

    sec_limit = format_exam_violation_display(
        "section_daily_limit",
        "Section 'cs-2a' has 2 exams on 7/3/2019 (EX-CS-2A-CS2-DCCN, EX-IT-2A-IT2-DB); at most one exam per section per day is allowed.",
        data,
    )
    assert "Section CS-2A" in sec_limit and "'cs-2a'" not in sec_limit

    inv_clash = format_exam_violation_display(
        "invigilator_clash",
        "Invigilator 'dr. abebe kebede' is double-booked on 8/3/2019 (s1): EX-CS-2A-CS2-DCCN, EX-IT-2A-IT2-DB.",
        data,
    )
    assert "Invigilator Dr. Abebe Kebede" in inv_clash
    assert "Morning 1 (2:30-4:00 EC)" in inv_clash

    sync_msg = format_exam_violation_display(
        "common_course_sync",
        "Common exam group 'cmn-cs2-dccn' does not share one date & time: EX-CS-2A-CS2-DCCN@7/3/2019/s1, EX-IT-2A-IT2-DB@8/3/2019/s3.",
        data,
    )
    assert "CMN-CS2-DCCN" in sync_msg
    assert "CS2-DCCN (CS-2A) on 7/3/2019, Morning 1 (2:30-4:00 EC)" in sync_msg
    assert "IT2-DB (IT-2A) on 8/3/2019, Afternoon (8:00-9:30 EC)" in sync_msg


def test_derive_exams_concise_distinct_common_group_slugs(env) -> None:
    db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Slug Term"}).json()["id"]
    term = db.get(TTTerm, tid)

    d_cs = TTDepartment(code="CS", name="CS")
    d_ee = TTDepartment(code="EE", name="EE")
    db.add_all([d_cs, d_ee])
    db.flush()

    s_cs = TTSection(term_id=tid, department_id=d_cs.id, code="CS-2A", program="CS", year=2, enrollment=40)
    s_ee = TTSection(term_id=tid, department_id=d_ee.id, code="EE-2A", program="EE", year=2, enrollment=40)
    db.add_all([s_cs, s_ee])
    db.flush()

    titles_and_codes = [
        ("Fundamentals of Database Systems", "CS201", "EE201"),
        ("Fundamentals of Electricity and Electronics Devices", "CS202", "EE202"),
        ("Fundamentals of Programming II", "CS203", "EE203"),
        ("Economics", "CS204", "EE204"),
    ]
    for title, c1_code, c2_code in titles_and_codes:
        c1 = TTCourse(term_id=tid, code=c1_code, name=title)
        c2 = TTCourse(term_id=tid, code=c2_code, name=title)
        db.add_all([c1, c2])
        db.flush()
        o1 = TTOffering(term_id=tid, course_id=c1.id, code=f"O-{c1_code}", name=title, session_type="lecture", required_room_type="lecture_hall")
        o1.sections = [s_cs]
        o2 = TTOffering(term_id=tid, course_id=c2.id, code=f"O-{c2_code}", name=title, session_type="lecture", required_room_type="lecture_hall")
        o2.sections = [s_ee]
        db.add_all([o1, o2])
    db.commit()

    derived = derive_exams_from_offerings(db, term)
    group_by_title: dict[str, str] = {}
    for ex in derived["exams"]:
        assert ex["grouping_reason"] == "same_title"
        group_by_title[ex["course_name"]] = ex["common_group"]

    assert len(group_by_title) == 4
    slugs = list(group_by_title.values())
    assert len(set(slugs)) == 4, f"Expected 4 distinct slugs, got {group_by_title}"
    for title, slug in group_by_title.items():
        assert slug.startswith("CMN-"), f"{title} -> {slug}"
        assert "CMN-TITLE-" not in slug, f"{title} -> {slug}"
        assert len(slug) <= 28, f"{title} -> {slug} ({len(slug)} chars)"
        assert "ELECTRON" not in slug, f"Mid-word truncation in {slug}"
    assert group_by_title["Economics"] == "CMN-ECONOMICS"


def test_stage0_mid_exam_90m_default_and_saturday_allowed_sunday_blocked(env) -> None:
    from app.modules.timetable.engine.ethiopian import ethiopian_weekday, parse_ethiopian_date
    from app.modules.timetable.exam_importer import analyze_bdu_flat_exam_sheet
    from app.modules.timetable.router import DEFAULT_TERM_SETTINGS

    # 1. Default exam_duration_minutes is 90 across engine, router, and template
    assert ExamSettings(title="T", exam_days=("7/3/2019",)).exam_duration_minutes == 90
    assert DEFAULT_TERM_SETTINGS["exam_duration_minutes"] == 90

    tpl = exam_template_bytes()
    wb_tpl = load_workbook(BytesIO(tpl), data_only=True)
    ws_set = wb_tpl["ExamSettings"]
    tpl_settings = {ws_set.cell(r, 1).value: ws_set.cell(r, 2).value for r in range(2, ws_set.max_row + 1)}
    assert tpl_settings["exam_duration_minutes"] == 90
    assert tpl_settings["seating_ratio"] == 1.0
    ws_days = wb_tpl["ExamDays"]
    for r in range(2, ws_days.max_row + 1):
        d = ws_days.cell(r, 1).value
        if d:
            assert ethiopian_weekday(parse_ethiopian_date(str(d))) != "Sunday"

    # 2. Pure validator: Saturday (12/3/2019) allowed, Sunday (13/3/2019) flagged
    assert ethiopian_weekday(parse_ethiopian_date("12/3/2019")) == "Saturday"
    assert ethiopian_weekday(parse_ethiopian_date("13/3/2019")) == "Sunday"
    base = _mini_exam_data()
    sat_data = replace(
        base,
        settings=replace(base.settings, exam_days=("12/3/2019", "13/3/2019")),
        exams=(
            ExamItem("EX-SAT", "CS201", "DB", ("SE-3A",), "", (), 40, 2),
        ),
    )
    sat_rep = validate_exams(sat_data, (ExamPlacement("EX-SAT", "12/3/2019", "AM", "R1"),))
    assert sat_rep.ok, sat_rep.violations
    sun_rep = validate_exams(sat_data, (ExamPlacement("EX-SAT", "13/3/2019", "AM", "R1"),))
    assert sun_rep.count("sunday_exam") == 1
    assert rule_label("sunday_exam") == "Sunday exam not allowed"

    # 3. API: GET /settings defaults to 90; setup allows Saturday and rejects Sunday (422)
    db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Stage 0 Term", "academic_year": "2019"}).json()["id"]
    st = client.get(f"/timetable/terms/{tid}/settings", headers=hdr).json()
    assert st["settings"]["exam_duration_minutes"] == 90
    assert st["defaults"]["exam_duration_minutes"] == 90
    assert st["settings"]["seating_ratio"] == 1.0

    r_sat = client.post(
        f"/timetable/terms/{tid}/exams/setup",
        headers=hdr,
        json={
            "exam_days": ["11/3/2019", "12/3/2019", "14/3/2019"],
            "slots": [{"code": "S1", "label": "Morning 1", "start_time": "2:30", "duration_minutes": 90}],
            "invigilators": [],
            "exams": [],
        },
    )
    assert r_sat.status_code == 200, r_sat.text

    r_sun = client.post(
        f"/timetable/terms/{tid}/exams/setup",
        headers=hdr,
        json={
            "exam_days": ["12/3/2019", "13/3/2019"],
            "slots": [{"code": "S1", "label": "Morning 1", "start_time": "2:30", "duration_minutes": 90}],
            "invigilators": [],
            "exams": [],
        },
    )
    assert r_sun.status_code == 422
    assert "sunday" in r_sun.json()["detail"].lower()

    # 4. Workbook importer rejects Sunday in ExamDays, accepts Saturday
    dept = TTDepartment(code="CS", name="CS")
    db.add(dept)
    db.flush()
    sec = TTSection(term_id=tid, department_id=dept.id, code="SE-3A", program="SE", year=3, enrollment=40)
    sec2 = TTSection(term_id=tid, department_id=dept.id, code="CS-3A", program="CS", year=3, enrollment=40)
    room = TTRoom(term_id=tid, code="LH-1", building="B1", capacity=60, room_type="lecture_hall")
    db.add_all([sec, sec2, room])
    db.commit()

    wb_sat = load_workbook(BytesIO(tpl))
    wb_sat["ExamDays"].cell(2, 1, "12/3/2019").number_format = "@"
    buf_sat = BytesIO()
    wb_sat.save(buf_sat)
    parsed_sat = read_exam_workbook(buf_sat.getvalue(), term_sections=[sec, sec2], term_rooms=[room])
    assert parsed_sat.ok, parsed_sat.errors

    wb_sun = load_workbook(BytesIO(tpl))
    wb_sun["ExamDays"].cell(2, 1, "13/3/2019").number_format = "@"
    buf_sun = BytesIO()
    wb_sun.save(buf_sun)
    parsed_sun = read_exam_workbook(buf_sun.getvalue(), term_sections=[sec, sec2], term_rooms=[room])
    assert not parsed_sun.ok
    assert any("sunday" in e.message.lower() for e in parsed_sun.errors)

    # 5. BDU flat-sheet validator defaults to 90 min, allows Saturday, flags Sunday once (no duplicate)
    flat_blob = _bdu_flat_sheet_bytes(
        [
            ["CS", 2, "I", "A", "CS201", "Databases", "12/3/2019", "2:30", "LH-1"],
            ["CS", 3, "I", "A", "CS301", "Algorithms", "12/3/2019", "4:00", "LH-1"],
            ["CS", 2, "I", "A", "CS202", "Networks", "13/3/2019", "2:30", "LH-1"],
            ["CS", 2, "I", "A", "CS203", "OS", "13/3/2019", "2:30", ""],
        ]
    )
    res_flat = analyze_bdu_flat_exam_sheet(flat_blob, term_sections=[sec, sec2], term_rooms=[room])
    assert res_flat["exam_duration_minutes"] == 90
    assert not any(v["kind"] == "room_time_overlap" for v in res_flat["violations"])
    sun_viols = [v for v in res_flat["violations"] if v["kind"] == "sunday_exam"]
    sun_issues = [i for i in res_flat["issues"] if i["kind"] == "sunday_exam"]
    # Checked Sunday row (row 4) appears ONLY in violations; unchecked Sunday row (row 5, blank room) ONLY in issues
    assert len(sun_viols) == 1 and sun_viols[0]["rows"] == [4]
    assert len(sun_issues) == 1 and sun_issues[0]["row"] == 5 and sun_issues[0]["severity"] == "error"
    assert res_flat["ok"] is False

    # 6. from-offerings/confirm default exam days contain no Sunday
    tid2 = client.post("/timetable/terms", headers=hdr, json={"name": "Default Days Term", "academic_year": "2019"}).json()["id"]
    t2 = db.get(TTTerm, tid2)
    s_t2 = TTSection(term_id=tid2, department_id=dept.id, code="CS-2A", program="CS", year=2, enrollment=40)
    c_t2 = TTCourse(term_id=tid2, code="CS201", name="Databases")
    db.add_all([s_t2, c_t2])
    db.flush()
    off = TTOffering(term_id=tid2, course_id=c_t2.id, code="O-CS201", name="Databases", session_type="lecture", required_room_type="lecture_hall")
    off.sections = [s_t2]
    db.add(off)
    db.commit()
    conf = client.post(f"/timetable/terms/{tid2}/exams/from-offerings/confirm", headers=hdr)
    assert conf.status_code == 200, conf.text
    setup2 = client.get(f"/timetable/terms/{tid2}/exams/setup", headers=hdr).json()
    for d in setup2["exam_days"]:
        assert ethiopian_weekday(parse_ethiopian_date(d)) != "Sunday"


