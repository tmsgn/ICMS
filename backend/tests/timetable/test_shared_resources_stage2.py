"""Stage 2 multi-faculty shared resource tests.

Covers:
1. Migration 0008 -> 0009 -> downgrade 0008 -> upgrade 0009 on SQLite AND PG16,
   verifying exact backfill dedup and zero fuzzy-merging during backfill.
2. canonical_room_code dedup and normalize_lecturer_name title stripping.
3. Similar-lecturer preview/confirm workflow (exact staff_id/name auto-link,
   similar names return candidates, confirm without resolution returns 400,
   confirm with 'link' merges campus_lecturer_id, 'create_new' stays distinct).
4. Cross-faculty blocking: class <-> class, exam <-> exam, and class <-> exam,
   in solvers, validators, feasibility, manual move/swap, naming holding faculty.
5. Feasibility equivalence check WITH external_bookings present.
6. Real 2-thread / 2-connection concurrent publish race test on SQLite AND PG16
   using threading.Barrier(2) asserting EXACTLY ONE 200 and ONE 409.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from io import BytesIO
import os
from pathlib import Path
import threading

from alembic import command
from alembic.config import Config
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import Faculty
import app.core.models  # noqa: F401
from app.core.roles import ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.campus import (
    canonical_room_code,
    find_similar_campus_lecturers,
    normalize_lecturer_name,
)
from app.modules.timetable.engine.ethiopian import (
    ethiopian_weekday,
    format_ethiopian_short,
    gregorian_to_ethiopian,
)
from app.modules.timetable.engine.exam import (
    ExamExternalBooking,
    ExamImportData,
    ExamInvigilator,
    ExamItem,
    ExamPlacement,
    ExamRoom,
    ExamSection,
    ExamSettings,
    ExamSlot,
    solve_exams,
    solve_exams_joint,
    validate_exams,
)
from app.modules.timetable.engine.feasibility import (
    check_candidate_fast,
    compute_feasible_moves,
)
from app.modules.timetable.engine.models import (
    Course,
    ExternalBooking,
    ImportData,
    Placement,
    Room,
    Section,
    Session as EngineSession,
    Settings as EngineSettings,
    Teacher,
    TimeBlock,
)
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import validate
from app.modules.timetable.models import (
    TTCampusLecturer,
    TTCampusRoom,
    TTCourse,
    TTDepartment,
    TTExam,
    TTExamInvigilator,
    TTExamPlacement,
    TTExamSlot,
    TTOffering,
    TTPlacedSession,
    TTRoom,
    TTSection,
    TTTeacher,
    TTTerm,
    TTTimeBlock,
    TTVersion,
)
from tests.core.conftest import SyncASGIClient

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def _alembic_cfg(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _find_ethiopian_weekday(target_weekday: str) -> str:
    """Return a deterministic Ethiopian D/M/YYYY date falling on ``target_weekday``."""
    d = date(2026, 11, 2)  # Monday
    while d.strftime("%A") != target_weekday:
        d = date.fromordinal(d.toordinal() + 1)
    ed = gregorian_to_ethiopian(d)
    assert ethiopian_weekday(ed) == target_weekday
    return format_ethiopian_short(ed)


def _build_class_workbook_bytes(
    *,
    title: str,
    rooms: list[tuple[str, str, int, str, str]],
    teachers: list[tuple[str, str, str, str, str, int | None, int | None]],
    sections: list[tuple[str, str, str, int, int, int, int, str]],
    courses: list[tuple[str, str, int]],
    sessions: list[tuple[str, str, str, str, int, int, str, str, str, str, int, str, str, str]],
    working_days: str = "1,2,3,4,5",
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Settings"
    ws.append(["key", "value"])
    ws.append(["title", title])
    ws.append(["working_days", working_days])
    ws.append(["solver_time_limit_seconds", 15])
    ws.append(["band_mode", "no"])
    ws.append(["one_lab_per_half_day", "no"])

    tb = wb.create_sheet("TimeBlocks")
    tb.append(["code", "start", "end", "kind"])
    tb.append(["P1", "08:00", "09:00", "teaching"])
    tb.append(["P2", "09:00", "10:00", "teaching"])
    tb.append(["P3", "10:00", "11:00", "teaching"])
    tb.append(["P4", "11:00", "12:00", "teaching"])
    tb.append(["LUNCH", "12:00", "13:00", "lunch"])
    tb.append(["P5", "13:00", "14:00", "teaching"])
    tb.append(["P6", "14:00", "15:00", "teaching"])

    tr = wb.create_sheet("Teachers")
    tr.append(["name", "title", "available_days", "available_from", "available_to", "max_minutes_per_day", "max_minutes_per_week"])
    for row in teachers:
        tr.append(list(row))

    rm = wb.create_sheet("Rooms")
    rm.append(["code", "building", "capacity", "room_type", "features"])
    for row in rooms:
        rm.append(list(row))

    sc = wb.create_sheet("Sections")
    sc.append(["code", "program", "department", "year", "enrollment", "group1_enrollment", "group2_enrollment", "home_room"])
    for row in sections:
        sc.append(list(row))

    cs = wb.create_sheet("Courses")
    cs.append(["code", "name", "credits"])
    for row in courses:
        cs.append(list(row))

    ss = wb.create_sheet("Sessions")
    ss.append([
        "code", "course_code", "name", "session_type", "weekly_frequency",
        "consecutive_periods", "scope", "section_codes", "group", "teachers",
        "min_capacity", "required_room_type", "required_features", "pair_key",
    ])
    for row in sessions:
        ss.append(list(row))

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_app_env(db_url: str):
    engine = build_engine(db_url)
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

    with SessionLocal() as db:
        fac_a = Faculty(code="COMPUTING", name="Faculty of Computing", short_name="Computing", is_active=True)
        fac_b = Faculty(code="ENGINEERING", name="Faculty of Engineering", short_name="Engineering", is_active=True)
        db.add_all([fac_a, fac_b])
        db.flush()

        pw = hash_password("TestPass!123")
        u_admin = User(username="s2_admin", password_hash=pw, role=ROLE_ADMIN, faculty_id=None, is_active=True)
        u_a = User(username="s2_off_a", password_hash=pw, role=ROLE_TIMETABLE_OFFICER, faculty_id=fac_a.id, is_active=True)
        u_b = User(username="s2_off_b", password_hash=pw, role=ROLE_TIMETABLE_OFFICER, faculty_id=fac_b.id, is_active=True)
        db.add_all([u_admin, u_a, u_b])
        db.commit()
        ids = {
            "fac_a_id": fac_a.id,
            "fac_b_id": fac_b.id,
            "admin_hdr": {"Authorization": f"Bearer {create_access_token(u_admin)}"},
            "a_hdr": {"Authorization": f"Bearer {create_access_token(u_a)}"},
            "b_hdr": {"Authorization": f"Bearer {create_access_token(u_b)}"},
        }
    return app, engine, SessionLocal, ids


# ------------------------------------------------------------------ 1. migrations


def _verify_migration_0008_to_0009_roundtrip(url: str, *, is_postgres: bool) -> None:
    cfg = _alembic_cfg(url)
    eng = create_engine(url, future=True)
    try:
        if is_postgres:
            with eng.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        command.upgrade(cfg, "0008_multi_faculty")

        now = datetime.now(timezone.utc)
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO faculties (code, name, short_name, is_active, created_at) "
                    "VALUES ('ENG', 'Faculty of Engineering', 'Eng', :a, :c)"
                ),
                {"a": True, "c": now},
            )
            f_comp = int(conn.execute(text("SELECT id FROM faculties WHERE code='COMPUTING'")).scalar_one())
            f_eng = int(conn.execute(text("SELECT id FROM faculties WHERE code='ENG'")).scalar_one())

            conn.execute(
                text(
                    "INSERT INTO tt_terms (faculty_id, name, academic_year, semester, working_days, default_settings, created_by, created_at, updated_at) "
                    "VALUES (:fa, 'Comp 2019-I', '2019', 'I', :wd, :ds, NULL, :c, :c), "
                    "(:fb, 'Eng 2019-I', '2019', 'I', :wd, :ds, NULL, :c, :c)"
                ),
                {"fa": f_comp, "fb": f_eng, "wd": "[1,2,3,4,5]", "ds": "{}", "c": now},
            )
            t_comp = int(conn.execute(text("SELECT id FROM tt_terms WHERE name='Comp 2019-I'")).scalar_one())
            t_eng = int(conn.execute(text("SELECT id FROM tt_terms WHERE name='Eng 2019-I'")).scalar_one())

            # Rooms: NDB-5 and NDB 5 should dedupe to ONE campus room; HALL-1 stays separate
            conn.execute(
                text(
                    "INSERT INTO tt_rooms (term_id, code, display_name, building, capacity, room_type, is_lab, has_projector, features) "
                    "VALUES (:ta, 'NDB-5', 'NDB 5', 'B1', 60, 'lecture', :f, :f, :ft), "
                    "(:tb, 'NDB 5', '', 'B1', 60, 'lecture', :f, :f, :ft), "
                    "(:ta, 'HALL-1', 'Hall 1', 'B2', 120, 'lecture', :f, :f, :ft)"
                ),
                {"ta": t_comp, "tb": t_eng, "f": False, "ft": "[]"},
            )

            # Teachers: exact normalized ("Dr. Beta One" == "Beta One") MUST merge;
            # similar ("Eng Alpha Beta" vs "Eng Alpha B.") MUST NOT auto-merge during backfill!
            conn.execute(
                text(
                    "INSERT INTO tt_teachers (term_id, staff_id, name, title, available_days) "
                    "VALUES (:ta, NULL, 'Dr. Beta One', 'Dr.', :ad), "
                    "(:tb, 'S-BETA', 'Beta One', '', :ad), "
                    "(:ta, NULL, 'Eng Alpha Beta', 'Eng.', :ad), "
                    "(:tb, NULL, 'Eng Alpha B.', 'Eng.', :ad)"
                ),
                {"ta": t_comp, "tb": t_eng, "ad": "[1,2,3,4,5]"},
            )

            # Exam invigilator: exact normalized match merges with Dr. Beta One
            conn.execute(
                text(
                    "INSERT INTO tt_exam_invigilators (term_id, name, available_days) "
                    "VALUES (:ta, 'Prof. Beta One', :ad), (:tb, 'Gamma Invig', :ad)"
                ),
                {"ta": t_comp, "tb": t_eng, "ad": "[]"},
            )

        command.upgrade(cfg, "0009_campus_shared_resources")

        with eng.connect() as conn:
            insp = inspect(conn)
            for tbl in ("tt_campus_rooms", "tt_campus_lecturers", "tt_campus_publish_locks"):
                assert tbl in insp.get_table_names()

            # Check room dedup
            campus_rooms = conn.execute(text("SELECT id, canonical_code FROM tt_campus_rooms ORDER BY canonical_code")).all()
            assert len(campus_rooms) == 2
            assert {r[1] for r in campus_rooms} == {"HALL1", "NDB5"}
            ndb_links = conn.execute(
                text("SELECT campus_room_id FROM tt_rooms WHERE code IN ('NDB-5', 'NDB 5')")
            ).scalars().all()
            assert len(ndb_links) == 2 and ndb_links[0] == ndb_links[1] and ndb_links[0] is not None

            # Check teacher/invigilator backfill:
            # 1) Beta One (Dr. Beta One + Beta One + Prof. Beta One) -> 1 lecturer with staff_id='S-BETA'
            # 2) Eng Alpha Beta -> distinct
            # 3) Eng Alpha B. -> distinct (NEVER fuzzy-merged!)
            # 4) Gamma Invig -> distinct
            lecs = conn.execute(text("SELECT id, normalized_name, staff_id FROM tt_campus_lecturers ORDER BY id")).all()
            assert len(lecs) == 4, lecs
            beta_ids = conn.execute(
                text("SELECT campus_lecturer_id FROM tt_teachers WHERE name IN ('Dr. Beta One', 'Beta One')")
            ).scalars().all()
            assert beta_ids[0] == beta_ids[1]
            inv_beta = conn.execute(
                text("SELECT campus_lecturer_id FROM tt_exam_invigilators WHERE name = 'Prof. Beta One'")
            ).scalar_one()
            assert inv_beta == beta_ids[0]
            alpha_ids = conn.execute(
                text("SELECT campus_lecturer_id FROM tt_teachers WHERE name IN ('Eng Alpha Beta', 'Eng Alpha B.')")
            ).scalars().all()
            assert alpha_ids[0] != alpha_ids[1]

            if not is_postgres:
                fks_rooms = {fk["constrained_columns"][0] for fk in insp.get_foreign_keys("tt_rooms") if fk.get("constrained_columns")}
                assert "campus_room_id" in fks_rooms
                fks_teachers = {fk["constrained_columns"][0] for fk in insp.get_foreign_keys("tt_teachers") if fk.get("constrained_columns")}
                assert "campus_lecturer_id" in fks_teachers
                fks_inv = {fk["constrained_columns"][0] for fk in insp.get_foreign_keys("tt_exam_invigilators") if fk.get("constrained_columns")}
                assert "campus_lecturer_id" in fks_inv

        # Downgrade to 0008 cleanly
        command.downgrade(cfg, "0008_multi_faculty")
        with eng.connect() as conn:
            insp = inspect(conn)
            for tbl in ("tt_campus_rooms", "tt_campus_lecturers", "tt_campus_publish_locks"):
                assert tbl not in insp.get_table_names()
            if not is_postgres:
                fks_rooms = {fk["constrained_columns"][0] for fk in insp.get_foreign_keys("tt_rooms") if fk.get("constrained_columns")}
                assert "campus_room_id" not in fks_rooms

        # Re-upgrade to head cleanly
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM tt_campus_rooms")).scalar_one() == 2
            assert conn.execute(text("SELECT COUNT(*) FROM tt_campus_lecturers")).scalar_one() == 4
    finally:
        eng.dispose()


def test_migration_0008_to_0009_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_s2.db"
    _verify_migration_0008_to_0009_roundtrip(f"sqlite:///{db_file.as_posix()}", is_postgres=False)


def test_migration_0008_to_0009_postgres() -> None:
    base_url = os.environ.get("TEST_DATABASE_URL", "")
    if not base_url.startswith("postgresql"):
        pytest.skip("Set TEST_DATABASE_URL to PostgreSQL 16 to verify PG16 migration round-trip.")
    try:
        _verify_migration_0008_to_0009_roundtrip(base_url, is_postgres=True)
    finally:
        eng = create_engine(base_url, future=True)
        try:
            with eng.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        finally:
            eng.dispose()


# ------------------------------------------------------------------ 2. canonical helpers


def test_canonical_room_and_lecturer_normalization() -> None:
    assert canonical_room_code("NDB-5") == "NDB5"
    assert canonical_room_code("NDB5") == "NDB5"
    assert canonical_room_code("  ndb 5 ") == "NDB5"
    assert canonical_room_code("NDB_5") == "NDB5"

    assert normalize_lecturer_name("Dr. Beta One") == "beta one"
    assert normalize_lecturer_name("Prof. Beta One") == "beta one"
    assert normalize_lecturer_name("Mr. Beta One") == "beta one"
    assert normalize_lecturer_name("Ms. Beta One") == "beta one"
    assert normalize_lecturer_name("Mrs. Beta One") == "beta one"
    assert normalize_lecturer_name("Eng. Alpha Beta") == "alpha beta"
    assert normalize_lecturer_name("Ato Alpha Beta") == "alpha beta"
    assert normalize_lecturer_name("W/ro Alpha Beta") == "alpha beta"
    assert normalize_lecturer_name("W/rt Alpha Beta") == "alpha beta"


# ------------------------------------------------------------------ 3. similar-lecturer confirm step


def test_import_preview_and_confirm_lecturer_resolutions(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'sim.db').as_posix()}"
    app, _engine, SessionLocal, ids = _make_app_env(db_url)
    client = SyncASGIClient(app)

    # Create term A (Computing) and term B (Engineering)
    ta = client.post(
        "/timetable/terms",
        headers=ids["a_hdr"],
        json={"name": "Comp S1", "academic_year": "2019", "semester": "I"},
    )
    assert ta.status_code == 201, ta.text
    term_a_id = ta.json()["id"]

    tb = client.post(
        "/timetable/terms",
        headers=ids["b_hdr"],
        json={"name": "Eng S1", "academic_year": "2019", "semester": "I"},
    )
    assert tb.status_code == 201, tb.text
    term_b_id = tb.json()["id"]

    # Seed Faculty A with rooms + teachers including exact staff_id & exact name candidates
    with SessionLocal() as db:
        alpha = TTCampusLecturer(
            canonical_name="Eng Alpha Beta",
            normalized_name=normalize_lecturer_name("Eng Alpha Beta"),
            title="Eng.",
            staff_id=None,
        )
        beta = TTCampusLecturer(
            canonical_name="Beta One",
            normalized_name=normalize_lecturer_name("Beta One"),
            title="Dr.",
            staff_id="STF-100",
        )
        inst1 = TTCampusLecturer(
            canonical_name="Instructor 1",
            normalized_name=normalize_lecturer_name("Instructor 1"),
            title="",
            staff_id=None,
        )
        db.add_all([alpha, beta, inst1])
        db.flush()
        alpha_id, beta_id, inst1_id = alpha.id, beta.id, inst1.id
        # Attach to term A so faculties list shows "Faculty of Computing"
        db.add_all([
            TTTeacher(term_id=term_a_id, name="Eng Alpha Beta", title="Eng.", campus_lecturer_id=alpha_id, available_days=[1, 2, 3, 4, 5]),
            TTTeacher(term_id=term_a_id, name="Beta One", title="Dr.", staff_id="STF-100", campus_lecturer_id=beta_id, available_days=[1, 2, 3, 4, 5]),
            TTTeacher(term_id=term_a_id, name="Instructor 1", title="", campus_lecturer_id=inst1_id, available_days=[1, 2, 3, 4, 5]),
        ])
        db.commit()

        # Verify direct helper matching behavior
        exact_sid = find_similar_campus_lecturers(db, "Totally Different Name", staff_id="STF-100")
        assert exact_sid["exact_match"] is not None and exact_sid["match_type"] == "exact_staff_id"
        assert exact_sid["exact_match"].id == beta_id

        exact_name = find_similar_campus_lecturers(db, "Dr. Beta One")
        assert exact_name["exact_match"] is not None and exact_name["match_type"] == "exact_name"
        assert exact_name["exact_match"].id == beta_id

    # Faculty B imports workbook containing:
    # - "Dr. Beta One" -> exact normalized match -> auto-linkable (NO candidate prompt!)
    # - "Eng Alpha B." -> similar to "Eng Alpha Beta" -> MUST prompt!
    # - "Instructor 001" -> similar to "Instructor 1" -> MUST prompt!
    # - room "NDB 5" and later Faculty A uses "NDB-5" -> canonical room dedup!
    wb_bytes = _build_class_workbook_bytes(
        title="Eng S1",
        rooms=[("NDB 5", "B1", 60, "lecture", "")],
        teachers=[
            ("Dr. Beta One", "Dr.", "1,2,3,4,5", "", "", None, None),
            ("Eng Alpha B.", "Eng.", "1,2,3,4,5", "", "", None, None),
            ("Instructor 001", "", "1,2,3,4,5", "", "", None, None),
        ],
        sections=[("EN-1A", "Eng", "Engineering", 1, 40, 20, 20, "NDB 5")],
        courses=[("EN101", "Mechanics", 3), ("EN102", "Statics", 3), ("EN103", "Drawing", 3)],
        sessions=[
            ("EN101-L", "EN101", "Mechanics", "lecture", 1, 1, "whole_section", "EN-1A", "", "Dr. Beta One", 40, "lecture", "", ""),
            ("EN102-L", "EN102", "Statics", "lecture", 1, 1, "whole_section", "EN-1A", "", "Eng Alpha B.", 40, "lecture", "", ""),
            ("EN103-L", "EN103", "Drawing", "lecture", 1, 1, "whole_section", "EN-1A", "", "Instructor 001", 40, "lecture", "", ""),
        ],
    )

    prev = client.post(
        f"/timetable/terms/{term_b_id}/import/preview",
        headers=ids["b_hdr"],
        files={"file": ("eng.xlsx", wb_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert prev.status_code == 200, prev.text
    pbody = prev.json()
    assert pbody["ok"] is True, pbody["errors"]
    batch_id = pbody["batch_id"]
    cands = pbody["lecturer_match_candidates"]
    incoming_names = {c["incoming_name"] for c in cands}
    assert incoming_names == {"Eng Alpha B.", "Instructor 001"}
    alpha_entry = next(c for c in cands if c["incoming_name"] == "Eng Alpha B.")
    assert any(
        x["campus_lecturer_id"] == alpha_id and "Faculty of Computing" in x["faculties"]
        for x in alpha_entry["candidates"]
    )

    # Confirm WITHOUT resolutions MUST return 400!
    bad_confirm = client.post(
        f"/timetable/terms/{term_b_id}/import/{batch_id}/confirm",
        headers=ids["b_hdr"],
    )
    assert bad_confirm.status_code == 400
    assert "Eng Alpha B." in bad_confirm.json()["detail"]
    assert "Instructor 001" in bad_confirm.json()["detail"]

    # Confirm with non-existent campus_lecturer_id returns 404
    bad_id = client.post(
        f"/timetable/terms/{term_b_id}/import/{batch_id}/confirm",
        headers=ids["b_hdr"],
        json={
            "lecturer_resolutions": {
                "Eng Alpha B.": {"action": "link", "campus_lecturer_id": 999999},
                "Instructor 001": {"action": "create_new"},
            }
        },
    )
    assert bad_id.status_code == 404

    # Confirm WITH valid resolutions: link Eng Alpha B. -> alpha_id, create_new for Instructor 001
    ok_confirm = client.post(
        f"/timetable/terms/{term_b_id}/import/{batch_id}/confirm",
        headers=ids["b_hdr"],
        json={
            "lecturer_resolutions": {
                "Eng Alpha B.": {"action": "link", "campus_lecturer_id": alpha_id},
                "Instructor 001": {"action": "create_new"},
            }
        },
    )
    assert ok_confirm.status_code == 200, ok_confirm.text

    with SessionLocal() as db:
        tb_beta = db.scalar(select(TTTeacher).where(TTTeacher.term_id == term_b_id, TTTeacher.name == "Dr. Beta One"))
        tb_alpha = db.scalar(select(TTTeacher).where(TTTeacher.term_id == term_b_id, TTTeacher.name == "Eng Alpha B."))
        tb_inst = db.scalar(select(TTTeacher).where(TTTeacher.term_id == term_b_id, TTTeacher.name == "Instructor 001"))
        assert tb_beta is not None and tb_beta.campus_lecturer_id == beta_id
        assert tb_alpha is not None and tb_alpha.campus_lecturer_id == alpha_id
        assert tb_inst is not None and tb_inst.campus_lecturer_id != inst1_id

    # Verify canonical room code dedup when Faculty A adds "NDB-5" via POST /rooms
    r_add = client.post(
        f"/timetable/terms/{term_a_id}/rooms",
        headers=ids["a_hdr"],
        json={"code": "NDB-5", "capacity": 60, "room_type": "lecture", "building": "B1"},
    )
    assert r_add.status_code == 200, r_add.text
    with SessionLocal() as db:
        rooms = list(db.scalars(select(TTRoom).where(TTRoom.term_id.in_([term_a_id, term_b_id]))))
        assert len(rooms) == 2
        assert rooms[0].campus_room_id == rooms[1].campus_room_id
        assert db.scalar(select(TTCampusRoom.canonical_code).where(TTCampusRoom.id == rooms[0].campus_room_id)) == "NDB5"


# ------------------------------------------------------------------ 4. cross-faculty engine + API blocking


def _seed_minimal_class_term(
    db: Session,
    *,
    faculty_id: int,
    term_name: str,
    academic_year: str,
    semester: str,
    room_code: str,
    teacher_name: str,
    section_code: str,
    course_code: str,
    working_days: list[int] | None = None,
    campus_room: TTCampusRoom | None = None,
    campus_lecturer: TTCampusLecturer | None = None,
    second_room_code: str | None = None,
) -> dict[str, int]:
    term = TTTerm(
        faculty_id=faculty_id,
        name=term_name,
        academic_year=academic_year,
        semester=semester,
        working_days=working_days or [1, 2],
        default_settings={"working_days": working_days or [1, 2], "band_mode": False, "one_lab_per_half_day": False},
    )
    db.add(term)
    db.flush()
    dept = TTDepartment(faculty_id=faculty_id, code=f"D{term.id}", name=f"Dept {term.id}")
    db.add(dept)
    db.flush()
    tb1 = TTTimeBlock(term_id=term.id, code="P1", start_minute=480, end_minute=540, kind="teaching", sort_order=0)
    tb2 = TTTimeBlock(term_id=term.id, code="P2", start_minute=540, end_minute=600, kind="teaching", sort_order=1)
    tb3 = TTTimeBlock(term_id=term.id, code="P3", start_minute=600, end_minute=660, kind="teaching", sort_order=2)
    db.add_all([tb1, tb2, tb3])

    if campus_room is None:
        campus_room = TTCampusRoom(
            canonical_code=canonical_room_code(room_code),
            code=room_code,
            capacity=60,
            room_type="lecture",
            features=[],
        )
        db.add(campus_room)
        db.flush()
    r1 = TTRoom(term_id=term.id, code=room_code, capacity=60, room_type="lecture", campus_room_id=campus_room.id)
    db.add(r1)
    r2_id = None
    if second_room_code:
        cr2 = TTCampusRoom(canonical_code=canonical_room_code(second_room_code), code=second_room_code, capacity=60, room_type="lecture", features=[])
        db.add(cr2)
        db.flush()
        r2 = TTRoom(term_id=term.id, code=second_room_code, capacity=60, room_type="lecture", campus_room_id=cr2.id)
        db.add(r2)
        db.flush()
        r2_id = r2.id

    if campus_lecturer is None:
        campus_lecturer = TTCampusLecturer(
            canonical_name=teacher_name,
            normalized_name=normalize_lecturer_name(teacher_name),
        )
        db.add(campus_lecturer)
        db.flush()
    teacher = TTTeacher(
        term_id=term.id,
        name=teacher_name,
        available_days=working_days or [1, 2],
        campus_lecturer_id=campus_lecturer.id,
    )
    sec = TTSection(term_id=term.id, department_id=dept.id, code=section_code, year=1, enrollment=30, group1_enrollment=15, group2_enrollment=15)
    course = TTCourse(term_id=term.id, code=course_code, name=f"Course {course_code}")
    db.add_all([teacher, sec, course])
    db.flush()

    off = TTOffering(
        term_id=term.id,
        course_id=course.id,
        code=f"{course_code}-L",
        name=f"Course {course_code} Lecture",
        session_type="lecture",
        weekly_frequency=1,
        consecutive_periods=2,
        scope="whole_section",
        min_capacity=30,
        required_room_type="lecture",
    )
    off.sections = [sec]
    off.teachers = [teacher]
    db.add(off)
    db.flush()
    return {
        "term_id": term.id,
        "room_id": r1.id,
        "room2_id": r2_id or 0,
        "campus_room_id": campus_room.id,
        "campus_lecturer_id": campus_lecturer.id,
        "offering_id": off.id,
        "section_id": sec.id,
        "teacher_id": teacher.id,
    }


def test_cross_faculty_class_to_class_solver_validator_feasibility_move(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'c2c.db').as_posix()}"
    app, _engine, SessionLocal, ids = _make_app_env(db_url)
    client = SyncASGIClient(app)

    with SessionLocal() as db:
        a = _seed_minimal_class_term(
            db, faculty_id=ids["fac_a_id"], term_name="A 2019-I", academic_year="2019", semester="I",
            room_code="NDB-5", teacher_name="Shared Lec", section_code="CS-1A", course_code="CS101",
            working_days=[1],
        )
        cr = db.get(TTCampusRoom, a["campus_room_id"])
        cl = db.get(TTCampusLecturer, a["campus_lecturer_id"])
        b = _seed_minimal_class_term(
            db, faculty_id=ids["fac_b_id"], term_name="B 2019-I", academic_year="2019", semester="I",
            room_code="NDB 5", teacher_name="Dr. Shared Lec", section_code="EN-1A", course_code="EN101",
            working_days=[1, 2], campus_room=cr, campus_lecturer=cl,
        )
        # Faculty A version placed on Monday 08:00-10:00 in NDB-5
        va = TTVersion(term_id=a["term_id"], schedule_type="class", version_number=1, status="draft", solver_status="OPTIMAL")
        db.add(va)
        db.flush()
        db.add(TTPlacedSession(version_id=va.id, offering_id=a["offering_id"], occurrence=0, day=1, start_minute=480, end_minute=600, start_period_code="P1", room_id=a["room_id"]))

        # Faculty B version currently on Tuesday 08:00-10:00 in NDB 5 (non-clashing)
        vb = TTVersion(term_id=b["term_id"], schedule_type="class", version_number=1, status="draft", solver_status="OPTIMAL")
        db.add(vb)
        db.flush()
        db.add(TTPlacedSession(version_id=vb.id, offering_id=b["offering_id"], occurrence=0, day=2, start_minute=480, end_minute=600, start_period_code="P1", room_id=b["room_id"]))
        db.commit()
        va_id, vb_id, term_b_id = va.id, vb.id, b["term_id"]

    # Publish Faculty A
    pub_a = client.post(f"/timetable/versions/{va_id}/publish", headers=ids["a_hdr"])
    assert pub_a.status_code == 200, pub_a.text

    # Faculty B manual move into Monday P1 (08:00-10:00) MUST fail with 422 naming Faculty of Computing
    mv = client.post(
        f"/timetable/versions/{vb_id}/move",
        headers=ids["b_hdr"],
        json={"session_code": "EN101-L", "occurrence": 0, "day": 1, "start_block": "P1", "room_code": "NDB 5"},
    )
    assert mv.status_code == 422, mv.text
    detail = mv.json()["detail"]
    assert "external_room_clash" in detail["violation_kinds"]
    assert "external_teacher_clash" in detail["violation_kinds"]
    assert any("Faculty of Computing" in v["message"] for v in detail["violations"])

    # Faculty B feasible-moves MUST mark Monday P1 as invalid naming Faculty of Computing
    feas = client.get(
        f"/timetable/versions/{vb_id}/sessions/EN101-L:0/feasible-moves",
        headers=ids["b_hdr"],
    )
    assert feas.status_code == 200, feas.text
    mon_p1 = next(s for s in feas.json()["slots"] if s["day"] == 1 and s["start_block"] == "P1")
    assert mon_p1["valid"] is False
    assert any("Faculty of Computing" in r["message"] for r in mon_p1["blocking_reasons"])

    # Faculty B solver MUST avoid Monday 08:00-10:00 and produce 0 violations
    from app.modules.timetable.repository import load_term_import_data

    with SessionLocal() as db:
        data_b = load_term_import_data(db, term_b_id, include_external=True)
    res = solve(data_b, SolveOptions(time_limit_seconds=5, random_seed=1))
    assert res.status in {"OPTIMAL", "FEASIBLE"}
    rep = validate(data_b, res.placements)
    assert rep.ok, rep.violations
    # Must NOT overlap Monday [480, 600)
    assert all(not (p.day == 1 and p.start < 600 and 480 < p.end) for p in res.placements)


def test_cross_faculty_exam_and_class_exam_blocking(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'xmode.db').as_posix()}"
    app, _engine, SessionLocal, ids = _make_app_env(db_url)
    client = SyncASGIClient(app)
    monday_eth = _find_ethiopian_weekday("Monday")

    with SessionLocal() as db:
        # Faculty A has a class on Monday 08:00-10:00 in NDB-5 with Shared Lec
        a = _seed_minimal_class_term(
            db, faculty_id=ids["fac_a_id"], term_name="A 2019-I", academic_year="2019", semester="I",
            room_code="NDB-5", teacher_name="Shared Lec", section_code="CS-1A", course_code="CS101",
            working_days=[1],
        )
        cr = db.get(TTCampusRoom, a["campus_room_id"])
        cl = db.get(TTCampusLecturer, a["campus_lecturer_id"])
        va = TTVersion(term_id=a["term_id"], schedule_type="class", version_number=1, status="draft", solver_status="OPTIMAL")
        db.add(va)
        db.flush()
        db.add(TTPlacedSession(version_id=va.id, offering_id=a["offering_id"], occurrence=0, day=1, start_minute=480, end_minute=600, start_period_code="P1", room_id=a["room_id"]))

        # Faculty B has an exam term in same (2019, I) sharing NDB 5 and Shared Lec
        b = _seed_minimal_class_term(
            db, faculty_id=ids["fac_b_id"], term_name="B 2019-I", academic_year="2019", semester="I",
            room_code="NDB 5", teacher_name="Shared Lec", section_code="EN-1A", course_code="EN101",
            working_days=[1, 2], campus_room=cr, campus_lecturer=cl,
        )
        tb_term = db.get(TTTerm, b["term_id"])
        assert tb_term is not None
        tb_term.default_settings = {**(tb_term.default_settings or {}), "exam_days": [monday_eth], "exam_duration_minutes": 90}
        slot_am = TTExamSlot(term_id=b["term_id"], code="AM", label="Morning (2:30-4:00 EC)", sort_order=0, start_minute=510, duration_minutes=90)
        slot_pm = TTExamSlot(term_id=b["term_id"], code="PM", label="Afternoon (8:00-9:30 EC)", sort_order=1, start_minute=840, duration_minutes=90)
        inv = TTExamInvigilator(term_id=b["term_id"], name="Dr. Shared Lec", available_days=[], campus_lecturer_id=cl.id)
        ex = TTExam(term_id=b["term_id"], code="EX-EN101", course_code="EN101", course_name="Mechanics", min_capacity=30)
        db.add_all([slot_am, slot_pm, inv, ex])
        db.flush()
        ex.sections = [db.get(TTSection, b["section_id"])]
        ex.invigilators = [inv]
        db.flush()
        vb_ex = TTVersion(term_id=b["term_id"], schedule_type="exam", version_number=1, status="draft", solver_status="OPTIMAL")
        db.add(vb_ex)
        db.flush()
        db.add(TTExamPlacement(version_id=vb_ex.id, exam_id=ex.id, day_label=monday_eth, slot_id=slot_pm.id, room_id=b["room_id"]))
        db.commit()
        va_id, vb_ex_id, term_b_id, term_a_id = va.id, vb_ex.id, b["term_id"], a["term_id"]

    # 1) Faculty A publishes class -> blocks Faculty B's AM exam (08:30-10:00 overlaps 08:00-10:00)
    assert client.post(f"/timetable/versions/{va_id}/publish", headers=ids["a_hdr"]).status_code == 200

    # Moving Faculty B's exam into AM MUST be rejected naming Faculty of Computing
    bad_ex_mv = client.post(
        f"/timetable/versions/{vb_ex_id}/exams/move",
        headers=ids["b_hdr"],
        json={"exam_code": "EX-EN101", "target_day": monday_eth, "target_slot_code": "AM", "target_room_code": "NDB 5"},
    )
    assert bad_ex_mv.status_code == 200
    body = bad_ex_mv.json()
    assert body["ok"] is False
    assert "external_room_clash" in body["violation_kinds"]
    assert "external_invigilator_clash" in body["violation_kinds"]
    assert any("Faculty of Computing" in v["message"] for v in body["violations"])

    # Exam solver (both two-stage AND joint fallback!) MUST avoid AM and pick PM with 0 violations
    from app.modules.timetable.repository import load_term_exam_data

    with SessionLocal() as db:
        ex_data_b = load_term_exam_data(db, term_b_id, include_external=True)
    res_two = solve_exams(ex_data_b, time_limit_seconds=5, random_seed=1)
    assert res_two.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}
    assert validate_exams(ex_data_b, res_two.placements).ok
    assert res_two.placements[0].slot_code == "PM"

    res_joint = solve_exams_joint(ex_data_b, time_limit_seconds=5, random_seed=1)
    assert res_joint.status in {"OPTIMAL", "FEASIBLE"}
    assert validate_exams(ex_data_b, res_joint.placements).ok
    assert res_joint.placements[0].slot_code == "PM"

    # 2) Reverse direction: unpublish A's class, publish B's PM exam (14:00-15:30), verify class validator detects it!
    assert client.post(f"/timetable/versions/{va_id}/unpublish", headers=ids["a_hdr"]).status_code == 200
    assert client.post(f"/timetable/versions/{vb_ex_id}/publish", headers=ids["b_hdr"]).status_code == 200

    from app.modules.timetable.repository import load_term_import_data

    with SessionLocal() as db:
        class_data_a = load_term_import_data(db, term_a_id, include_external=True)
    rep_a = validate(
        class_data_a,
        (Placement(session_code="CS101-L", occurrence=0, day=1, start=840, end=960, room_code="NDB-5"),),
    )
    assert any(v.kind == "external_room_clash" and "Faculty of Engineering" in v.message for v in rep_a.violations)
    assert any(v.kind == "external_teacher_clash" and "Faculty of Engineering" in v.message for v in rep_a.violations)


def test_exam_to_exam_cross_faculty_conflict() -> None:
    d_mon = _find_ethiopian_weekday("Monday")
    slots = (
        ExamSlot(code="AM", label="Morning (2:30-4:00 EC)", order=0, row=2, start_minute=510, duration_minutes=90),
        ExamSlot(code="PM", label="Afternoon (8:00-9:30 EC)", order=1, row=3, start_minute=840, duration_minutes=90),
    )
    data = ExamImportData(
        settings=ExamSettings(title="Test", exam_days=(d_mon,), exam_duration_minutes=90),
        slots=slots,
        rooms={"ndb-5": ExamRoom(code="NDB-5", building="B1", capacity=60, row=2)},
        sections={"cs-1a": ExamSection(code="CS-1A", program="CS", year=1, enrollment=30, display_name="CS-1A", row=2)},
        invigilators={"inv 1": ExamInvigilator(name="Inv 1", available_days=(), row=2)},
        exams=(ExamItem(code="EX1", course_code="CS1", course_name="C1", section_codes=("CS-1A",), common_group="", invigilators=("Inv 1",), min_capacity=30, row=2),),
        external_bookings=(
            ExamExternalBooking(
                resource_kind="room",
                resource_key="NDB-5",
                day=d_mon,
                start_minute=510,
                end_minute=600,
                slot_code="AM",
                holder_faculty="Faculty of Computing",
                schedule_type="exam",
            ),
        ),
    )
    bad = validate_exams(data, (ExamPlacement(exam_code="EX1", day=d_mon, slot_code="AM", room_code="NDB-5"),))
    assert any(v.kind == "external_room_clash" and "Faculty of Computing" in v.message for v in bad.violations)
    res = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}
    assert res.placements[0].slot_code == "PM"
    assert validate_exams(data, res.placements).ok


# ------------------------------------------------------------------ 5. feasibility equivalence WITH external_bookings


def test_feasibility_equivalence_with_external_bookings() -> None:
    blocks = (
        TimeBlock(code="P1", start=480, end=540, kind="teaching", row=2),
        TimeBlock(code="P2", start=540, end=600, kind="teaching", row=3),
        TimeBlock(code="LUNCH", start=600, end=660, kind="lunch", row=4),
        TimeBlock(code="P3", start=660, end=720, kind="teaching", row=5),
    )
    teachers = {
        "t1": Teacher(name="T1", title="", available_days=(1, 2), available_from=None, available_to=None, max_minutes_per_day=None, max_minutes_per_week=None, row=2),
        "t2": Teacher(name="T2", title="", available_days=(1, 2), available_from=None, available_to=None, max_minutes_per_day=None, max_minutes_per_week=None, row=3),
    }
    rooms = {
        "r1": Room(code="R1", building="B1", capacity=50, room_type="lecture", features=(), row=2),
        "r2": Room(code="R2", building="B1", capacity=50, room_type="lecture", features=(), row=3),
    }
    sections = {
        "s1": Section(code="S1", program="P", department="D", year=1, enrollment=30, group1_enrollment=15, group2_enrollment=15, row=2),
    }
    courses = {
        "c1": Course(code="C1", name="Course 1", credits=3, row=2),
        "c2": Course(code="C2", name="Course 2", credits=3, row=3),
    }
    sessions = (
        EngineSession(code="S1-C1", course_code="C1", name="C1", session_type="lecture", weekly_frequency=1, consecutive_periods=1, scope="whole_section", section_codes=("S1",), group=None, teachers=("T1",), min_capacity=30, required_room_type="lecture", required_features=(), row=2),
        EngineSession(code="S1-C2", course_code="C2", name="C2", session_type="lecture", weekly_frequency=1, consecutive_periods=1, scope="whole_section", section_codes=("S1",), group=None, teachers=("T2",), min_capacity=30, required_room_type="lecture", required_features=(), row=3),
    )
    ext = (
        ExternalBooking(resource_kind="room", resource_key="R1", day=1, start=480, end=540, holder_faculty="Faculty of Computing", schedule_type="class"),
        ExternalBooking(resource_kind="teacher", resource_key="T1", day=2, start=540, end=600, holder_faculty="Faculty of Computing", schedule_type="exam"),
    )
    data = ImportData(
        settings=EngineSettings(title="Equiv", working_days=(1, 2), one_lab_per_half_day=False),
        time_blocks=blocks,
        teachers=teachers,
        rooms=rooms,
        sections=sections,
        courses=courses,
        sessions=sessions,
        external_bookings=ext,
    )
    placements = (
        Placement(session_code="S1-C1", occurrence=0, day=1, start=540, end=600, room_code="R1"),
        Placement(session_code="S1-C2", occurrence=0, day=2, start=480, end=540, room_code="R2"),
    )
    assert validate(data, placements).ok

    feas = compute_feasible_moves(data, placements, session_code="S1-C1", occurrence=0, include_swaps=True)
    feas_map = {(s.day, s.start_block): s for s in feas.slots}

    for day in (1, 2):
        for blk in (b for b in blocks if b.kind == "teaching"):
            slot_valid_rooms: set[str] = set()
            for r_code in ("R1", "R2"):
                moved = (
                    Placement(session_code="S1-C1", occurrence=0, day=day, start=blk.start, end=blk.start + 60, room_code=r_code),
                    placements[1],
                )
                ref_ok = validate(data, moved).ok
                fast_ok, _reasons = check_candidate_fast(
                    data, placements, session_code="S1-C1", occurrence=0, day=day, start_block=blk.code, room_code=r_code
                )
                assert fast_ok == ref_ok, f"Mismatch at day={day} blk={blk.code} room={r_code}: fast={fast_ok} ref={ref_ok}"
                if ref_ok:
                    slot_valid_rooms.add(r_code)
            sf = feas_map[(day, blk.code)]
            assert sf.valid == bool(slot_valid_rooms)
            assert {vr.room_code for vr in sf.valid_rooms} == slot_valid_rooms


# ------------------------------------------------------------------ 6. concurrent publish race test


def _run_concurrent_publish_race(db_url: str) -> None:
    app, engine, SessionLocal, ids = _make_app_env(db_url)
    try:
        with SessionLocal() as db:
            a = _seed_minimal_class_term(
                db, faculty_id=ids["fac_a_id"], term_name="Race A", academic_year="2019", semester="I",
                room_code="NDB-5", teacher_name="Race Lec", section_code="CS-1A", course_code="CS101",
                working_days=[1],
            )
            cr = db.get(TTCampusRoom, a["campus_room_id"])
            cl = db.get(TTCampusLecturer, a["campus_lecturer_id"])
            b = _seed_minimal_class_term(
                db, faculty_id=ids["fac_b_id"], term_name="Race B", academic_year="2019", semester="I",
                room_code="NDB 5", teacher_name="Dr. Race Lec", section_code="EN-1A", course_code="EN101",
                working_days=[1], campus_room=cr, campus_lecturer=cl,
            )
            va = TTVersion(term_id=a["term_id"], schedule_type="class", version_number=1, status="draft", solver_status="OPTIMAL")
            vb = TTVersion(term_id=b["term_id"], schedule_type="class", version_number=1, status="draft", solver_status="OPTIMAL")
            db.add_all([va, vb])
            db.flush()
            # Both claim Monday 08:00-10:00 in the SAME canonical campus room!
            db.add(TTPlacedSession(version_id=va.id, offering_id=a["offering_id"], occurrence=0, day=1, start_minute=480, end_minute=600, start_period_code="P1", room_id=a["room_id"]))
            db.add(TTPlacedSession(version_id=vb.id, offering_id=b["offering_id"], occurrence=0, day=1, start_minute=480, end_minute=600, start_period_code="P1", room_id=b["room_id"]))
            db.commit()
            va_id, vb_id = va.id, vb.id

        barrier = threading.Barrier(2)
        results: dict[str, tuple[int, object]] = {}

        def _worker(label: str, version_id: int, hdr: dict[str, str]) -> None:
            client = SyncASGIClient(app)
            barrier.wait(timeout=10)
            resp = client.post(f"/timetable/versions/{version_id}/publish", headers=hdr)
            results[label] = (resp.status_code, resp.json())

        t1 = threading.Thread(target=_worker, args=("Faculty of Computing", va_id, ids["a_hdr"]))
        t2 = threading.Thread(target=_worker, args=("Faculty of Engineering", vb_id, ids["b_hdr"]))
        t1.start()
        t2.start()
        t1.join(timeout=20)
        t2.join(timeout=20)

        assert len(results) == 2
        statuses = sorted(code for code, _body in results.values())
        assert statuses == [200, 409], results

        winner_name = next(name for name, (code, _body) in results.items() if code == 200)
        loser_body = next(body for _name, (code, body) in results.items() if code == 409)
        assert isinstance(loser_body, dict)
        violations = loser_body["detail"]["violations"]
        assert any(winner_name in v["message"] for v in violations), loser_body

        # Confirm DB state has EXACTLY 1 published version across both faculties
        with SessionLocal() as db:
            pub_count = db.execute(
                text("SELECT COUNT(*) FROM tt_versions WHERE status = 'published'")
            ).scalar_one()
            assert int(pub_count) == 1
    finally:
        engine.dispose()


def test_concurrent_publish_race_sqlite(tmp_path: Path) -> None:
    _run_concurrent_publish_race(f"sqlite:///{(tmp_path / 'race.db').as_posix()}")


def test_concurrent_publish_race_postgres() -> None:
    pg_url = os.environ.get("TEST_DATABASE_URL", "")
    if not pg_url.startswith("postgresql"):
        pytest.skip("Set TEST_DATABASE_URL to PostgreSQL 16 to run PG16 concurrent publish race test.")
    eng = create_engine(pg_url, future=True)
    try:
        with eng.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        _run_concurrent_publish_race(pg_url)
    finally:
        with eng.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        eng.dispose()


# ------------------------------------------------------------------ 7. review regressions


def test_exam_solver_infeasible_diagnostic_names_holder_faculty() -> None:
    d_mon = _find_ethiopian_weekday("Monday")
    slots = (
        ExamSlot(code="AM", label="Morning (2:30-4:00 EC)", order=0, row=2, start_minute=510, duration_minutes=90),
    )
    data = ExamImportData(
        settings=ExamSettings(title="Blocked", exam_days=(d_mon,), exam_duration_minutes=90),
        slots=slots,
        rooms={"ndb-5": ExamRoom(code="NDB-5", building="B1", capacity=60, row=2)},
        sections={"cs-1a": ExamSection(code="CS-1A", program="CS", year=1, enrollment=30, display_name="CS-1A", row=2)},
        invigilators={"inv 1": ExamInvigilator(name="Inv 1", available_days=(), row=2)},
        exams=(ExamItem(code="EX1", course_code="CS1", course_name="Course 1", section_codes=("CS-1A",), common_group="", invigilators=("Inv 1",), min_capacity=30, row=2),),
        external_bookings=(
            ExamExternalBooking(
                resource_kind="room",
                resource_key="NDB-5",
                day=d_mon,
                start_minute=510,
                end_minute=600,
                slot_code="AM",
                holder_faculty="Faculty of Computing",
                schedule_type="exam",
            ),
        ),
    )
    res_two = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert res_two.status == "INFEASIBLE"
    assert any("Faculty of Computing" in d for d in res_two.diagnostics), res_two.diagnostics

    res_joint = solve_exams_joint(data, time_limit_seconds=5, random_seed=1)
    assert res_joint.status == "INFEASIBLE"
    assert any("Faculty of Computing" in d for d in res_joint.diagnostics), res_joint.diagnostics


def test_publish_audit_atomic_and_violation_rollback(tmp_path: Path) -> None:
    from app.core.audit import AuditLog
    from app.modules.timetable.models import TTCampusPublishLock, TTViolation
    from app.modules.timetable.repository import publish_version

    db_url = f"sqlite:///{(tmp_path / 'audit_atom.db').as_posix()}"
    app, engine, SessionLocal, ids = _make_app_env(db_url)
    try:
        with SessionLocal() as db:
            a = _seed_minimal_class_term(
                db, faculty_id=ids["fac_a_id"], term_name="Atom A", academic_year="2020", semester="I",
                room_code="NDB-9", teacher_name="Atom Lec", section_code="CS-9A", course_code="CS901",
                working_days=[1],
            )
            v_bad = TTVersion(term_id=a["term_id"], schedule_type="class", version_number=1, status="draft", solver_status="FEASIBLE")
            v_ok = TTVersion(term_id=a["term_id"], schedule_type="class", version_number=2, status="draft", solver_status="OPTIMAL")
            db.add_all([v_bad, v_ok])
            db.flush()
            db.add(TTViolation(version_id=v_bad.id, kind="room_clash", message="Pre-existing clash"))
            db.add(TTPlacedSession(version_id=v_ok.id, offering_id=a["offering_id"], occurrence=0, day=1, start_minute=480, end_minute=600, start_period_code="P1", room_id=a["room_id"]))
            db.commit()
            v_bad_id, v_ok_id = v_bad.id, v_ok.id

        # 1) violation_count > 0 MUST roll back cleanly (no lingering lock row left open)
        with SessionLocal() as db:
            with pytest.raises(ValueError, match="violation"):
                publish_version(db, v_bad_id, actor_id=1, record_audit=True)
            assert db.scalar(select(TTCampusPublishLock)) is None
            assert db.scalar(select(AuditLog).where(AuditLog.action == "timetable_publish", AuditLog.entity_id == v_bad_id)) is None

        # 2) Valid publish writes EXACTLY ONE timetable_publish audit row atomically via endpoint
        client = SyncASGIClient(app)
        resp = client.post(f"/timetable/versions/{v_ok_id}/publish", headers=ids["a_hdr"])
        assert resp.status_code == 200, resp.text
        with SessionLocal() as db:
            audits = list(
                db.scalars(
                    select(AuditLog).where(
                        AuditLog.action == "timetable_publish",
                        AuditLog.entity_id == v_ok_id,
                    )
                )
            )
            assert len(audits) == 1
    finally:
        engine.dispose()


def test_import_confirm_rechecks_lecturer_candidates_toctou(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'toctou.db').as_posix()}"
    app, engine, SessionLocal, ids = _make_app_env(db_url)
    try:
        client = SyncASGIClient(app)
        ta = client.post(
            "/timetable/terms",
            headers=ids["a_hdr"],
            json={"name": "Comp TOCTOU", "academic_year": "2020", "semester": "I"},
        )
        tb = client.post(
            "/timetable/terms",
            headers=ids["b_hdr"],
            json={"name": "Eng TOCTOU", "academic_year": "2020", "semester": "I"},
        )
        assert ta.status_code == 201 and tb.status_code == 201
        term_a_id, term_b_id = ta.json()["id"], tb.json()["id"]

        wb_bytes = _build_class_workbook_bytes(
            title="Eng TOCTOU",
            rooms=[("HALL-9", "B1", 60, "lecture", "")],
            teachers=[("Eng Gamma B.", "Eng.", "1,2,3,4,5", "", "", None, None)],
            sections=[("EN-9A", "Eng", "Engineering", 1, 40, 20, 20, "HALL-9")],
            courses=[("EN901", "Thermodynamics", 3)],
            sessions=[
                ("EN901-L", "EN901", "Thermodynamics", "lecture", 1, 1, "whole_section", "EN-9A", "", "Eng Gamma B.", 40, "lecture", "", ""),
            ],
        )

        # Step 1: preview while NO similar lecturer exists yet -> empty candidates
        prev = client.post(
            f"/timetable/terms/{term_b_id}/import/preview",
            headers=ids["b_hdr"],
            files={"file": ("eng.xlsx", wb_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert prev.status_code == 200, prev.text
        batch_id = prev.json()["batch_id"]
        assert prev.json()["lecturer_match_candidates"] == []

        # Step 2: Faculty A adds a similar lecturer BETWEEN Faculty B's preview and confirm
        with SessionLocal() as db:
            lec = TTCampusLecturer(
                canonical_name="Eng Gamma Beta",
                normalized_name=normalize_lecturer_name("Eng Gamma Beta"),
                title="Eng.",
            )
            db.add(lec)
            db.flush()
            db.add(TTTeacher(term_id=term_a_id, name="Eng Gamma Beta", title="Eng.", campus_lecturer_id=lec.id, available_days=[1, 2, 3, 4, 5]))
            db.commit()
            lec_id = lec.id

        # Step 3: Confirm WITHOUT resolution MUST return 400 naming "Eng Gamma B."!
        bad = client.post(
            f"/timetable/terms/{term_b_id}/import/{batch_id}/confirm",
            headers=ids["b_hdr"],
        )
        assert bad.status_code == 400, bad.text
        assert "Eng Gamma B." in bad.json()["detail"]

        # Step 4: Confirm WITH explicit resolution succeeds and links properly
        ok = client.post(
            f"/timetable/terms/{term_b_id}/import/{batch_id}/confirm",
            headers=ids["b_hdr"],
            json={"lecturer_resolutions": {"Eng Gamma B.": {"action": "link", "campus_lecturer_id": lec_id}}},
        )
        assert ok.status_code == 200, ok.text
    finally:
        engine.dispose()


def test_find_similar_campus_lecturers_caps_at_top_3(tmp_path: Path):
    """When 5+ similar campus lecturers exist, return at most the 3 best matches sorted by score."""
    eng = create_engine(f"sqlite:///{(tmp_path / 'cap3.db').as_posix()}")
    Base.metadata.create_all(bind=eng)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    try:
        with Local() as db:
            for name in [
                "Instructor 001",
                "Instructor 002",
                "Instructor 003",
                "Instructor 004",
                "Instructor 005",
            ]:
                db.add(
                    TTCampusLecturer(
                        canonical_name=name,
                        normalized_name=normalize_lecturer_name(name),
                        title="Lecturer",
                    )
                )
            db.commit()

            res = find_similar_campus_lecturers(db, "Instructor 1")
            assert res["exact_match"] is None
            cands = res["candidates"]
            assert len(cands) == 3
            assert cands[0]["canonical_name"] == "Instructor 001"
            assert cands[0]["score"] >= cands[1]["score"] >= cands[2]["score"]
    finally:
        eng.dispose()


def test_nda_5_vs_nda_dash_5_links_blocks_and_blocks_publish_class_and_exam(tmp_path: Path) -> None:
    """'NDA 5' (Faculty A) and 'NDA-5' (Faculty B) link to TTCampusRoom 'NDA5', block moves/solver,
    and block overlapping publish with HTTP 409 naming Faculty A for BOTH class<->class and class<->exam."""
    from app.modules.timetable.campus import get_or_create_campus_room
    from app.modules.timetable.repository import load_term_exam_data, load_term_import_data

    db_url = f"sqlite:///{(tmp_path / 'nda5.db').as_posix()}"
    app, engine, SessionLocal, ids = _make_app_env(db_url)
    monday_eth = _find_ethiopian_weekday("Monday")
    try:
        client = SyncASGIClient(app)

        # 1. Verify 'NDA 5' and 'NDA-5' link to the exact same TTCampusRoom (canonical_code == 'NDA5')
        with SessionLocal() as db:
            cr_a = get_or_create_campus_room(db, code="NDA 5", capacity=60, room_type="lecture")
            cr_b = get_or_create_campus_room(db, code="NDA-5", capacity=60, room_type="lecture")
            assert cr_a.id == cr_b.id
            assert cr_a.canonical_code == "NDA5"
            assert canonical_room_code("NDA 5") == "NDA5"
            assert canonical_room_code("NDA-5") == "NDA5"

            # Faculty A class term with room "NDA 5" (distinct teacher so ONLY room triggers conflict!)
            a = _seed_minimal_class_term(
                db,
                faculty_id=ids["fac_a_id"],
                term_name="Comp NDA",
                academic_year="2019",
                semester="Semester I",
                room_code="NDA 5",
                teacher_name="Teacher Only A",
                section_code="CS-1A",
                course_code="CS101",
                working_days=[1],
                campus_room=cr_a,
            )
            # Faculty B class+exam term with room "NDA-5" (distinct teacher/invigilator!)
            b = _seed_minimal_class_term(
                db,
                faculty_id=ids["fac_b_id"],
                term_name="Civil NDA",
                academic_year="2019",
                semester="Semester I",
                room_code="NDA-5",
                teacher_name="Teacher Only B",
                section_code="CE-1A",
                course_code="CE101",
                working_days=[1, 2],
                campus_room=cr_b,
            )
            tb_term = db.get(TTTerm, b["term_id"])
            assert tb_term is not None
            tb_term.default_settings = {
                **(tb_term.default_settings or {}),
                "exam_days": [monday_eth],
                "exam_duration_minutes": 90,
            }
            slot_am = TTExamSlot(
                term_id=b["term_id"],
                code="AM",
                label="Morning (2:30-4:00 EC)",
                sort_order=0,
                start_minute=510,
                duration_minutes=90,
            )
            slot_pm = TTExamSlot(
                term_id=b["term_id"],
                code="PM",
                label="Afternoon (8:00-9:30 EC)",
                sort_order=1,
                start_minute=840,
                duration_minutes=90,
            )
            ex = TTExam(
                term_id=b["term_id"],
                code="EX-CE101",
                course_code="CE101",
                course_name="Surveying",
                min_capacity=30,
            )
            db.add_all([slot_am, slot_pm, ex])
            db.flush()
            ex.sections = [db.get(TTSection, b["section_id"])]
            db.flush()

            # Both Faculty A and Faculty B hold DRAFT versions overlapping Monday 08:00-10:00 in NDA 5 / NDA-5
            va_cls = TTVersion(
                term_id=a["term_id"], schedule_type="class", version_number=1, status="draft", solver_status="OPTIMAL"
            )
            vb_cls = TTVersion(
                term_id=b["term_id"], schedule_type="class", version_number=1, status="draft", solver_status="OPTIMAL"
            )
            vb_ex = TTVersion(
                term_id=b["term_id"], schedule_type="exam", version_number=1, status="draft", solver_status="OPTIMAL"
            )
            db.add_all([va_cls, vb_cls, vb_ex])
            db.flush()
            db.add(
                TTPlacedSession(
                    version_id=va_cls.id,
                    offering_id=a["offering_id"],
                    occurrence=0,
                    day=1,
                    start_minute=480,
                    end_minute=600,
                    start_period_code="P1",
                    room_id=a["room_id"],
                )
            )
            # Faculty B class draft overlaps Monday 08:00-10:00 in "NDA-5"
            db.add(
                TTPlacedSession(
                    version_id=vb_cls.id,
                    offering_id=b["offering_id"],
                    occurrence=0,
                    day=1,
                    start_minute=480,
                    end_minute=600,
                    start_period_code="P1",
                    room_id=b["room_id"],
                )
            )
            # Faculty B exam draft overlaps Monday 08:30-10:00 (AM) in "NDA-5"
            db.add(
                TTExamPlacement(
                    version_id=vb_ex.id,
                    exam_id=ex.id,
                    day_label=monday_eth,
                    slot_id=slot_am.id,
                    room_id=b["room_id"],
                )
            )
            db.commit()
            va_id, vb_cls_id, vb_ex_id, term_b_id = va_cls.id, vb_cls.id, vb_ex.id, b["term_id"]

            # Confirm DB room links point to the exact same TTCampusRoom row
            ra_row = db.get(TTRoom, a["room_id"])
            rb_row = db.get(TTRoom, b["room_id"])
            assert ra_row is not None and rb_row is not None
            assert ra_row.code == "NDA 5" and rb_row.code == "NDA-5"
            assert ra_row.campus_room_id == rb_row.campus_room_id == cr_a.id

        # 2. Faculty A publishes first -> HTTP 200
        pub_a = client.post(f"/timetable/versions/{va_id}/publish", headers=ids["a_hdr"])
        assert pub_a.status_code == 200, pub_a.text

        # 3a. Faculty B overlapping CLASS draft publish MUST be blocked with 409 naming Faculty of Computing
        pub_b_cls = client.post(f"/timetable/versions/{vb_cls_id}/publish", headers=ids["b_hdr"])
        assert pub_b_cls.status_code == 409, pub_b_cls.text
        cls_violations = pub_b_cls.json()["detail"]["violations"]
        assert any(
            v["kind"] == "external_room_clash" and "Faculty of Computing" in v["message"]
            for v in cls_violations
        ), cls_violations

        # 3b. Faculty B overlapping EXAM draft publish MUST be blocked with 409 naming Faculty of Computing
        pub_b_ex = client.post(f"/timetable/versions/{vb_ex_id}/publish", headers=ids["b_hdr"])
        assert pub_b_ex.status_code == 409, pub_b_ex.text
        ex_violations = pub_b_ex.json()["detail"]["violations"]
        assert any(
            v["kind"] == "external_room_clash" and "Faculty of Computing" in v["message"]
            for v in ex_violations
        ), ex_violations

        # 4a. Faculty B manual class move into Monday P1 in "NDA-5" rejected 422 naming Faculty of Computing
        mv_cls = client.post(
            f"/timetable/versions/{vb_cls_id}/move",
            headers=ids["b_hdr"],
            json={"session_code": "CE101-L", "occurrence": 0, "day": 1, "start_block": "P1", "room_code": "NDA-5"},
        )
        assert mv_cls.status_code == 422, mv_cls.text
        assert any(
            v["kind"] == "external_room_clash" and "Faculty of Computing" in v["message"]
            for v in mv_cls.json()["detail"]["violations"]
        )

        # 4b. Faculty B class solver avoids Monday 08:00-10:00 in "NDA-5"
        with SessionLocal() as db:
            cls_data_b = load_term_import_data(db, term_b_id, include_external=True)
        res_cls = solve(cls_data_b, SolveOptions(time_limit_seconds=5, random_seed=1))
        assert res_cls.status in {"OPTIMAL", "FEASIBLE"}
        assert validate(cls_data_b, res_cls.placements).ok
        assert all(not (p.day == 1 and p.start < 600 and 480 < p.end) for p in res_cls.placements)

        # 4c. Faculty B exam solver avoids Monday AM in "NDA-5" and places in PM
        with SessionLocal() as db:
            ex_data_b = load_term_exam_data(db, term_b_id, include_external=True)
        res_ex = solve_exams(ex_data_b, time_limit_seconds=5, random_seed=1)
        assert res_ex.status in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"}
        assert validate_exams(ex_data_b, res_ex.placements).ok
        assert res_ex.placements[0].slot_code == "PM"

        # Confirm only Faculty A is published in DB
        with SessionLocal() as db:
            pub_count = db.execute(
                text("SELECT COUNT(*) FROM tt_versions WHERE status = 'published'")
            ).scalar_one()
            assert int(pub_count) == 1
    finally:
        engine.dispose()
