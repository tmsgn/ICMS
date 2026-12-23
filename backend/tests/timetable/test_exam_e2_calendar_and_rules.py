"""Stage E2 tests: Ethiopian calendar/clock helpers, overlap, shifts, rest days, room stability, capacity, API, migration."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from dataclasses import replace
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.display import rule_label
from app.modules.timetable.engine.ethiopian import (
    ETHIOPIAN_MONTHS_AM,
    ETHIOPIAN_MONTHS_EN,
    EthiopianDate,
    ethiopian_days_between,
    ethiopian_to_gregorian,
    ethiopian_weekday,
    format_ethiopian_clock,
    format_ethiopian_date,
    format_ethiopian_short,
    format_western_clock,
    gregorian_to_ethiopian,
    is_ethiopian_leap_year,
    parse_ethiopian_clock,
    parse_ethiopian_date,
)
from app.modules.timetable.engine.exam import (
    ExamImportData,
    ExamInvigilator,
    ExamItem,
    ExamPlacement,
    ExamRoom,
    ExamSection,
    ExamSettings,
    ExamSlot,
    effective_exam_capacity,
    solve_exams,
    validate_exams,
)
from app.modules.timetable.engine.keys import normalize_key
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient


def test_ethiopian_module_is_pure_python_ast() -> None:
    path = (
        Path(__file__).resolve().parents[2]
        / "app"
        / "modules"
        / "timetable"
        / "engine"
        / "ethiopian.py"
    )
    forbidden = ("fastapi", "sqlalchemy", "alembic", "starlette", "openpyxl", "reportlab", "ortools")
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not any(bad in alias.name.lower() for bad in forbidden)
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").lower()
            assert not any(bad in mod for bad in forbidden)


def test_ethiopian_calendar_conversion_leap_years_formatting_and_typos() -> None:
    assert len(ETHIOPIAN_MONTHS_EN) == 13
    assert len(ETHIOPIAN_MONTHS_AM) == 13
    assert is_ethiopian_leap_year(2015) is True
    assert is_ethiopian_leap_year(2016) is False
    assert is_ethiopian_leap_year(2019) is True

    # Leap-year boundary: 6 Pagume 2015 -> 2023-09-11; 1 Meskerem 2016 -> 2023-09-12
    p6 = EthiopianDate(2015, 13, 6)
    assert ethiopian_to_gregorian(p6) == date(2023, 9, 11)
    assert gregorian_to_ethiopian(date(2023, 9, 11)) == p6
    m1 = EthiopianDate(2016, 1, 1)
    assert ethiopian_to_gregorian(m1) == date(2023, 9, 12)
    assert gregorian_to_ethiopian(date(2023, 9, 12)) == m1

    # BDU 2019 Sem I mid-exam week reference dates
    h7 = parse_ethiopian_date("7/3/2019")
    assert h7 == EthiopianDate(2019, 3, 7)
    assert ethiopian_to_gregorian(h7) == date(2026, 11, 16)
    assert ethiopian_weekday(h7) == "Monday"
    assert format_ethiopian_date(h7) == "7 Hidar 2019"
    assert format_ethiopian_date(h7, amharic=True) == "7 ኅዳር 2019"
    assert format_ethiopian_short(h7) == "7/3/2019"

    h12 = parse_ethiopian_date("12/3/2019")
    h13 = parse_ethiopian_date("13/3/2019")
    h14 = parse_ethiopian_date("14/3/2019")
    assert ethiopian_weekday(h13) == "Sunday"
    assert ethiopian_days_between(h12, h14) == 2

    # All listed typos must be rejected with clear ValueErrors
    for bad in ("11/3/209", "2109-11-03", "11/3/2109", "15/13/2019", "6/13/2016", "31/3/2019", "0/3/2019", ""):
        with pytest.raises(ValueError):
            parse_ethiopian_date(bad)


def test_ethiopian_clock_round_trip_and_errors() -> None:
    assert parse_ethiopian_clock("2:30") == 510  # 08:30
    assert parse_ethiopian_clock("4:00") == 600  # 10:00
    assert parse_ethiopian_clock("8:00") == 840  # 14:00
    assert parse_ethiopian_clock("12:00") == 1080  # 18:00
    assert format_ethiopian_clock(510) == "2:30"
    assert format_ethiopian_clock(600) == "4:00"
    assert format_ethiopian_clock(840) == "8:00"
    assert format_western_clock(510) == "08:30"
    assert format_western_clock(840) == "14:00"

    for bad in ("0:30", "13:00", "2:60", "abc", ""):
        with pytest.raises(ValueError):
            parse_ethiopian_clock(bad)


def _overlap_data() -> ExamImportData:
    days = ("7/3/2019", "8/3/2019")
    slots = (
        ExamSlot("S230", "2:30 EC", 0, 2, start_minute=510, duration_minutes=180),  # 08:30-11:30
        ExamSlot("S400", "4:00 EC", 1, 3, start_minute=600, duration_minutes=180),  # 10:00-13:00 (overlaps S230!)
        ExamSlot("S800", "8:00 EC", 2, 4, start_minute=840, duration_minutes=180),  # 14:00-17:00 (no overlap)
    )
    rooms = {normalize_key("GLR-302"): ExamRoom("GLR-302", "Main", 80, 2)}
    sections = {
        normalize_key("SE-2A"): ExamSection("SE-2A", "SE", 2, 50, "SE 2A", 2),
        normalize_key("IT-4A"): ExamSection("IT-4A", "IT", 4, 40, "IT 4A", 3),
    }
    invigs = {normalize_key("Inv 1"): ExamInvigilator("Inv 1", (), 2)}
    exams = (
        ExamItem("EX-1", "ITec4081", "GIS", ("IT-4A",), "", ("Inv 1",), 40, 2, allowed_slot_codes=("S230",)),
        ExamItem("EX-2", "Math2041", "Discrete Math", ("SE-2A",), "", ("Inv 1",), 50, 3, allowed_slot_codes=("S400", "S800")),
    )
    return ExamImportData(
        settings=ExamSettings("Overlap Test", days, 5, 1, exam_duration_minutes=180),
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators=invigs,
        exams=exams,
    )


def test_time_overlap_detection_shift_rule_and_solver_enforcement() -> None:
    data = _overlap_data()
    # 1. Validator catches 2:30 vs 4:00 overlap on same room AND same invigilator
    clashing = (
        ExamPlacement("EX-1", "7/3/2019", "S230", "GLR-302"),
        ExamPlacement("EX-2", "7/3/2019", "S400", "GLR-302"),
    )
    rep = validate_exams(data, clashing)
    assert rep.count("room_time_overlap") == 1
    assert rep.count("invigilator_time_overlap") == 1
    assert rule_label("room_time_overlap") == "Room time overlap"
    assert rule_label("invigilator_time_overlap") == "Invigilator time overlap"

    # 2. Validator catches allowed_slot violation
    wrong_shift = (
        ExamPlacement("EX-1", "7/3/2019", "S800", "GLR-302"),
        ExamPlacement("EX-2", "8/3/2019", "S800", "GLR-302"),
    )
    rep_shift = validate_exams(data, wrong_shift)
    assert rep_shift.count("allowed_slot") == 1
    assert rule_label("allowed_slot") == "Exam placed outside allowed shift"

    # 3. Solver respects both overlap and shift rules -> 0 violations
    res = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}, res.diagnostics
    assert validate_exams(data, res.placements).ok
    by_code = {p.exam_code: p for p in res.placements}
    assert by_code["EX-1"].slot_code == "S230"
    assert by_code["EX-2"].slot_code in {"S400", "S800"}
    if by_code["EX-1"].day == by_code["EX-2"].day:
        assert by_code["EX-2"].slot_code == "S800"


def test_calendar_aware_rest_days_with_real_gap() -> None:
    # 13/3/2019 (Sunday) is skipped -> 12/3 to 14/3 already has 1 full rest day!
    days = ("11/3/2019", "12/3/2019", "14/3/2019")
    slots = (ExamSlot("AM", "2:30 EC", 0, 2, start_minute=510, duration_minutes=180),)
    rooms = {normalize_key("R1"): ExamRoom("R1", "Main", 60, 2)}
    sections = {normalize_key("CS-2A"): ExamSection("CS-2A", "CS", 2, 50, "CS 2A", 2)}
    exams = (
        ExamItem("EX-1", "CS201", "Prog II", ("CS-2A",), "", (), 50, 2),
        ExamItem("EX-2", "CS202", "DB", ("CS-2A",), "", (), 50, 3),
    )
    data = ExamImportData(
        settings=ExamSettings("Rest Test", days, 5, 1, min_rest_days=1, min_rest_days_hard=True),
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    # 11/3 and 12/3 have 0 rest days -> violates min_rest_days
    bad = (
        ExamPlacement("EX-1", "11/3/2019", "AM", "R1"),
        ExamPlacement("EX-2", "12/3/2019", "AM", "R1"),
    )
    assert validate_exams(data, bad).count("min_rest_days") == 1
    assert rule_label("min_rest_days") == "Insufficient rest days between exams"

    # 12/3 and 14/3 have 1 rest day (13/3) -> VALID!
    good = (
        ExamPlacement("EX-1", "12/3/2019", "AM", "R1"),
        ExamPlacement("EX-2", "14/3/2019", "AM", "R1"),
    )
    assert validate_exams(data, good).ok

    # Solver finds a valid placement with 0 violations (never places both on 11/3 & 12/3)
    res = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}
    assert validate_exams(data, res.placements).ok
    placed_days = {p.day for p in res.placements}
    assert placed_days != {"11/3/2019", "12/3/2019"}


def test_room_stability_capacity_derivation_and_determinism() -> None:
    days = ("7/3/2019", "8/3/2019", "9/3/2019")
    slots = (ExamSlot("AM", "2:30 EC", 0, 2, start_minute=510, duration_minutes=180),)
    rooms = {
        normalize_key("SMALL"): ExamRoom("SMALL", "Main", 60, 2),
        normalize_key("HALL-1"): ExamRoom("HALL-1", "Main", 90, 3),
        normalize_key("HALL-2"): ExamRoom("HALL-2", "Main", 90, 4),
    }
    sections = {normalize_key("CS-2A"): ExamSection("CS-2A", "CS", 2, 50, "CS 2A", 2)}
    exams = (
        ExamItem("EX-1", "C1", "Course 1", ("CS-2A",), "", (), 0, 2),  # 0 -> auto-derive
        ExamItem("EX-2", "C2", "Course 2", ("CS-2A",), "", (), 0, 3),
        ExamItem("EX-3", "C3", "Course 3", ("CS-2A",), "", (), 0, 4),
    )
    # seating_ratio=1.5 -> 50 * 1.5 = 75 seats -> SMALL(60) cannot fit!
    data = ExamImportData(
        settings=ExamSettings("Cap+Stab", days, 5, 7, w_exam_room_stability=50, seating_ratio=1.5),
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=exams,
    )
    assert effective_exam_capacity(exams[0], data) == 75

    res1 = solve_exams(data, time_limit_seconds=5, random_seed=7)
    res2 = solve_exams(data, time_limit_seconds=5, random_seed=7)
    assert res1.status == "STAGE_OPTIMAL"
    assert res1.placements == res2.placements  # deterministic
    assert validate_exams(data, res1.placements).ok
    used_rooms = {p.room_code for p in res1.placements}
    assert "SMALL" not in used_rooms
    assert len(used_rooms) == 1  # room stability keeps section in 1 room


def test_e2_exam_settings_and_setup_api_validation(tmp_path: Path) -> None:
    db_file = tmp_path / "tt_e2_api.db"
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    app = create_app()

    def _override():
        s: Session = Local()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override
    db = Local()
    try:
        computing = get_or_create_default_faculty(db)
        u = User(username="e2_tt", email=None, password_hash=hash_password("Pass!123"), role=ROLE_TIMETABLE_OFFICER, faculty_id=computing.id, is_active=True)
        db.add(u)
        db.commit()
        db.refresh(u)
        hdr = {"Authorization": f"Bearer {create_access_token(u)}"}
        client = SyncASGIClient(app)

        tid = client.post("/timetable/terms", headers=hdr, json={"name": "E2 Term"}).json()["id"]
        files = {"file": ("t.xlsx", template_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        bid = client.post(f"/timetable/terms/{tid}/import/preview", headers=hdr, files=files).json()["batch_id"]
        client.post(f"/timetable/terms/{tid}/import/{bid}/confirm", headers=hdr)

        # Patch exam settings
        r = client.request(
            "PATCH",
            f"/timetable/terms/{tid}/settings",
            headers=hdr,
            json={
                "exam_duration_minutes": 150,
                "w_exam_room_stability": 45,
                "min_rest_days": 1,
                "min_rest_days_hard": True,
                "seating_ratio": 1.25,
                "use_ethiopian_clock": True,
            },
        )
        assert r.status_code == 200, r.text
        st = r.json()["settings"]
        assert "allow_shared_room" not in st
        assert st["exam_duration_minutes"] == 150
        assert st["w_exam_room_stability"] == 45
        assert st["min_rest_days"] == 1
        assert st["min_rest_days_hard"] is True
        assert st["seating_ratio"] == 1.25

        # Legacy stored allow_shared_room=True in DB & snapshot is ignored without error
        from app.modules.timetable.models import TTTerm
        from app.modules.timetable.repository import deserialize_exam_import_data, load_term_exam_data

        term_row = db.get(TTTerm, tid)
        assert term_row is not None
        term_row.default_settings = {**(term_row.default_settings or {}), "allow_shared_room": True}
        db.commit()
        r_legacy = client.get(f"/timetable/terms/{tid}/settings", headers=hdr)
        assert r_legacy.status_code == 200
        assert "allow_shared_room" not in r_legacy.json()["settings"]
        loaded_data = load_term_exam_data(db, tid)
        assert not hasattr(loaded_data.settings, "allow_shared_room")
        deser_data = deserialize_exam_import_data(
            {"settings": {"title": "Legacy", "exam_days": ["7/3/2019"], "allow_shared_room": True}}
        )
        assert not hasattr(deser_data.settings, "allow_shared_room")

        # Invalid Ethiopian date in exam setup -> 422
        r_bad = client.post(
            f"/timetable/terms/{tid}/exams/setup",
            headers=hdr,
            json={
                "exam_days": ["15/13/2019"],
                "slots": [{"code": "AM", "label": "Morning", "start_time": "2:30"}],
                "invigilators": [],
                "exams": [],
            },
        )
        assert r_bad.status_code == 422

        # Valid Ethiopian dates + Ethiopian start_time + allowed_slots -> 200 & round-trips
        r_ok = client.post(
            f"/timetable/terms/{tid}/exams/setup",
            headers=hdr,
            json={
                "exam_days": ["7/3/2019", "9/3/2019"],
                "slots": [
                    {"code": "AM", "label": "Morning 2:30 EC", "sort_order": 0, "start_time": "2:30", "duration_minutes": 180},
                    {"code": "PM", "label": "Afternoon 8:00 EC", "sort_order": 1, "start_time": "8:00", "duration_minutes": 180},
                ],
                "invigilators": [],
                "exams": [
                    {
                        "code": "EX-1",
                        "course_code": "SE301",
                        "course_name": "DB",
                        "section_codes": ["SE-3A"],
                        "common_group": "",
                        "invigilators": [],
                        "min_capacity": 0,
                        "allowed_slots": ["AM"],
                    }
                ],
            },
        )
        assert r_ok.status_code == 200, r_ok.text
        got = client.get(f"/timetable/terms/{tid}/exams/setup", headers=hdr).json()
        assert got["slots"][0]["start_minute"] == 510
        assert got["slots"][0]["start_time"] == "2:30"
        assert got["exams"][0]["allowed_slots"] == ["AM"]
    finally:
        db.close()
        eng.dispose()


def test_migration_0006_exam_calendar_rules_up_down_up_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "mig0006.db"
    backend_dir = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file.as_posix()}"}
    for args in (
        ["-m", "alembic", "upgrade", "head"],
        ["-m", "alembic", "downgrade", "0005_tt_exam_snapshot"],
        ["-m", "alembic", "upgrade", "head"],
    ):
        proc = subprocess.run([sys.executable, *args], cwd=backend_dir, env=env, capture_output=True, text=True)
        assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"
