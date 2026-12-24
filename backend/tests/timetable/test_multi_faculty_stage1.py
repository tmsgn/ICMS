"""Stage 1 multi-faculty tests: migration 0007->0008, strict isolation, public filtering, and exports."""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import os
from pathlib import Path
import time
from urllib.parse import urlparse

from alembic import command
from alembic.config import Config
import pymupdf
import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import AuditLog
from app.core.db import Base, build_engine, get_db
from app.core.faculties import DEFAULT_FACULTY_CODE, Faculty, get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import (
    ROLE_ADMIN,
    ROLE_CAFETERIA_GATE,
    ROLE_CAFETERIA_OFFICER,
    ROLE_DORM_OFFICER,
    ROLE_TIMETABLE_OFFICER,
)
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.models import (
    TTCourse,
    TTDepartment,
    TTExam,
    TTExamPlacement,
    TTExamSlot,
    TTGenerationJob,
    TTOffering,
    TTRoom,
    TTSection,
    TTTerm,
    TTVersion,
)
from app.modules.timetable.template import template_bytes
from tests.core.conftest import SyncASGIClient

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def _alembic_cfg(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _verify_migration_0007_to_0008_roundtrip(url: str, *, is_postgres: bool) -> None:
    """Seed real data at 0007, upgrade to 0008, verify zero data loss & scoping, downgrade & re-upgrade."""
    cfg = _alembic_cfg(url)
    eng = create_engine(url, future=True)
    try:
        # Clean start
        if is_postgres:
            with eng.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        command.upgrade(cfg, "0007_tt_exam_fixed_slot")

        now = datetime.now(timezone.utc)
        pw = hash_password("MigPass!123")
        with eng.begin() as conn:
            # Users (3 roles)
            conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash, role, is_active, created_at) "
                    "VALUES (:u, NULL, :p, :r, :a, :c)"
                ),
                [
                    {"u": "mig_admin", "p": pw, "r": ROLE_ADMIN, "a": True, "c": now},
                    {"u": "mig_tt", "p": pw, "r": ROLE_TIMETABLE_OFFICER, "a": True, "c": now},
                    {"u": "mig_dorm", "p": pw, "r": ROLE_DORM_OFFICER, "a": True, "c": now},
                ],
            )
            # Term
            conn.execute(
                text(
                    "INSERT INTO tt_terms (name, academic_year, semester, working_days, default_settings, created_by, created_at, updated_at) "
                    "VALUES ('2019 Semester I', '2019', 'I', :wd, :ds, NULL, :c, :c)"
                ),
                {"wd": "[1,2,3,4,5]", "ds": "{}", "c": now},
            )
            term_id = int(conn.execute(text("SELECT id FROM tt_terms")).scalar_one())
            # Departments
            conn.execute(
                text("INSERT INTO tt_departments (code, name) VALUES ('CS', 'Computer Science'), ('SE', 'Software Engineering')")
            )
            cs_id = int(conn.execute(text("SELECT id FROM tt_departments WHERE code='CS'")).scalar_one())
            # Time block
            conn.execute(
                text(
                    "INSERT INTO tt_time_blocks (term_id, code, start_minute, end_minute, kind, band, label, sort_order) "
                    "VALUES (:tid, 'P1', 510, 560, 'teaching', 1, '2:30-3:20', 0)"
                ),
                {"tid": term_id},
            )
            # Room
            conn.execute(
                text(
                    "INSERT INTO tt_rooms (term_id, code, display_name, building, capacity, room_type, is_lab, has_projector, features) "
                    "VALUES (:tid, 'R101', 'Room 101', 'B1', 60, 'lecture', :fl, :fl, '[]')"
                ),
                {"tid": term_id, "fl": False},
            )
            room_id = int(conn.execute(text("SELECT id FROM tt_rooms")).scalar_one())
            # Section
            conn.execute(
                text(
                    "INSERT INTO tt_sections (term_id, department_id, code, display_name, program, year_of_study_label, year, enrollment, group1_enrollment, group2_enrollment) "
                    "VALUES (:tid, :did, 'CS-2A', 'CS 2A', 'CS', '2', 2, 40, 20, 20)"
                ),
                {"tid": term_id, "did": cs_id},
            )
            sec_id = int(conn.execute(text("SELECT id FROM tt_sections")).scalar_one())
            # Course
            conn.execute(
                text(
                    "INSERT INTO tt_courses (term_id, code, name, credits) VALUES (:tid, 'CS201', 'Algorithms', 3)"
                ),
                {"tid": term_id},
            )
            course_id = int(conn.execute(text("SELECT id FROM tt_courses")).scalar_one())
            # Teacher
            conn.execute(
                text(
                    "INSERT INTO tt_teachers (term_id, staff_id, name, title, available_days) "
                    "VALUES (:tid, NULL, 'Instructor A', 'Lecturer', '[1,2,3,4,5]')"
                ),
                {"tid": term_id},
            )
            teacher_id = int(conn.execute(text("SELECT id FROM tt_teachers")).scalar_one())
            # Offering + joins
            conn.execute(
                text(
                    "INSERT INTO tt_offerings (term_id, course_id, code, name, session_type, is_lab, weekly_frequency, consecutive_periods, scope, min_capacity, required_room_type, required_features, pair_key) "
                    "VALUES (:tid, :cid, 'CS201-LEC', 'Algorithms Lec', 'lecture', :fl, 1, 1, 'whole_section', 40, 'lecture', '[]', '')"
                ),
                {"tid": term_id, "cid": course_id, "fl": False},
            )
            off_id = int(conn.execute(text("SELECT id FROM tt_offerings")).scalar_one())
            conn.execute(
                text("INSERT INTO tt_offering_sections (offering_id, section_id) VALUES (:o, :s)"),
                {"o": off_id, "s": sec_id},
            )
            conn.execute(
                text("INSERT INTO tt_offering_teachers (offering_id, teacher_id) VALUES (:o, :t)"),
                {"o": off_id, "t": teacher_id},
            )
            # Class & Exam versions
            conn.execute(
                text(
                    "INSERT INTO tt_versions (term_id, schedule_type, version_number, status, settings_json, solver_status, metrics_json, manually_edited, created_at) "
                    "VALUES (:tid, 'class', 1, 'draft', '{}', 'OPTIMAL', '{}', :fl, :c)"
                ),
                {"tid": term_id, "fl": False, "c": now},
            )
            cls_ver_id = int(
                conn.execute(text("SELECT id FROM tt_versions WHERE schedule_type='class'")).scalar_one()
            )
            conn.execute(
                text(
                    "INSERT INTO tt_placed_sessions (version_id, offering_id, occurrence, day, start_minute, end_minute, start_period_code, room_id) "
                    "VALUES (:vid, :oid, 0, 1, 510, 560, 'P1', :rid)"
                ),
                {"vid": cls_ver_id, "oid": off_id, "rid": room_id},
            )
            conn.execute(
                text(
                    "INSERT INTO tt_versions (term_id, schedule_type, version_number, status, settings_json, solver_status, metrics_json, manually_edited, created_at) "
                    "VALUES (:tid, 'exam', 1, 'draft', '{}', 'OPTIMAL', '{}', :fl, :c)"
                ),
                {"tid": term_id, "fl": False, "c": now},
            )
            ex_ver_id = int(
                conn.execute(text("SELECT id FROM tt_versions WHERE schedule_type='exam'")).scalar_one()
            )
            conn.execute(
                text("INSERT INTO tt_exam_slots (term_id, code, label, sort_order) VALUES (:tid, 'AM', 'Morning', 0)"),
                {"tid": term_id},
            )
            slot_id = int(conn.execute(text("SELECT id FROM tt_exam_slots")).scalar_one())
            conn.execute(
                text("INSERT INTO tt_exam_invigilators (term_id, name, available_days) VALUES (:tid, 'Inv A', '[]')"),
                {"tid": term_id},
            )
            conn.execute(
                text(
                    "INSERT INTO tt_exams (term_id, code, course_code, course_name, common_group, min_capacity) "
                    "VALUES (:tid, 'EX1', 'CS201', 'Algorithms', '', 40)"
                ),
                {"tid": term_id},
            )
            exam_id = int(conn.execute(text("SELECT id FROM tt_exams")).scalar_one())
            conn.execute(
                text(
                    "INSERT INTO tt_exam_placements (version_id, exam_id, day_label, slot_id, room_id) "
                    "VALUES (:vid, :eid, 'Day 1', :sid, :rid)"
                ),
                {"vid": ex_ver_id, "eid": exam_id, "sid": slot_id, "rid": room_id},
            )

        # Upgrade to 0008_multi_faculty
        command.upgrade(cfg, "head")

        with eng.connect() as conn:
            insp = inspect(conn)
            assert "faculties" in insp.get_table_names()

            comp_row = conn.execute(
                text("SELECT id, code, name FROM faculties WHERE code = :code"),
                {"code": DEFAULT_FACULTY_CODE},
            ).fetchone()
            assert comp_row is not None
            comp_id = int(comp_row[0])
            assert comp_row[2] == "Faculty of Computing"

            # Zero data loss across every table
            for table, expected_count in (
                ("users", 3),
                ("tt_terms", 1),
                ("tt_departments", 2),
                ("tt_time_blocks", 1),
                ("tt_rooms", 1),
                ("tt_sections", 1),
                ("tt_courses", 1),
                ("tt_teachers", 1),
                ("tt_offerings", 1),
                ("tt_versions", 2),
                ("tt_placed_sessions", 1),
                ("tt_exam_slots", 1),
                ("tt_exam_invigilators", 1),
                ("tt_exams", 1),
                ("tt_exam_placements", 1),
            ):
                actual = int(conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one())
                assert actual == expected_count, f"Row count mismatch on {table}: {actual} != {expected_count}"

            # Backfill verification
            term_fac = conn.execute(text("SELECT faculty_id FROM tt_terms")).scalar_one()
            assert int(term_fac) == comp_id
            dept_facs = {int(r[0]) for r in conn.execute(text("SELECT faculty_id FROM tt_departments")).fetchall()}
            assert dept_facs == {comp_id}

            user_facs = {
                row[0]: row[1]
                for row in conn.execute(text("SELECT username, faculty_id FROM users")).fetchall()
            }
            assert int(user_facs["mig_tt"]) == comp_id
            assert user_facs["mig_admin"] is None
            assert user_facs["mig_dorm"] is None

        # Verify two faculties can share term name and department code after 0008
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO faculties (code, name, short_name, is_active, created_at) "
                    "VALUES ('ENGINEERING', 'Faculty of Engineering', 'Engineering', :a, :c)"
                ),
                {"a": True, "c": now},
            )
            eng_id = int(conn.execute(text("SELECT id FROM faculties WHERE code='ENGINEERING'")).scalar_one())
            conn.execute(
                text(
                    "INSERT INTO tt_terms (faculty_id, name, academic_year, semester, working_days, default_settings, created_by, created_at, updated_at) "
                    "VALUES (:fid, '2019 Semester I', '2019', 'I', '[1,2,3,4,5]', '{}', NULL, :c, :c)"
                ),
                {"fid": eng_id, "c": now},
            )
            conn.execute(
                text("INSERT INTO tt_departments (faculty_id, code, name) VALUES (:fid, 'CS', 'Civil Systems')"),
                {"fid": eng_id},
            )
            # Clean up duplicate rows before downgrading to 0007 (which has global unique constraints)
            conn.execute(text("DELETE FROM tt_terms WHERE faculty_id = :fid"), {"fid": eng_id})
            conn.execute(text("DELETE FROM tt_departments WHERE faculty_id = :fid"), {"fid": eng_id})

        # Downgrade -> re-upgrade round-trip
        command.downgrade(cfg, "0007_tt_exam_fixed_slot")
        with eng.connect() as conn:
            assert "faculties" not in inspect(conn).get_table_names()
            assert int(conn.execute(text("SELECT COUNT(*) FROM tt_terms")).scalar_one()) == 1
            assert int(conn.execute(text("SELECT COUNT(*) FROM tt_departments")).scalar_one()) == 2
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            assert "faculties" in inspect(conn).get_table_names()
            assert int(conn.execute(text("SELECT COUNT(*) FROM tt_terms")).scalar_one()) == 1
    finally:
        eng.dispose()


