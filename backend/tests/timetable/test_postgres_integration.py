"""PostgreSQL-only integration tests (run when TEST_DATABASE_URL is set).

Verifies real PostgreSQL behavior that SQLite approximates:
1. Full Alembic upgrade head -> downgrade base -> upgrade head.
2. Partial unique index uq_tt_versions_single_published.
3. Partial unique index uq_tt_teachers_term_staff_id_not_null.
4. Real PostgreSQL JSONB column type and round-trip.
5. 10-version cap with a published version protected.
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.db import build_engine
from app.core.faculties import get_or_create_default_faculty
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import validate
from app.modules.timetable.models import (
    TTCourse,
    TTOffering,
    TTRoom,
    TTSection,
    TTTeacher,
    TTTerm,
    TTTimeBlock,
    TTVersion,
)
from app.modules.timetable.repository import (
    get_or_create_department,
    load_term_import_data,
    publish_version,
    save_solver_version,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="PostgreSQL integration tests run only when TEST_DATABASE_URL is set",
)


@pytest.fixture
def pg_db():
    pg_url = os.environ["TEST_DATABASE_URL"]
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", pg_url)
    command.upgrade(cfg, "head")

    eng = build_engine(pg_url)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    db = Local()
    try:
        # Clean timetable tables before each test
        db.execute(text("TRUNCATE TABLE tt_terms, tt_departments RESTART IDENTITY CASCADE"))
        db.commit()
        yield db
    finally:
        db.close()
        eng.dispose()


def _seed_pg_term(db, name: str = "PG Term") -> TTTerm:
    computing = get_or_create_default_faculty(db)
    term = TTTerm(
        faculty_id=computing.id,
        name=name,
        academic_year="2019",
        semester="I",
        working_days=[1, 2, 3],
        default_settings={"band_mode": False, "solver_time_limit_seconds": 5, "nested": {"k": [1, 2]}},
    )
    db.add(term)
    db.flush()
    for idx, (code, s, e, kind, band) in enumerate(
        [("P1", 480, 540, "teaching", 1), ("P2", 540, 600, "teaching", 1), ("LUNCH", 600, 660, "lunch", None)]
    ):
        db.add(
            TTTimeBlock(
                term_id=term.id,
                code=code,
                start_minute=s,
                end_minute=e,
                kind=kind,
                band=band,
                label="",
                sort_order=idx,
            )
        )
    dept = get_or_create_department(db, "Computing")
    room = TTRoom(
        term_id=term.id,
        code="LH-1",
        display_name="Hall 1",
        building="Main",
        capacity=80,
        room_type="lecture_hall",
        is_lab=False,
        has_projector=True,
        features=["PROJECTOR", "AC"],
    )
    db.add(room)
    db.flush()
    sec = TTSection(
        term_id=term.id,
        department_id=dept.id,
        code="SE-3A",
        display_name="SE 3rd A",
        program="SE",
        year_of_study_label="3",
        year=3,
        enrollment=60,
        group1_enrollment=30,
        group2_enrollment=30,
        home_room_id=room.id,
    )
    course = TTCourse(term_id=term.id, code="SE301", name="Databases", credits=3)
    teacher = TTTeacher(
        term_id=term.id, staff_id="STF-100", name="Dr. Alice", title="Dr.", available_days=[1, 2, 3]
    )
    db.add_all([sec, course, teacher])
    db.flush()
    off = TTOffering(
        term_id=term.id,
        course_id=course.id,
        code="SE301-LEC",
        name="Databases",
        session_type="lecture",
        is_lab=False,
        weekly_frequency=1,
        consecutive_periods=2,
        scope="whole_section",
        group_code=None,
        min_capacity=60,
        required_room_type="lecture_hall",
        required_features=["PROJECTOR"],
        pair_key="",
    )
    off.sections.append(sec)
    off.teachers.append(teacher)
    db.add(off)
    db.commit()
    return term


def test_pg_alembic_upgrade_downgrade_upgrade() -> None:
    pg_url = os.environ["TEST_DATABASE_URL"]
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", pg_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_pg_single_published_partial_unique_index(pg_db) -> None:
    term = _seed_pg_term(pg_db, "PG Single Pub")
    data = load_term_import_data(pg_db, term.id)
    solved = solve(data, SolveOptions(time_limit_seconds=5, random_seed=1))
    report = validate(data, solved.placements)

    v1, _ = save_solver_version(pg_db, term.id, solved, report, seed=1)
    v2, _ = save_solver_version(pg_db, term.id, solved, report, seed=2)
    publish_version(pg_db, v1.id, actor_id=1)
    pg_db.commit()

    # Second published version in same (term_id, schedule_type) MUST raise IntegrityError
    v2.status = "published"
    with pytest.raises(IntegrityError):
        pg_db.commit()
    pg_db.rollback()

    # Exam schedule_type on the same term CAN be published simultaneously
    exam_v = TTVersion(
        term_id=term.id,
        schedule_type="exam",
        version_number=1,
        status="published",
        solver_status="OPTIMAL",
        settings_json={},
        metrics_json={},
    )
    pg_db.add(exam_v)
    pg_db.commit()
    assert exam_v.id is not None


def test_pg_teacher_staff_id_partial_unique_index(pg_db) -> None:
    term = _seed_pg_term(pg_db, "PG Staff ID")
    # Multiple NULL staff_id teachers allowed in same term
    pg_db.add_all(
        [
            TTTeacher(term_id=term.id, staff_id=None, name="Guest One", title="", available_days=[1]),
            TTTeacher(term_id=term.id, staff_id=None, name="Guest Two", title="", available_days=[1]),
        ]
    )
    pg_db.commit()

    # Duplicate non-NULL staff_id ("STF-100") in same term MUST fail
    pg_db.add(
        TTTeacher(term_id=term.id, staff_id="STF-100", name="Different Name", title="", available_days=[1])
    )
    with pytest.raises(IntegrityError):
        pg_db.commit()
    pg_db.rollback()


def test_pg_jsonb_column_type_and_roundtrip(pg_db) -> None:
    term = _seed_pg_term(pg_db, "PG JSONB")
    col_type = pg_db.execute(
        text(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_name = 'tt_terms' AND column_name = 'default_settings'"
        )
    ).scalar_one()
    assert col_type == "jsonb"
    reloaded = pg_db.get(TTTerm, term.id)
    assert reloaded.default_settings["nested"] == {"k": [1, 2]}


def test_pg_10_version_cap_protects_published_version(pg_db) -> None:
    term = _seed_pg_term(pg_db, "PG Cap")
    data = load_term_import_data(pg_db, term.id)
    solved = solve(data, SolveOptions(time_limit_seconds=5, random_seed=1))
    report = validate(data, solved.placements)

    v1, _ = save_solver_version(
        pg_db, term.id, replace(solved, objective_value=999.0), report, seed=1
    )
    publish_version(pg_db, v1.id, actor_id=1)
    pg_db.commit()

    for i in range(2, 12):
        save_solver_version(
            pg_db, term.id, replace(solved, objective_value=float(i * 10)), report, seed=i
        )
        pg_db.commit()

    kept = list(
        pg_db.scalars(
            select(TTVersion).where(TTVersion.term_id == term.id, TTVersion.schedule_type == "class")
        )
    )
    assert len(kept) == 10
    assert any(v.id == v1.id and v.status == "published" for v in kept)
