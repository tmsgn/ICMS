"""Stage 4: 5-Faculty Campus E2E, Capacity & Blocker Diagnostics tests.

Runs cleanly on BOTH SQLite (default) and PostgreSQL 16 (when TEST_DATABASE_URL is set).

Covers:
1. Five distinct faculties created via ``POST /timetable/faculties`` as ``admin``:
   - Computing (from ``docs/sample_data/sample_input_real.xlsx``, Mon-Fri, ``3:50-4:30``)
   - Civil & Water Resources (from ``docs/sample_data/sample_engineering_synthetic.xlsx``,
     Mon-Sat, custom ``3:50-4:40``, ``prac``, parallel labs, reserved slots, dual-use room,
     similar-name lecturer confirmation ``"Instructor 1"`` vs ``"Instructor 001"``)
   - Electrical Engineering (custom room types ``high_voltage_lab``, ``electronics_lab``)
   - Mechanical Engineering (custom room types ``thermodynamics_lab``, ``manufacturing_workshop``)
   - Chemical Engineering (custom room types ``chemical_process_lab``, ``analytical_lab``)
2. Each faculty operates under its own faculty-scoped ``timetable_officer`` with
   verified cross-faculty ``403`` isolation.
3. Genuinely shared campus rooms (canonical variants ``NDA-5``/``NDA 5``,
   ``CAMPUS-HALL-1``/``CAMPUSHALL1``/``CAMPUS HALL 1``) and shared service lecturers
   (``Instructor 005`` exact auto-link + ``Instructor 1`` explicit confirm step).
4. Sequential generate -> validate (0 violations) -> publish 1 -> 2 -> 3 -> 4 -> 5
   for BOTH class timetables AND exam schedules:
   - Asserts 0 intra-faculty violations AND 0 cross-faculty room/lecturer/invigilator
     clashes across all 5 published timetables combined.
   - Prints exact per-faculty class & exam solve times and exact remaining free room
     capacity available to the 5th faculty (Chemical) right before it solves and after
     it publishes.
5. Cross-faculty manual move (class) and exam move onto a slot held by another faculty
   rejected naming the holding faculty.
6. Two saturation / blocked-faculty scenarios:
   - Shared room exhaustion -> ``INFEASIBLE`` with diagnostics naming the blocking
     faculty(ies) and blocking room.
   - Shared lecturer exhaustion -> ``INFEASIBLE`` with diagnostics naming the blocking
     faculty(ies) and blocking lecturer.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from io import BytesIO
import os
from pathlib import Path
import time

from openpyxl import Workbook
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import Faculty
import app.core.models  # noqa: F401
from app.core.roles import ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.campus import canonical_room_code
from app.modules.timetable.engine.ethiopian import (
    ethiopian_weekday,
    format_ethiopian_short,
    gregorian_to_ethiopian,
)
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.models import (
    TTCampusRoom,
    TTCourse,
    TTDepartment,
    TTExamPlacement,
    TTOffering,
    TTPlacedSession,
    TTRoom,
    TTSection,
    TTTeacher,
    TTTerm,
    TTTimeBlock,
    TTVersion,
)
from app.modules.timetable.repository import load_term_import_data
from tests.core.conftest import SyncASGIClient

REPO_ROOT = Path(__file__).resolve().parents[3]
SAMPLE_COMPUTING = REPO_ROOT / "docs" / "sample_data" / "sample_input_real.xlsx"
SAMPLE_ENGINEERING = REPO_ROOT / "docs" / "sample_data" / "sample_engineering_synthetic.xlsx"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _ethiopian_week_days(count: int = 5) -> list[str]:
    """Return ``count`` consecutive non-Sunday Ethiopian short dates starting on Monday."""
    d = date(2026, 11, 2)  # Monday
    out: list[str] = []
    while len(out) < count:
        ed = gregorian_to_ethiopian(d)
        if ethiopian_weekday(ed) != "Sunday":
            out.append(format_ethiopian_short(ed))
        d = date.fromordinal(d.toordinal() + 1)
    return out


def _build_faculty_workbook(
    *,
    title: str,
    working_days: str,
    time_blocks: list[tuple[str, str, str, str, int | None, str]],
    teachers: list[tuple[str, str, str]],
    rooms: list[tuple[str, str, int, str, str, str]],
    sections: list[tuple[str, str, str, int, int, int, int, str, str]],
    courses: list[tuple[str, str, int]],
    sessions: list[tuple],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Settings"
    ws.append(["key", "value"])
    for k, v in [
        ("title", title),
        ("working_days", working_days),
        ("solver_time_limit_seconds", 30),
        ("ethiopian_time_labels", "no"),
        ("band_mode", "yes"),
        ("allow_single_period_in_band_mode", "yes"),
        ("allow_cross_band_sessions", "yes"),
        ("one_lab_per_half_day", "yes"),
    ]:
        ws.append([k, v])

    tb = wb.create_sheet("TimeBlocks")
    tb.append(["code", "start", "end", "kind", "band", "label"])
    for r in time_blocks:
        tb.append(list(r))

    tr = wb.create_sheet("Teachers")
    tr.append(["name", "title", "staff_id", "available_days", "available_from", "available_to", "max_minutes_per_day", "max_minutes_per_week"])
    for name, title_val, staff_id in teachers:
        tr.append([name, title_val, staff_id, "", "08:00", "19:00", 480, 1440])

    rm = wb.create_sheet("Rooms")
    rm.append(["code", "building", "capacity", "room_type", "room_types", "features", "display_name"])
    for code, bldg, cap, rtype, rtypes, feats in rooms:
        rm.append([code, bldg, cap, rtype, rtypes, feats, code])

    sc = wb.create_sheet("Sections")
    sc.append(["code", "program", "department", "year", "enrollment", "group1_enrollment", "group2_enrollment", "display_name", "home_room", "home_rooms", "reserved_slots"])
    for code, prog, dept, yr, enr, g1, g2, home, reserved in sections:
        sc.append([code, prog, dept, yr, enr, g1, g2, code, home, home, reserved])

    cs = wb.create_sheet("Courses")
    cs.append(["code", "name", "credits"])
    for r in courses:
        cs.append(list(r))

    ss = wb.create_sheet("Sessions")
    ss.append([
        "code", "course_code", "name", "session_type", "weekly_frequency",
        "consecutive_periods", "scope", "section_codes", "group", "teachers",
        "min_capacity", "required_room_type", "required_features",
    ])
    for r in sessions:
        ss.append(list(r))

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _std_blocks_custom(p3_label: str = "3:50-4:35") -> list[tuple[str, str, str, str, int | None, str]]:
    return [
        ("P1", "08:00", "09:00", "teaching", 1, "2:00-2:50"),
        ("P2", "09:00", "10:00", "teaching", 1, "2:55-3:45"),
        ("P3", "10:00", "11:00", "teaching", 2, p3_label),
        ("P4", "11:00", "12:00", "teaching", 2, "4:40-5:30"),
        ("P5", "12:00", "13:00", "teaching", 2, "5:35-6:25"),
        ("LUNCH", "13:00", "14:00", "lunch", None, "6:30-7:30"),
        ("P6", "14:00", "15:00", "teaching", 3, "7:35-8:25"),
        ("P7", "15:00", "16:00", "teaching", 3, "8:30-9:20"),
        ("P8", "16:00", "17:00", "teaching", 4, "9:25-10:15"),
        ("P9", "17:00", "18:00", "teaching", 4, "10:20-11:10"),
        ("P10", "18:00", "19:00", "teaching", 4, "11:15-12:05"),
    ]


def _make_test_env(tmp_path: Path):
    pg_url = os.environ.get("TEST_DATABASE_URL", "")
    is_pg = pg_url.startswith("postgresql")
    db_url = pg_url if is_pg else f"sqlite:///{(tmp_path / 'five_fac.db').as_posix()}"
    engine = build_engine(db_url)
    if is_pg:
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    app = create_app()

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    return app, engine, SessionLocal, is_pg, db_url


def _cleanup_test_env(engine, is_pg: bool) -> None:
    try:
        if is_pg:
            with engine.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    finally:
        engine.dispose()


def _wait_job(client: SyncASGIClient, hdr: dict[str, str], job_id: int, timeout_s: float = 120.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        r = client.get(f"/timetable/jobs/{job_id}", headers=hdr)
        assert r.status_code == 200, r.text
        body = r.json()
        if body["status"] in {"done", "failed", "cancelled"}:
            return body
        time.sleep(0.15)
    raise AssertionError(f"Job {job_id} did not finish within {timeout_s}s")


def _shared_room_free_capacity(db: Session, term_id: int, canonical_codes: set[str]) -> dict:
    """Compute exact free vs externally booked room-period capacity for ``canonical_codes``."""
    data = load_term_import_data(db, term_id, include_external=True)
    teaching = [b for b in data.time_blocks if b.kind == "teaching"]
    days = list(data.settings.working_days)
    per_room_total = len(teaching) * len(days)

    target_room_codes = {
        code
        for code, room in data.rooms.items()
        if canonical_room_code(room.code) in canonical_codes
    }
    total_slots = 0
    booked_slots = 0
    by_faculty: dict[str, int] = defaultdict(int)
    per_room: dict[str, dict] = {}
    for rk in sorted(target_room_codes):
        room = data.rooms[rk]
        r_booked = 0
        for d in days:
            for b in teaching:
                holders = {
                    eb.holder_faculty
                    for eb in data.external_bookings
                    if eb.resource_kind == "room"
                    and canonical_room_code(eb.resource_key) == canonical_room_code(room.code)
                    and eb.day == d
                    and b.start < eb.end
                    and eb.start < b.end
                }
                if holders:
                    r_booked += 1
                    for h in holders:
                        by_faculty[h] += 1
        total_slots += per_room_total
        booked_slots += r_booked
        per_room[room.code] = {
            "total": per_room_total,
            "booked": r_booked,
            "free": per_room_total - r_booked,
        }
    free_slots = total_slots - booked_slots
    pct_free = (free_slots / total_slots * 100.0) if total_slots else 0.0
    return {
        "total_slots": total_slots,
        "booked_slots": booked_slots,
        "free_slots": free_slots,
        "pct_free": round(pct_free, 2),
        "by_faculty": dict(by_faculty),
        "per_room": per_room,
    }


def _assert_zero_campus_clashes(db: Session, academic_year: str, semester: str) -> tuple[int, int]:
    """Assert ZERO cross-faculty room/lecturer/invigilator clashes across all published versions."""
    pub_vers = list(
        db.scalars(
            select(TTVersion)
            .join(TTTerm, TTTerm.id == TTVersion.term_id)
            .where(
                TTVersion.status == "published",
                TTTerm.academic_year == academic_year,
                TTTerm.semester == semester,
            )
        )
    )
    room_intervals: dict[tuple[int, int], list[tuple[int, int, str, str]]] = defaultdict(list)
    lec_intervals: dict[tuple[int, int], list[tuple[int, int, str, str]]] = defaultdict(list)

    class_count = 0
    exam_count = 0
    for v in pub_vers:
        term = db.get(TTTerm, v.term_id)
        assert term is not None
        fac = db.get(Faculty, term.faculty_id)
        assert fac is not None
        if v.schedule_type == "class":
            class_count += 1
            placed = list(
                db.scalars(
                    select(TTPlacedSession)
                    .options(
                        selectinload(TTPlacedSession.room),
                        selectinload(TTPlacedSession.offering).selectinload(TTOffering.teachers),
                    )
                    .where(TTPlacedSession.version_id == v.id)
                )
            )
            for ps in placed:
                if ps.room and ps.room.campus_room_id is not None:
                    room_intervals[(ps.room.campus_room_id, int(ps.day))].append(
                        (int(ps.start_minute), int(ps.end_minute), fac.name, ps.offering.code)
                    )
                if ps.offering:
                    for t in ps.offering.teachers:
                        if t.campus_lecturer_id is not None:
                            # Skip main instructor only when instructor_attends_lab=False and TA exists
                            if (
                                not ps.offering.instructor_attends_lab
                                and (ps.offering.session_type or "").casefold() in {"lab", "prac", "practical"}
                                and any(str(val).casefold() == "ta" for val in (ps.offering.teacher_roles or {}).values())
                                and str((ps.offering.teacher_roles or {}).get(t.name, "")).casefold() != "ta"
                            ):
                                continue
                            lec_intervals[(t.campus_lecturer_id, int(ps.day))].append(
                                (int(ps.start_minute), int(ps.end_minute), fac.name, ps.offering.code)
                            )
        elif v.schedule_type == "exam":
            exam_count += 1
            ex_placed = list(
                db.scalars(
                    select(TTExamPlacement)
                    .options(
                        selectinload(TTExamPlacement.room),
                        selectinload(TTExamPlacement.slot),
                        selectinload(TTExamPlacement.exam).selectinload(TTExamPlacement.exam.property.mapper.class_.invigilators),
                    )
                    .where(TTExamPlacement.version_id == v.id)
                )
            )
            from app.modules.timetable.engine.ethiopian import ethiopian_to_gregorian, try_parse_ethiopian_date

            for ep in ex_placed:
                ed = try_parse_ethiopian_date(ep.day_label)
                if ed is None or ep.slot is None or ep.slot.start_minute is None:
                    continue
                wd = ethiopian_to_gregorian(ed).weekday() + 1
                s_min = int(ep.slot.start_minute)
                e_min = s_min + int(ep.slot.duration_minutes or 90)
                if ep.room and ep.room.campus_room_id is not None:
                    room_intervals[(ep.room.campus_room_id, wd)].append(
                        (s_min, e_min, fac.name, f"EXAM:{ep.exam.code}")
                    )
                for inv in ep.exam.invigilators:
                    if inv.campus_lecturer_id is not None:
                        lec_intervals[(inv.campus_lecturer_id, wd)].append(
                            (s_min, e_min, fac.name, f"EXAM:{ep.exam.code}")
                        )

    def _check_map(label: str, mp: dict) -> None:
        for (res_id, day), entries in mp.items():
            entries.sort()
            for i in range(len(entries)):
                s1, e1, f1, c1 = entries[i]
                for j in range(i + 1, len(entries)):
                    s2, e2, f2, c2 = entries[j]
                    if s2 >= e1:
                        break
                    if f1 != f2:
                        raise AssertionError(
                            f"Cross-faculty {label} clash on resource={res_id} day={day}: "
                            f"{f1} ({c1} {s1}-{e1}) vs {f2} ({c2} {s2}-{e2})"
                        )

    _check_map("room", room_intervals)
    _check_map("lecturer/invigilator", lec_intervals)
    return class_count, exam_count


def test_five_faculty_campus_e2e_capacity_and_isolation(tmp_path: Path) -> None:
    assert SAMPLE_COMPUTING.exists()
    assert SAMPLE_ENGINEERING.exists()

    app, engine, SessionLocal, is_pg, _db_url = _make_test_env(tmp_path)
    try:
        client = SyncASGIClient(app)
        pw = hash_password("Pass!123")
        with SessionLocal() as db:
            admin = User(username="s4_admin", password_hash=pw, role=ROLE_ADMIN, faculty_id=None, is_active=True)
            db.add(admin)
            db.commit()
            admin_hdr = {"Authorization": f"Bearer {create_access_token(admin)}"}

        faculty_specs = [
            ("COMPUTING", "Faculty of Computing", "Computing"),
            ("CIVIL_WR", "Civil & Water Resources", "Civil & WR"),
            ("ELECTRICAL", "Electrical Engineering", "Electrical"),
            ("MECHANICAL", "Mechanical Engineering", "Mechanical"),
            ("CHEMICAL", "Chemical Engineering", "Chemical"),
        ]
        fac_ids: dict[str, int] = {}
        off_hdrs: dict[str, dict[str, str]] = {}

        for code, name, short_name in faculty_specs:
            r = client.post(
                "/timetable/faculties",
                headers=admin_hdr,
                json={"code": code, "name": name, "short_name": short_name},
            )
            assert r.status_code == 201, r.text
            fid = r.json()["id"]
            fac_ids[code] = fid
            with SessionLocal() as db:
                u = User(
                    username=f"off_{code.lower()}",
                    password_hash=pw,
                    role=ROLE_TIMETABLE_OFFICER,
                    faculty_id=fid,
                    is_active=True,
                )
                db.add(u)
                db.commit()
                off_hdrs[code] = {"Authorization": f"Bearer {create_access_token(u)}"}

        # Create one term per faculty in the SAME academic year & semester
        term_ids: dict[str, int] = {}
        for code, name, _short in faculty_specs:
            wd = [1, 2, 3, 4, 5, 6] if code == "CIVIL_WR" else [1, 2, 3, 4, 5]
            rt = client.post(
                "/timetable/terms",
                headers=off_hdrs[code],
                json={"name": f"{name} 2019-I", "academic_year": "2019", "semester": "I", "working_days": wd},
            )
            assert rt.status_code == 201, rt.text
            term_ids[code] = rt.json()["id"]

        # Verify strict cross-faculty 403 isolation
        assert client.get(f"/timetable/terms/{term_ids['COMPUTING']}/settings", headers=off_hdrs["CIVIL_WR"]).status_code == 403
        assert client.get(f"/timetable/terms/{term_ids['CHEMICAL']}/versions", headers=off_hdrs["ELECTRICAL"]).status_code == 403

        # Prepare synthetic workbooks for Electrical, Mechanical, Chemical
        workbooks: dict[str, tuple[str, bytes]] = {
            "COMPUTING": ("computing.xlsx", SAMPLE_COMPUTING.read_bytes()),
            "CIVIL_WR": ("civil_wr.xlsx", SAMPLE_ENGINEERING.read_bytes()),
            "ELECTRICAL": (
                "electrical.xlsx",
                _build_faculty_workbook(
                    title="Electrical Engineering 2019-I",
                    working_days="1,2,3,4,5",
                    time_blocks=_std_blocks_custom("3:50-4:35"),
                    teachers=[
                        ("Elec Instructor 001", "Dr.", "EL-001"),
                        ("Elec Instructor 002", "Eng.", "EL-002"),
                        ("Instructor 005", "Lecturer", ""),
                    ],
                    rooms=[
                        ("EL-HV-1", "Power Block", 40, "high_voltage_lab", "high_voltage_lab", "HV_BENCH"),
                        ("EL-ELX-1", "Electronics Block", 40, "electronics_lab", "electronics_lab", "SCOPE"),
                        ("EL-101", "Elec Wing", 55, "lecture_hall", "lecture_hall", "PROJECTOR"),
                        ("CAMPUSHALL1", "Central Campus", 120, "lecture_hall", "lecture_hall", "PROJECTOR"),
                        ("NDA-5", "BDU-NDA", 45, "lecture_hall", "lecture_hall", "PROJECTOR"),
                    ],
                    sections=[("EE-2A", "Electrical", "EE", 2, 40, 20, 20, "EL-101", "")],
                    courses=[
                        ("EE201", "Circuit Analysis", 4),
                        ("EE202", "High Voltage Lab", 2),
                        ("EE203", "Shared Engineering Ethics", 2),
                    ],
                    sessions=[
                        ("EE201-L", "EE201", "Circuit Analysis", "lecture", 1, 3, "whole_section", "EE-2A", None, "Elec Instructor 001", 40, "lecture_hall", "PROJECTOR"),
                        ("EE202-P", "EE202", "High Voltage Lab", "prac", 1, 3, "group", "EE-2A", "G1", "Elec Instructor 002", 20, "high_voltage_lab", "HV_BENCH"),
                        ("EE203-L", "EE203", "Shared Engineering Ethics", "lecture", 1, 2, "whole_section", "EE-2A", None, "Instructor 005", 40, "lecture_hall", "PROJECTOR"),
                    ],
                ),
            ),
            "MECHANICAL": (
                "mechanical.xlsx",
                _build_faculty_workbook(
                    title="Mechanical Engineering 2019-I",
                    working_days="1,2,3,4,5",
                    time_blocks=_std_blocks_custom("3:50-4:45"),
                    teachers=[
                        ("Mech Instructor 001", "Dr.", "ME-001"),
                        ("Mech Instructor 002", "Eng.", "ME-002"),
                        ("Instructor 005", "Lecturer", ""),
                    ],
                    rooms=[
                        ("ME-TH-1", "Thermo Wing", 40, "thermodynamics_lab", "thermodynamics_lab", "BOILER"),
                        ("ME-WS-1", "Workshop", 40, "manufacturing_workshop", "manufacturing_workshop", "LATHE"),
                        ("ME-101", "Mech Wing", 55, "lecture_hall", "lecture_hall", "PROJECTOR"),
                        ("CAMPUS HALL 1", "Central Campus", 120, "lecture_hall", "lecture_hall", "PROJECTOR"),
                        ("NDA-5", "BDU-NDA", 45, "lecture_hall", "lecture_hall", "PROJECTOR"),
                    ],
                    sections=[("ME-2A", "Mechanical", "ME", 2, 42, 21, 21, "ME-101", "")],
                    courses=[
                        ("ME201", "Thermodynamics I", 4),
                        ("ME202", "Manufacturing Workshop", 2),
                        ("ME203", "Shared Industrial Economy", 2),
                    ],
                    sessions=[
                        ("ME201-L", "ME201", "Thermodynamics I", "lecture", 1, 3, "whole_section", "ME-2A", None, "Mech Instructor 001", 42, "lecture_hall", "PROJECTOR"),
                        ("ME202-P", "ME202", "Manufacturing Workshop", "lab", 1, 3, "group", "ME-2A", "G1", "Mech Instructor 002", 21, "manufacturing_workshop", "LATHE"),
                        ("ME203-L", "ME203", "Shared Industrial Economy", "lecture", 1, 2, "whole_section", "ME-2A", None, "Instructor 005", 42, "lecture_hall", "PROJECTOR"),
                    ],
                ),
            ),
            "CHEMICAL": (
                "chemical.xlsx",
                _build_faculty_workbook(
                    title="Chemical Engineering 2019-I",
                    working_days="1,2,3,4,5",
                    time_blocks=_std_blocks_custom("3:50-4:30"),
                    teachers=[
                        ("Chem Instructor 001", "Dr.", "CH-001"),
                        ("Chem Instructor 002", "Lecturer", "CH-002"),
                        ("Instructor 005", "Lecturer", ""),
                    ],
                    rooms=[
                        ("CH-PR-1", "Process Wing", 40, "chemical_process_lab", "chemical_process_lab", "REACTOR"),
                        ("CH-AN-1", "Analytical Wing", 40, "analytical_lab", "analytical_lab", "SPECTRO"),
                        ("CH-101", "Chem Wing", 50, "lecture_hall", "lecture_hall", "PROJECTOR"),
                        ("CAMPUS-HALL-1", "Central Campus", 120, "lecture_hall", "lecture_hall", "PROJECTOR"),
                        ("NDA-5", "BDU-NDA", 45, "lecture_hall", "lecture_hall", "PROJECTOR"),
                    ],
                    sections=[("CH-2A", "Chemical", "CH", 2, 38, 19, 19, "CH-101", "")],
                    courses=[
                        ("CH201", "Process Balances", 4),
                        ("CH202", "Chemical Process Lab", 2),
                        ("CH203", "Shared Applied Statistics", 2),
                    ],
                    sessions=[
                        ("CH201-L", "CH201", "Process Balances", "lecture", 1, 3, "whole_section", "CH-2A", None, "Chem Instructor 001", 38, "lecture_hall", "PROJECTOR"),
                        ("CH202-P", "CH202", "Chemical Process Lab", "lab", 1, 3, "group", "CH-2A", "G1", "Chem Instructor 002", 19, "chemical_process_lab", "REACTOR"),
                        ("CH203-L", "CH203", "Shared Applied Statistics", "lecture", 1, 2, "whole_section", "CH-2A", None, "Instructor 005", 38, "lecture_hall", "PROJECTOR"),
                    ],
                ),
            ),
        }

        exam_days = _ethiopian_week_days(5)
        exam_slots = [
            {"code": "AM", "label": "Morning (2:30-4:00 EC)", "sort_order": 0, "start_minute": 510, "duration_minutes": 90},
            {"code": "PM", "label": "Afternoon (8:00-9:30 EC)", "sort_order": 1, "start_minute": 840, "duration_minutes": 90},
        ]
        # Import, generate class & exam, validate, publish sequentially 1 -> 2 -> 3 -> 4 -> 5
        class_metrics: list[dict] = []
        exam_metrics: list[dict] = []
        class_version_ids: dict[str, int] = {}
        exam_version_ids: dict[str, int] = {}
        chem_cap_before = None
        chem_cap_after = None

        for idx, (code, name, _short) in enumerate(faculty_specs, start=1):
            fname, fbytes = workbooks[code]
            hdr = off_hdrs[code]
            tid = term_ids[code]

            prev = client.post(
                f"/timetable/terms/{tid}/import/preview",
                headers=hdr,
                files={"file": (fname, fbytes, XLSX_MIME)},
            )
            assert prev.status_code == 200, prev.text
            pbody = prev.json()
            assert pbody["ok"] is True, f"{code} preview errors: {pbody['errors']}"

            cands = pbody["lecturer_match_candidates"]
            resolutions = None
            if code == "CIVIL_WR":
                cand_names = {c["incoming_name"] for c in cands}
                assert "Instructor 1" in cand_names, f"Expected similar-name confirm candidate for Instructor 1, got {cand_names}"
                # Confirm WITHOUT resolution must fail with 400
                bad_cf = client.post(f"/timetable/terms/{tid}/import/{pbody['batch_id']}/confirm", headers=hdr)
                assert bad_cf.status_code == 400
            if cands:
                # Never auto-merge similar names across faculties; explicitly create distinct records
                resolutions = {c["incoming_name"]: {"action": "create_new"} for c in cands}

            cf = client.post(
                f"/timetable/terms/{tid}/import/{pbody['batch_id']}/confirm",
                headers=hdr,
                json={"lecturer_resolutions": resolutions} if resolutions else None,
            )
            assert cf.status_code == 200, cf.text

            # Ensure Computing also has CAMPUS-HALL-1 so all 5 faculties share both NDA5 & CAMPUSHALL1
            if code == "COMPUTING":
                rr = client.post(
                    f"/timetable/terms/{tid}/rooms",
                    headers=hdr,
                    json={"code": "CAMPUS-HALL-1", "building": "Central Campus", "capacity": 120, "room_type": "lecture_hall"},
                )
                assert rr.status_code == 200, rr.text

            # Measure remaining free capacity on shared campus rooms RIGHT BEFORE 5th faculty solves
            if code == "CHEMICAL":
                with SessionLocal() as db:
                    chem_cap_before = _shared_room_free_capacity(db, tid, {"NDA5", "CAMPUSHALL1"})

            # Generate class timetable
            t0 = time.perf_counter()
            gen_limit = 30 if code == "COMPUTING" else 15
            gen = client.post(
                f"/timetable/terms/{tid}/generate",
                headers=hdr,
                json={"time_limit_seconds": gen_limit, "random_seed": 100 + idx},
            )
            assert gen.status_code == 202, gen.text
            job = _wait_job(client, hdr, gen.json()["job_id"], timeout_s=120.0)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert job["status"] == "done", f"{code} class solve failed: {job}"
            vid = job["version_id"]
            class_version_ids[code] = vid

            ver = client.get(f"/timetable/versions/{vid}", headers=hdr).json()
            v_count = len(ver.get("violations") or [])
            assert v_count == 0, f"{code} class violations: {ver.get('violations')}"

            # Publish class timetable
            pub = client.post(f"/timetable/versions/{vid}/publish", headers=hdr)
            assert pub.status_code == 200, f"{code} class publish failed: {pub.text}"
            class_metrics.append({
                "faculty": code,
                "status": ver["solver_status"],
                "solve_ms": round(elapsed_ms, 1),
                "placed": len(ver["placements"]),
                "violations": v_count,
            })

            # Exam setup + generate + publish using shared room & shared invigilator
            sec_code = {
                "COMPUTING": "CS-2A",
                "CIVIL_WR": "CW-2A",
                "ELECTRICAL": "EE-2A",
                "MECHANICAL": "ME-2A",
                "CHEMICAL": "CH-2A",
            }[code]
            inv_name = "Instructor 005"
            ex_setup = client.post(
                f"/timetable/terms/{tid}/exams/setup",
                headers=hdr,
                json={
                    "exam_days": exam_days,
                    "slots": exam_slots,
                    "invigilators": [{"name": inv_name, "available_days": []}],
                    "exams": [
                        {
                            "code": f"EX-{code}-1",
                            "course_code": f"{code[:2]}E1",
                            "course_name": f"{name} Core Exam",
                            "section_codes": [sec_code],
                            "invigilators": [inv_name],
                            "min_capacity": 30,
                        }
                    ],
                },
            )
            assert ex_setup.status_code == 200, ex_setup.text

            te0 = time.perf_counter()
            ex_gen = client.post(
                f"/timetable/terms/{tid}/exams/generate",
                headers=hdr,
                json={"time_limit_seconds": 15, "random_seed": 200 + idx},
            )
            assert ex_gen.status_code == 202, ex_gen.text
            ex_job = _wait_job(client, hdr, ex_gen.json()["job_id"], timeout_s=90.0)
            ex_elapsed_ms = (time.perf_counter() - te0) * 1000.0
            assert ex_job["status"] == "done", f"{code} exam solve failed: {ex_job}"
            evid = ex_job["version_id"]
            exam_version_ids[code] = evid

            ever = client.get(f"/timetable/versions/{evid}", headers=hdr).json()
            ev_count = len(ever.get("violations") or [])
            assert ev_count == 0, f"{code} exam violations: {ever.get('violations')}"
            epub = client.post(f"/timetable/versions/{evid}/publish", headers=hdr)
            assert epub.status_code == 200, f"{code} exam publish failed: {epub.text}"
            exam_metrics.append({
                "faculty": code,
                "status": ever["solver_status"],
                "solve_ms": round(ex_elapsed_ms, 1),
                "violations": ev_count,
            })

            if code == "CHEMICAL":
                with SessionLocal() as db:
                    chem_cap_after = _shared_room_free_capacity(db, tid, {"NDA5", "CAMPUSHALL1"})

        # Verify ZERO cross-faculty clashes across all 5 published class + 5 published exam schedules
        with SessionLocal() as db:
            cls_cnt, ex_cnt = _assert_zero_campus_clashes(db, "2019", "I")
            assert cls_cnt == 5
            assert ex_cnt == 5

        # Print exact metrics for Stage 4 benchmark report
        print("\n=== STAGE 4 FIVE-FACULTY BENCHMARK ===")
        print(f"DB backend: {'PostgreSQL 16' if is_pg else 'SQLite'}")
        for cm, em in zip(class_metrics, exam_metrics):
            print(
                f"  {cm['faculty']:11s} | class: {cm['status']:8s} {cm['solve_ms']:8.1f} ms "
                f"({cm['placed']} placed, {cm['violations']} viol) | "
                f"exam: {em['status']:13s} {em['solve_ms']:7.1f} ms ({em['violations']} viol)"
            )
        print(f"Chemical BEFORE solve (shared rooms NDA5+CAMPUSHALL1): {chem_cap_before}")
        print(f"Chemical AFTER publish (shared rooms NDA5+CAMPUSHALL1): {chem_cap_after}")
        assert chem_cap_before is not None and chem_cap_before["total_slots"] > 0
        assert chem_cap_before["booked_slots"] > 0
        assert chem_cap_before["free_slots"] > 0

        # Cross-faculty manual move (class) and exam move rejection naming holding faculty
        with SessionLocal() as db:
            # Find a Computing class placement on NDA-5
            comp_ps = db.scalar(
                select(TTPlacedSession)
                .join(TTRoom, TTRoom.id == TTPlacedSession.room_id)
                .where(
                    TTPlacedSession.version_id == class_version_ids["COMPUTING"],
                    TTRoom.code == "NDA-5",
                )
            )
            assert comp_ps is not None
            comp_day = int(comp_ps.day)
            comp_blk = comp_ps.start_period_code

            # Unpublish Chemical draft copy check: unpublish Chemical class version so we can test manual move
            comp_ex = db.scalar(
                select(TTExamPlacement)
                .options(selectinload(TTExamPlacement.room), selectinload(TTExamPlacement.slot))
                .where(TTExamPlacement.version_id == exam_version_ids["COMPUTING"])
            )
            assert comp_ex is not None
            comp_ex_day = comp_ex.day_label
            comp_ex_slot = comp_ex.slot.code
            comp_ex_room = comp_ex.room.code

        # Unpublish Chemical class & exam versions to test manual moves against Computing's published slots
        assert client.post(f"/timetable/versions/{class_version_ids['CHEMICAL']}/unpublish", headers=off_hdrs["CHEMICAL"]).status_code == 200
        bad_mv = client.post(
            f"/timetable/versions/{class_version_ids['CHEMICAL']}/move",
            headers=off_hdrs["CHEMICAL"],
            json={"session_code": "CH203-L", "occurrence": 0, "day": comp_day, "start_block": comp_blk, "room_code": "NDA-5"},
        )
        assert bad_mv.status_code == 422, bad_mv.text
        mv_detail = bad_mv.json()["detail"]
        assert "external_room_clash" in mv_detail["violation_kinds"]
        assert any("Faculty of Computing" in v["message"] for v in mv_detail["violations"])

        assert client.post(f"/timetable/versions/{exam_version_ids['CHEMICAL']}/unpublish", headers=off_hdrs["CHEMICAL"]).status_code == 200
        bad_ex_mv = client.post(
            f"/timetable/versions/{exam_version_ids['CHEMICAL']}/exams/move",
            headers=off_hdrs["CHEMICAL"],
            json={"exam_code": "EX-CHEMICAL-1", "target_day": comp_ex_day, "target_slot_code": comp_ex_slot, "target_room_code": comp_ex_room},
        )
        assert bad_ex_mv.status_code == 200, bad_ex_mv.text
        ex_body = bad_ex_mv.json()
        assert ex_body["ok"] is False
        assert "external_room_clash" in ex_body["violation_kinds"] or "external_invigilator_clash" in ex_body["violation_kinds"]
        assert any("Faculty of Computing" in v["message"] for v in ex_body["violations"])
    finally:
        _cleanup_test_env(engine, is_pg)


def _seed_saturation_term(
    db: Session,
    *,
    faculty_id: int,
    term_name: str,
    room_code: str,
    teacher_name: str,
    section_code: str,
    course_code: str,
    duration_periods: int,
    campus_room: TTCampusRoom | None = None,
    campus_lecturer=None,
) -> dict:
    from app.modules.timetable.campus import normalize_lecturer_name
    from app.modules.timetable.models import TTCampusLecturer

    term = TTTerm(
        faculty_id=faculty_id,
        name=term_name,
        academic_year="2020",
        semester="II",
        working_days=[1],
        default_settings={"working_days": [1], "band_mode": False, "one_lab_per_half_day": False},
    )
    db.add(term)
    db.flush()
    dept = TTDepartment(faculty_id=faculty_id, code=f"D{term.id}", name=f"Dept {term.id}")
    db.add(dept)
    db.flush()
    db.add_all([
        TTTimeBlock(term_id=term.id, code="P1", start_minute=480, end_minute=540, kind="teaching", sort_order=0),
        TTTimeBlock(term_id=term.id, code="P2", start_minute=540, end_minute=600, kind="teaching", sort_order=1),
    ])
    if campus_room is None:
        campus_room = TTCampusRoom(
            canonical_code=canonical_room_code(room_code),
            code=room_code,
            capacity=60,
            room_type="lecture_hall",
            room_types=["lecture_hall"],
            features=[],
        )
        db.add(campus_room)
        db.flush()
    if campus_lecturer is None:
        campus_lecturer = TTCampusLecturer(
            canonical_name=teacher_name,
            normalized_name=normalize_lecturer_name(teacher_name),
        )
        db.add(campus_lecturer)
        db.flush()

    r = TTRoom(term_id=term.id, code=room_code, capacity=60, room_type="lecture_hall", room_types=["lecture_hall"], campus_room_id=campus_room.id)
    t = TTTeacher(term_id=term.id, name=teacher_name, available_days=[1], campus_lecturer_id=campus_lecturer.id)
    sec = TTSection(term_id=term.id, department_id=dept.id, code=section_code, year=2, enrollment=30, group1_enrollment=15, group2_enrollment=15)
    c = TTCourse(term_id=term.id, code=course_code, name=f"Course {course_code}")
    db.add_all([r, t, sec, c])
    db.flush()
    off = TTOffering(
        term_id=term.id,
        course_id=c.id,
        code=f"{course_code}-L",
        name=f"Course {course_code}",
        session_type="lecture",
        weekly_frequency=1,
        consecutive_periods=duration_periods,
        scope="whole_section",
        min_capacity=30,
        required_room_type="lecture_hall",
    )
    off.sections = [sec]
    off.teachers = [t]
    db.add(off)
    db.flush()
    return {
        "term_id": term.id,
        "room_id": r.id,
        "offering_id": off.id,
        "campus_room": campus_room,
        "campus_lecturer": campus_lecturer,
    }


def test_saturated_shared_room_and_lecturer_infeasible_diagnostics(tmp_path: Path) -> None:
    app, engine, SessionLocal, is_pg, _db_url = _make_test_env(tmp_path)
    try:
        pw = hash_password("Pass!123")
        with SessionLocal() as db:
            f1 = Faculty(code="SAT_F1", name="Faculty of Alpha", short_name="Alpha", is_active=True)
            f2 = Faculty(code="SAT_F2", name="Faculty of Beta", short_name="Beta", is_active=True)
            f3 = Faculty(code="SAT_F3", name="Faculty of Gamma", short_name="Gamma", is_active=True)
            db.add_all([f1, f2, f3])
            db.flush()

            # Scenario A: Shared room saturation (SAT-HALL fully booked by Alpha + Beta)
            a1 = _seed_saturation_term(
                db, faculty_id=f1.id, term_name="Alpha R", room_code="SAT-HALL",
                teacher_name="Alpha Prof", section_code="A-1", course_code="AL101", duration_periods=1,
            )
            a2 = _seed_saturation_term(
                db, faculty_id=f2.id, term_name="Beta R", room_code="SAT HALL",
                teacher_name="Beta Prof", section_code="B-1", course_code="BE101", duration_periods=1,
                campus_room=a1["campus_room"],
            )
            a3 = _seed_saturation_term(
                db, faculty_id=f3.id, term_name="Gamma R", room_code="SATHALL",
                teacher_name="Gamma Prof", section_code="G-1", course_code="GA101", duration_periods=1,
                campus_room=a1["campus_room"],
            )
            v1 = TTVersion(term_id=a1["term_id"], schedule_type="class", version_number=1, status="published", solver_status="OPTIMAL")
            v2 = TTVersion(term_id=a2["term_id"], schedule_type="class", version_number=1, status="published", solver_status="OPTIMAL")
            db.add_all([v1, v2])
            db.flush()
            db.add_all([
                TTPlacedSession(version_id=v1.id, offering_id=a1["offering_id"], occurrence=0, day=1, start_minute=480, end_minute=540, start_period_code="P1", room_id=a1["room_id"]),
                TTPlacedSession(version_id=v2.id, offering_id=a2["offering_id"], occurrence=0, day=1, start_minute=540, end_minute=600, start_period_code="P2", room_id=a2["room_id"]),
            ])

            # Scenario B: Shared lecturer saturation (Shared Sat Lecturer fully booked by Alpha + Beta in separate rooms)
            l1 = _seed_saturation_term(
                db, faculty_id=f1.id, term_name="Alpha L", room_code="L-ROOM-1",
                teacher_name="Shared Sat Lecturer", section_code="AL-1", course_code="SL101", duration_periods=1,
            )
            l2 = _seed_saturation_term(
                db, faculty_id=f2.id, term_name="Beta L", room_code="L-ROOM-2",
                teacher_name="Dr. Shared Sat Lecturer", section_code="BL-1", course_code="SL201", duration_periods=1,
                campus_lecturer=l1["campus_lecturer"],
            )
            l3 = _seed_saturation_term(
                db, faculty_id=f3.id, term_name="Gamma L", room_code="L-ROOM-3",
                teacher_name="Shared Sat Lecturer", section_code="GL-1", course_code="SL301", duration_periods=1,
                campus_lecturer=l1["campus_lecturer"],
            )
            vl1 = TTVersion(term_id=l1["term_id"], schedule_type="class", version_number=1, status="published", solver_status="OPTIMAL")
            vl2 = TTVersion(term_id=l2["term_id"], schedule_type="class", version_number=1, status="published", solver_status="OPTIMAL")
            db.add_all([vl1, vl2])
            db.flush()
            db.add_all([
                TTPlacedSession(version_id=vl1.id, offering_id=l1["offering_id"], occurrence=0, day=1, start_minute=480, end_minute=540, start_period_code="P1", room_id=l1["room_id"]),
                TTPlacedSession(version_id=vl2.id, offering_id=l2["offering_id"], occurrence=0, day=1, start_minute=540, end_minute=600, start_period_code="P2", room_id=l2["room_id"]),
            ])
            db.commit()

            data_room_sat = load_term_import_data(db, a3["term_id"], include_external=True)
            data_lec_sat = load_term_import_data(db, l3["term_id"], include_external=True)

        # Verify shared room saturation -> INFEASIBLE naming room & blocking faculties
        res_room = solve(data_room_sat, SolveOptions(time_limit_seconds=5, random_seed=1))
        assert res_room.status == "INFEASIBLE", res_room
        room_diag_text = "\n".join(res_room.diagnostics)
        print("\n=== VERBATIM ROOM SATURATION DIAGNOSTICS ===\n" + room_diag_text)
        assert "SATHALL" in room_diag_text
        assert "Faculty of Alpha" in room_diag_text
        assert "Faculty of Beta" in room_diag_text

        # Verify shared lecturer saturation -> INFEASIBLE naming lecturer & blocking faculties
        res_lec = solve(data_lec_sat, SolveOptions(time_limit_seconds=5, random_seed=1))
        assert res_lec.status == "INFEASIBLE", res_lec
        lec_diag_text = "\n".join(res_lec.diagnostics)
        print("\n=== VERBATIM LECTURER SATURATION DIAGNOSTICS ===\n" + lec_diag_text)
        assert "Shared Sat Lecturer" in lec_diag_text
        assert "Faculty of Alpha" in lec_diag_text
        assert "Faculty of Beta" in lec_diag_text
    finally:
        _cleanup_test_env(engine, is_pg)