def test_migration_0007_to_0008_preserves_data_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_0008.db"
    _verify_migration_0007_to_0008_roundtrip(f"sqlite:///{db_file.as_posix()}", is_postgres=False)


def test_migration_0007_to_0008_preserves_data_postgres() -> None:
    base_url = os.environ.get("TEST_DATABASE_URL", "")
    if not base_url.startswith("postgresql"):
        pytest.skip("Set TEST_DATABASE_URL to PostgreSQL 16 to verify PG migration round-trip.")
    _verify_migration_0007_to_0008_roundtrip(base_url, is_postgres=True)


# ------------------------------------------------------------------ isolation, public & exports


@pytest.fixture
def mf_env(tmp_path: Path):
    db_file = tmp_path / "mf_stage1.db"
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

    comp = get_or_create_default_faculty(db)
    eng_fac = Faculty(
        code="ENGINEERING",
        name="Faculty of Engineering",
        short_name="Engineering",
        is_active=True,
    )
    db.add(eng_fac)
    db.flush()

    def _mk_user(username: str, role: str, faculty_id: int | None):
        u = User(
            username=username,
            email=None,
            password_hash=hash_password("Pass!123"),
            role=role,
            faculty_id=faculty_id,
            is_active=True,
        )
        db.add(u)
        db.flush()
        return u, {"Authorization": f"Bearer {create_access_token(u)}"}

    admin, admin_h = _mk_user("mf_admin", ROLE_ADMIN, None)
    off_a, off_a_h = _mk_user("mf_off_comp", ROLE_TIMETABLE_OFFICER, comp.id)
    off_b, off_b_h = _mk_user("mf_off_eng", ROLE_TIMETABLE_OFFICER, eng_fac.id)
    unscoped, unscoped_h = _mk_user("mf_off_none", ROLE_TIMETABLE_OFFICER, None)
    dorm, dorm_h = _mk_user("mf_dorm", ROLE_DORM_OFFICER, None)
    cafe, cafe_h = _mk_user("mf_cafe", ROLE_CAFETERIA_OFFICER, None)
    gate, gate_h = _mk_user("mf_gate", ROLE_CAFETERIA_GATE, None)
    db.commit()

    yield {
        "db": db,
        "client": SyncASGIClient(application),
        "comp": comp,
        "eng": eng_fac,
        "admin": (admin, admin_h),
        "off_a": (off_a, off_a_h),
        "off_b": (off_b, off_b_h),
        "unscoped": (unscoped, unscoped_h),
        "dorm": (dorm, dorm_h),
        "cafe": (cafe, cafe_h),
        "gate": (gate, gate_h),
    }
    db.close()
    eng.dispose()


def _poll_job(client: SyncASGIClient, job_id: int, headers: dict[str, str], timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = client.get(f"/timetable/jobs/{job_id}", headers=headers).json()
        if body["status"] in {"done", "failed", "cancelled"}:
            return body
        time.sleep(0.1)
    raise AssertionError(f"Job {job_id} timed out")


def test_faculty_endpoints_and_admin_only_create(mf_env) -> None:
    db = mf_env["db"]
    client = mf_env["client"]
    _, admin_h = mf_env["admin"]
    _, off_a_h = mf_env["off_a"]
    _, off_b_h = mf_env["off_b"]
    _, unscoped_h = mf_env["unscoped"]
    _, dorm_h = mf_env["dorm"]

    # GET /timetable/faculties scoping
    r_admin = client.get("/timetable/faculties", headers=admin_h)
    assert r_admin.status_code == 200
    assert {f["code"] for f in r_admin.json()} == {"COMPUTING", "ENGINEERING"}

    r_a = client.get("/timetable/faculties", headers=off_a_h)
    assert r_a.status_code == 200
    assert [f["code"] for f in r_a.json()] == ["COMPUTING"]

    r_b = client.get("/timetable/faculties", headers=off_b_h)
    assert r_b.status_code == 200
    assert [f["code"] for f in r_b.json()] == ["ENGINEERING"]

    assert client.get("/timetable/faculties", headers=unscoped_h).status_code == 403
    assert client.get("/timetable/faculties", headers=dorm_h).status_code == 403

    # POST /timetable/faculties is ADMIN ONLY
    for h in (off_a_h, off_b_h, unscoped_h, dorm_h):
        assert (
            client.post(
                "/timetable/faculties",
                headers=h,
                json={"code": "science", "name": "College of Science"},
            ).status_code
            == 403
        )

    created = client.post(
        "/timetable/faculties",
        headers=admin_h,
        json={"code": "science", "name": "College of Science", "short_name": "Science"},
    )
    assert created.status_code == 201
    assert created.json()["code"] == "SCIENCE"
    assert created.json()["name"] == "College of Science"

    # Duplicate normalized code -> 409
    dup = client.post(
        "/timetable/faculties",
        headers=admin_h,
        json={"code": "SCIENCE", "name": "Duplicate Science"},
    )
    assert dup.status_code == 409

    # Audit log written
    audits = list(db.scalars(select(AuditLog).where(AuditLog.action == "faculty_create")))
    assert len(audits) == 1
    assert audits[0].details["code"] == "SCIENCE"


def test_cross_faculty_isolation_all_routes_and_batch_tampering(mf_env) -> None:
    db = mf_env["db"]
    client = mf_env["client"]
    comp = mf_env["comp"]
    eng_fac = mf_env["eng"]
    off_a, off_a_h = mf_env["off_a"]
    _, off_b_h = mf_env["off_b"]
    _, unscoped_h = mf_env["unscoped"]
    _, admin_h = mf_env["admin"]

    # Both faculties can create a term with the exact same name!
    ta = client.post(
        "/timetable/terms",
        headers=off_a_h,
        json={"name": "2019 Semester I", "academic_year": "2019", "semester": "I"},
    )
    tb = client.post(
        "/timetable/terms",
        headers=off_b_h,
        json={"name": "2019 Semester I", "academic_year": "2019", "semester": "I"},
    )
    assert ta.status_code == 201 and tb.status_code == 201
    assert ta.json()["faculty_code"] == "COMPUTING"
    assert tb.json()["faculty_code"] == "ENGINEERING"
    term_a_id = ta.json()["id"]
    term_b_id = tb.json()["id"]

    # Officer cannot create or list terms for another faculty
    assert (
        client.post(
            "/timetable/terms",
            headers=off_b_h,
            json={"name": "Sneaky Term", "faculty_id": comp.id},
        ).status_code
        == 403
    )
    assert client.get(f"/timetable/terms?faculty_id={comp.id}", headers=off_b_h).status_code == 403
    assert client.get("/timetable/terms", headers=unscoped_h).status_code == 403
    assert (
        client.post("/timetable/terms", headers=unscoped_h, json={"name": "NoFac"}).status_code == 403
    )

    # List scoping
    assert [t["id"] for t in client.get("/timetable/terms", headers=off_a_h).json()] == [term_a_id]
    assert [t["id"] for t in client.get("/timetable/terms", headers=off_b_h).json()] == [term_b_id]
    assert {t["id"] for t in client.get("/timetable/terms", headers=admin_h).json()} == {term_a_id, term_b_id}
    assert [
        t["id"] for t in client.get(f"/timetable/terms?faculty_id={eng_fac.id}", headers=admin_h).json()
    ] == [term_b_id]

    # Import template into term A, generate class version, plus an exam version
    xlsx_bytes = template_bytes()
    files = {
        "file": (
            "t.xlsx",
            xlsx_bytes,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    }
    prev_a = client.post(f"/timetable/terms/{term_a_id}/import/preview", headers=off_a_h, files=files)
    assert prev_a.status_code == 200
    batch_a_id = prev_a.json()["batch_id"]

    # Cross-term batch tampering: Officer B tries to confirm/cancel A's batch on term B -> 404!
    assert (
        client.post(
            f"/timetable/terms/{term_b_id}/import/{batch_a_id}/confirm", headers=off_b_h
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/timetable/terms/{term_b_id}/import/{batch_a_id}/cancel", headers=off_b_h
        ).status_code
        == 404
    )

    # Officer A commits batch A
    conf_a = client.post(
        f"/timetable/terms/{term_a_id}/import/{batch_a_id}/confirm", headers=off_a_h
    )
    assert conf_a.status_code == 200
    room_a = client.get(f"/timetable/terms/{term_a_id}/rooms", headers=off_a_h).json()[0]

    # Generate class version for A
    gen_a = client.post(
        f"/timetable/terms/{term_a_id}/generate",
        headers=off_a_h,
        json={"time_limit_seconds": 10, "random_seed": 1},
    )
    assert gen_a.status_code == 202
    job_a_id = gen_a.json()["job_id"]
    job_a = _poll_job(client, job_a_id, off_a_h)
    assert job_a["status"] == "done", job_a
    cls_ver_a_id = job_a["version_id"]

    # Create exam setup + version for A
    setup_a = client.post(
        f"/timetable/terms/{term_a_id}/exams/from-offerings/confirm", headers=off_a_h
    )
    assert setup_a.status_code == 200
    ex_gen_a = client.post(
        f"/timetable/terms/{term_a_id}/exams/generate",
        headers=off_a_h,
        json={"time_limit_seconds": 10, "random_seed": 2},
    )
    assert ex_gen_a.status_code == 202
    ex_job_a = _poll_job(client, ex_gen_a.json()["job_id"], off_a_h)
    assert ex_job_a["status"] == "done", ex_job_a
    ex_ver_a_id = ex_job_a["version_id"]

    # Every route on Faculty A's term/job/version/exam/export MUST return 403 for Officer B AND unscoped officer
    forbidden_calls = [
        ("GET", f"/timetable/terms/{term_a_id}/settings", None),
        ("PATCH", f"/timetable/terms/{term_a_id}/settings", {"w_gap": 5}),
        ("GET", f"/timetable/terms/{term_a_id}/rooms", None),
        ("POST", f"/timetable/terms/{term_a_id}/rooms", {"code": "X1", "capacity": 50}),
        ("DELETE", f"/timetable/terms/{term_a_id}/rooms/{room_a['id']}", None),
        ("GET", f"/timetable/terms/{term_a_id}/import/batches", None),
        ("POST", f"/timetable/terms/{term_a_id}/import/{batch_a_id}/confirm", None),
        ("POST", f"/timetable/terms/{term_a_id}/import/{batch_a_id}/cancel", None),
        ("POST", f"/timetable/terms/{term_a_id}/generate", {"time_limit_seconds": 5}),
        ("POST", f"/timetable/terms/{term_a_id}/regenerate", {"time_limit_seconds": 5}),
        ("GET", f"/timetable/terms/{term_a_id}/versions", None),
        ("GET", f"/timetable/terms/{term_a_id}/exams/import/batches", None),
        ("POST", f"/timetable/terms/{term_a_id}/exams/from-offerings/preview", None),
        ("POST", f"/timetable/terms/{term_a_id}/exams/from-offerings/confirm", None),
        ("GET", f"/timetable/terms/{term_a_id}/exams/setup", None),
        ("POST", f"/timetable/terms/{term_a_id}/exams/setup", {"exam_days": ["Day 1"], "slots": [], "exams": []}),
        ("POST", f"/timetable/terms/{term_a_id}/exams/generate", {"time_limit_seconds": 5}),
        ("GET", f"/timetable/jobs/{job_a_id}", None),
        ("POST", f"/timetable/jobs/{job_a_id}/cancel", None),
        ("GET", f"/timetable/versions/{cls_ver_a_id}", None),
        ("GET", f"/timetable/versions/{cls_ver_a_id}/resources", None),
        ("GET", f"/timetable/versions/{cls_ver_a_id}/grid?kind=section&key=SE-3A", None),
        ("GET", f"/timetable/versions/{cls_ver_a_id}/history", None),
        ("GET", f"/timetable/versions/{cls_ver_a_id}/sessions/ANY:0/feasible-moves", None),
        ("POST", f"/timetable/versions/{cls_ver_a_id}/move", {"session_code": "X", "day": 1, "start_block": "P1", "room_code": "R1"}),
        ("POST", f"/timetable/versions/{cls_ver_a_id}/swap", {"first_session_code": "X", "second_session_code": "Y"}),
        ("POST", f"/timetable/versions/{cls_ver_a_id}/undo", {}),
        ("POST", f"/timetable/versions/{cls_ver_a_id}/redo", {}),
        ("POST", f"/timetable/versions/{cls_ver_a_id}/publish", None),
        ("POST", f"/timetable/versions/{cls_ver_a_id}/unpublish", None),
        ("GET", f"/timetable/versions/{cls_ver_a_id}/export/pdf", None),
        ("GET", f"/timetable/versions/{cls_ver_a_id}/export/excel", None),
        ("GET", f"/timetable/versions/{ex_ver_a_id}/export/exam-pdf", None),
        ("GET", f"/timetable/versions/{ex_ver_a_id}/export/exam-excel", None),
        ("POST", f"/timetable/versions/{ex_ver_a_id}/exams/move", {"exam_code": "X", "target_day": "Day 1", "target_slot_code": "AM", "target_room_code": "R1"}),
        ("POST", f"/timetable/versions/{ex_ver_a_id}/exams/swap", {"exam_code_a": "X", "exam_code_b": "Y"}),
    ]
    for label, headers in (("officer_b", off_b_h), ("unscoped", unscoped_h)):
        for method, path, body in forbidden_calls:
            resp = client.request(method, path, headers=headers, json=body)
            assert resp.status_code == 403, f"{label} {method} {path} returned {resp.status_code}: {resp.text}"

    # File upload endpoints also return 403 across faculties
    for label, headers in (("officer_b", off_b_h), ("unscoped", unscoped_h)):
        assert client.post(f"/timetable/terms/{term_a_id}/import/preview", headers=headers, files=files).status_code == 403
        assert client.post(f"/timetable/terms/{term_a_id}/exams/import/preview", headers=headers, files=files).status_code == 403
        assert client.post(f"/timetable/terms/{term_a_id}/exams/validate-sheet", headers=headers, files=files).status_code == 403

    # Admin can access Faculty A & B
    assert client.get(f"/timetable/terms/{term_a_id}/settings", headers=admin_h).status_code == 200
    assert client.get(f"/timetable/versions/{cls_ver_a_id}", headers=admin_h).status_code == 200
    assert client.get(f"/timetable/jobs/{job_a_id}", headers=admin_h).status_code == 200

    # Authoritative DB faculty_id check: reassign officer A to ENGINEERING -> old JWT immediately revoked for A!
    off_a.faculty_id = eng_fac.id
    db.commit()
    assert client.get(f"/timetable/terms/{term_a_id}/settings", headers=off_a_h).status_code == 403
    assert client.get(f"/timetable/terms/{term_b_id}/settings", headers=off_a_h).status_code == 200


def test_public_faculty_filtering_and_exports_include_faculty_name(mf_env) -> None:
    db = mf_env["db"]
    client = mf_env["client"]
    _, off_a_h = mf_env["off_a"]
    _, off_b_h = mf_env["off_b"]

    # Import template, generate & publish class + exam schedules for BOTH faculties
    # Use distinct rooms/teachers for the second faculty so Stage 2 cross-faculty
    # conflict protection does not reject identical simultaneous bookings in 2019/I.
    def _prefixed_template(prefix: str) -> bytes:
        raw = template_bytes()
        if not prefix:
            return raw
        wb = load_workbook(BytesIO(raw))
        ws_rooms = wb["Rooms"]
        for r in range(2, ws_rooms.max_row + 1):
            val = ws_rooms.cell(r, 1).value
            if val:
                ws_rooms.cell(r, 1).value = f"{prefix}-{val}"
        ws_teachers = wb["Teachers"]
        alt_names = ["Synthetic One", "Synthetic Two", "Synthetic Three"]
        name_map: dict[str, str] = {}
        for r in range(2, ws_teachers.max_row + 1):
            val = ws_teachers.cell(r, 1).value
            if val:
                old = str(val).strip()
                idx = r - 2
                new = alt_names[idx] if idx < len(alt_names) else f"FacultyB Teacher{idx}"
                name_map[old] = new
                ws_teachers.cell(r, 1).value = new
        ws_sessions = wb["Sessions"]
        for r in range(2, ws_sessions.max_row + 1):
            val = ws_sessions.cell(r, 10).value
            if val:
                parts = [p.strip() for p in str(val).split(",") if p.strip()]
                ws_sessions.cell(r, 10).value = ", ".join(name_map.get(p, p) for p in parts)
        out = BytesIO()
        wb.save(out)
        wb.close()
        return out.getvalue()

    def _build_and_publish(headers: dict[str, str], label: str, *, prefix: str = "") -> tuple[int, int, int]:
        tid = client.post(
            "/timetable/terms",
            headers=headers,
            json={"name": f"{label} 2019 Sem I", "academic_year": "2019", "semester": "I"},
        ).json()["id"]
        files = {
            "file": (
                "t.xlsx",
                _prefixed_template(prefix),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        }
        bid = client.post(f"/timetable/terms/{tid}/import/preview", headers=headers, files=files).json()["batch_id"]
        assert client.post(f"/timetable/terms/{tid}/import/{bid}/confirm", headers=headers).status_code == 200
        gj = client.post(
            f"/timetable/terms/{tid}/generate",
            headers=headers,
            json={"time_limit_seconds": 10, "random_seed": 1},
        ).json()
        done_c = _poll_job(client, gj["job_id"], headers)
        assert done_c["status"] == "done"
        cls_vid = done_c["version_id"]

        client.post(f"/timetable/terms/{tid}/exams/from-offerings/confirm", headers=headers)
        ej = client.post(
            f"/timetable/terms/{tid}/exams/generate",
            headers=headers,
            json={"time_limit_seconds": 10, "random_seed": 1},
        ).json()
        done_e = _poll_job(client, ej["job_id"], headers)
        assert done_e["status"] == "done"
        ex_vid = done_e["version_id"]
        return tid, cls_vid, ex_vid

    _ta, cls_a, ex_a = _build_and_publish(off_a_h, "Term")
    _tb, cls_b, ex_b = _build_and_publish(off_b_h, "Term", prefix="ENG")

    # Drafts are NOT listed in public faculties
    assert client.get("/public/timetable/faculties").json() == []
    assert client.get("/public/timetable/exams/faculties").json() == []

    # Publish both class & exam versions
    for vid, h in ((cls_a, off_a_h), (ex_a, off_a_h), (cls_b, off_b_h), (ex_b, off_b_h)):
        assert client.post(f"/timetable/versions/{vid}/publish", headers=h).status_code == 200

    # Public faculties endpoints list both
    pub_facs = client.get("/public/timetable/faculties").json()
    assert [f["code"] for f in pub_facs] == ["COMPUTING", "ENGINEERING"]
    assert all(f["departments_count"] >= 1 for f in pub_facs)

    pub_ex_facs = client.get("/public/timetable/exams/faculties").json()
    assert [f["code"] for f in pub_ex_facs] == ["COMPUTING", "ENGINEERING"]

    # Filter departments & sections by faculty_code (handles identical dept/section codes!)
    depts_a = client.get("/public/timetable/departments?faculty_code=COMPUTING").json()
    depts_b = client.get("/public/timetable/departments?faculty_code=ENGINEERING").json()
    assert depts_a[0]["faculty"]["code"] == "COMPUTING"
    assert depts_b[0]["faculty"]["code"] == "ENGINEERING"
    dept_code = depts_a[0]["code"]
    sec_code = depts_a[0]["sections"][0]["code"]

    grid_a = client.get(
        f"/public/timetable/departments/{dept_code}/sections/{sec_code}?faculty_code=COMPUTING"
    ).json()
    grid_b = client.get(
        f"/public/timetable/departments/{dept_code}/sections/{sec_code}?faculty_code=ENGINEERING"
    ).json()
    assert grid_a["faculty"] == {"code": "COMPUTING", "name": "Faculty of Computing", "short_name": "Computing"}
    assert grid_b["faculty"] == {"code": "ENGINEERING", "name": "Faculty of Engineering", "short_name": "Engineering"}
    assert "faculty_id" not in grid_a

    ex_grid_a = client.get(
        f"/public/timetable/exams/departments/{dept_code}/sections/{sec_code}?faculty_code=COMPUTING"
    ).json()
    assert ex_grid_a["faculty"]["code"] == "COMPUTING"
    assert "faculty_id" not in ex_grid_a

    # Unknown faculty_code -> 404
    assert client.get("/public/timetable/departments?faculty_code=NOPE").status_code == 404

    # Class & Exam PDF/Excel exports include "Bahir Dar University — <Faculty Name>"
    pdf_a = client.get(f"/timetable/versions/{cls_a}/export/pdf?scope=sections", headers=off_a_h)
    assert pdf_a.status_code == 200
    with pymupdf.open(stream=pdf_a.content, filetype="pdf") as doc:
        assert "Faculty of Computing" in doc[0].get_text()

    xl_a = client.get(f"/timetable/versions/{cls_a}/export/excel", headers=off_a_h)
    assert xl_a.status_code == 200
    wb = load_workbook(BytesIO(xl_a.content))
    try:
        assert "Faculty of Computing" in str(wb.worksheets[0]["A1"].value or "")
    finally:
        wb.close()

    ex_pdf_b = client.get(f"/timetable/versions/{ex_b}/export/exam-pdf?layout=bdu", headers=off_b_h)
    assert ex_pdf_b.status_code == 200
    with pymupdf.open(stream=ex_pdf_b.content, filetype="pdf") as doc:
        assert "Faculty of Engineering" in doc[0].get_text()

    ex_xl_b = client.get(f"/timetable/versions/{ex_b}/export/exam-excel?layout=bdu", headers=off_b_h)
    assert ex_xl_b.status_code == 200
    wb_ex = load_workbook(BytesIO(ex_xl_b.content))
    try:
        ws = wb_ex["BDU Exam Schedule"]
        all_text = " ".join(str(cell.value or "") for row in ws.iter_rows() for cell in row)
        assert "Faculty of Engineering" in all_text
    finally:
        wb_ex.close()


def test_generic_imports_blocked_for_timetable_officers_and_faculty_name_xml_escaped(mf_env) -> None:
    """Prevent cross-faculty bypass via /imports/timetable_* and XML crashes in exam PDF headers."""
    client = mf_env["client"]
    db = mf_env["db"]
    eng_fac = mf_env["eng"]
    _, admin_h = mf_env["admin"]
    _, off_a_h = mf_env["off_a"]
    _, off_b_h = mf_env["off_b"]
    _, unscoped_h = mf_env["unscoped"]

    files = {
        "file": (
            "t.xlsx",
            template_bytes(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    }
    # Officer A creates a term and exam preview batch on /timetable/terms/{id}/exams/import/preview
    term_a_id = client.post(
        "/timetable/terms", headers=off_a_h, json={"name": "Bypass Guard Term"}
    ).json()["id"]
    prev_ex = client.post(
        f"/timetable/terms/{term_a_id}/exams/import/preview", headers=off_a_h, files=files
    )
    assert prev_ex.status_code == 200
    batch_id = prev_ex.json()["batch_id"]

    # ALL 5 generic /imports/timetable_* kinds MUST return 403 for officers (scoped or unscoped)!
    for kind in (
        "timetable_workbook",
        "timetable_courses",
        "timetable_teachers",
        "timetable_rooms",
        "timetable_exam_workbook",
    ):
        for label, hdr in (("officer_a", off_a_h), ("officer_b", off_b_h), ("unscoped", unscoped_h)):
            assert client.get(f"/imports/{kind}/batches", headers=hdr).status_code == 403, (label, kind)
            assert client.post(f"/imports/{kind}/preview", headers=hdr, files=files).status_code == 403, (label, kind)
            assert client.post(f"/imports/{kind}/{batch_id}/cancel", headers=hdr).status_code == 403, (label, kind)
            assert client.post(f"/imports/{kind}/{batch_id}/confirm", headers=hdr).status_code == 403, (label, kind)

    # Admin still retains access to generic /imports/timetable_* listings
    assert client.get("/imports/timetable_exam_workbook/batches", headers=admin_h).status_code == 200

    # Inactive faculty rejected on POST /timetable/terms (even for admin)
    eng_fac.is_active = False
    db.commit()
    assert (
        client.post(
            "/timetable/terms",
            headers=admin_h,
            json={"name": "Inactive Fac Term", "faculty_id": eng_fac.id},
        ).status_code
        == 400
    )
    assert (
        client.post("/timetable/terms", headers=off_b_h, json={"name": "Officer Inactive"}).status_code
        == 403
    )
    eng_fac.is_active = True
    db.commit()

    # XML special characters in faculty name must not crash ReportLab exam PDF export
    xml_fac = Faculty(
        code="COMPUTING_INFO",
        name="Faculty of Computing & Informatics <BDU>",
        short_name="C&I",
        is_active=True,
    )
    db.add(xml_fac)
    db.commit()
    tid = client.post(
        "/timetable/terms",
        headers=admin_h,
        json={"name": "XML Escape Term", "faculty_id": xml_fac.id},
    ).json()["id"]
    bid = client.post(f"/timetable/terms/{tid}/import/preview", headers=admin_h, files=files).json()["batch_id"]
    client.post(f"/timetable/terms/{tid}/import/{bid}/confirm", headers=admin_h)
    client.post(f"/timetable/terms/{tid}/exams/from-offerings/confirm", headers=admin_h)
    ej = client.post(
        f"/timetable/terms/{tid}/exams/generate",
        headers=admin_h,
        json={"time_limit_seconds": 10, "random_seed": 1},
    ).json()
    done_e = _poll_job(client, ej["job_id"], admin_h)
    assert done_e["status"] == "done"
    ex_pdf = client.get(
        f"/timetable/versions/{done_e['version_id']}/export/exam-pdf?layout=bdu", headers=admin_h
    )
    assert ex_pdf.status_code == 200
    with pymupdf.open(stream=ex_pdf.content, filetype="pdf") as doc:
        txt = doc[0].get_text()
        assert "Faculty of Computing & Informatics <BDU>" in txt
