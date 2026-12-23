"""T3 tests: timetable DB models, Alembic migration, repository round-trip, 10-version cap, single-published, cascade deletes."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.db import Base, build_engine
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.modules.timetable.engine.solver import SolveOptions, SolveResult, solve
from app.modules.timetable.engine.validator import ValidationReport, Violation, validate
from app.modules.timetable.models import (
    TTCourse,
    TTGenerationJob,
    TTOffering,
    TTPlacedSession,
    TTRoom,
    TTSection,
    TTTeacher,
    TTTerm,
    TTTimeBlock,
    TTVersion,
    TTViolation,
)
from app.modules.timetable.repository import (
    get_or_create_department,
    load_term_import_data,
    load_version_placements,
    mark_running_jobs_failed,
    publish_version,
    save_solver_version,
    unpublish_version,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


@pytest.fixture
def tt_db(tmp_path: Path):
    db_file = tmp_path / "tt_repo.db"
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    db = Local()
    try:
        yield db
    finally:
        db.close()
        eng.dispose()


def _seed_small_term(db) -> TTTerm:
    computing = get_or_create_default_faculty(db)
    term = TTTerm(
        faculty_id=computing.id,
        name="2019 Semester I",
        academic_year="2019",
        semester="I",
        working_days=[1, 2, 3],
        default_settings={"band_mode": False, "solver_time_limit_seconds": 5},
    )
    db.add(term)
    db.flush()

    blocks = [
        ("P1", 480, 540, "teaching", 1, "2:00-2:50"),
        ("P2", 540, 600, "teaching", 1, "2:55-3:45"),
        ("LUNCH", 600, 660, "lunch", None, "6:30-7:30"),
        ("P3", 660, 720, "teaching", 2, "3:50-4:30"),
        ("P4", 720, 780, "teaching", 2, "4:35-5:25"),
    ]
    for idx, (code, s, e, kind, band, label) in enumerate(blocks):
        db.add(
            TTTimeBlock(
                term_id=term.id,
                code=code,
                start_minute=s,
                end_minute=e,
                kind=kind,
                band=band,
                label=label,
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
        features=["PROJECTOR"],
    )
    db.add(room)
    db.flush()

    section = TTSection(
        term_id=term.id,
        department_id=dept.id,
        code="SE-3A",
        display_name="SE 3rd A",
        program="Software Engineering",
        year_of_study_label="3rd Year",
        year=3,
        enrollment=60,
        group1_enrollment=30,
        group2_enrollment=30,
        home_room_id=room.id,
    )
    course = TTCourse(term_id=term.id, code="SE301", name="Database Systems", credits=3)
    teacher = TTTeacher(
        term_id=term.id,
        staff_id="STAFF-001",
        name="Dr. Alice",
        title="Dr.",
        available_days=[1, 2, 3],
    )
    db.add_all([section, course, teacher])
    db.flush()

    offering = TTOffering(
        term_id=term.id,
        course_id=course.id,
        code="SE301-LEC",
        name="Database Systems",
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
    offering.sections.append(section)
    offering.teachers.append(teacher)
    db.add(offering)
    db.commit()
    return term


def test_alembic_0003_timetable_upgrade_and_downgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "alembic_tt.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    eng = build_engine(db_url)
    try:
        tables = set(inspect(eng).get_table_names())
        assert {
            "tt_terms",
            "tt_departments",
            "tt_time_blocks",
            "tt_rooms",
            "tt_sections",
            "tt_courses",
            "tt_teachers",
            "tt_offerings",
            "tt_offering_sections",
            "tt_offering_teachers",
            "tt_versions",
            "tt_generation_jobs",
            "tt_placed_sessions",
            "tt_violations",
            "tt_manual_edits",
            "tt_exam_slots",
            "tt_exam_invigilators",
            "tt_exams",
            "tt_exam_sections",
            "tt_exam_invigilator_links",
            "tt_exam_placements",
        }.issubset(tables)
    finally:
        eng.dispose()

    command.downgrade(cfg, "0002_core_hardening")
    eng2 = build_engine(db_url)
    try:
        tables_after = set(inspect(eng2).get_table_names())
        assert "tt_terms" not in tables_after
        assert "tt_manual_edits" not in tables_after
        assert "users" in tables_after
    finally:
        eng2.dispose()

    command.upgrade(cfg, "head")


def test_repository_round_trip_load_solve_save_and_validate(tt_db) -> None:
    term = _seed_small_term(tt_db)
    data = load_term_import_data(tt_db, term.id)
    assert len(data.sessions) == 1
    assert len(data.sections) == 1

    solved = solve(data, SolveOptions(time_limit_seconds=5, random_seed=1))
    assert solved.status in {"OPTIMAL", "FEASIBLE"}
    report = validate(data, solved.placements)
    assert report.ok

    version, dropped = save_solver_version(tt_db, term.id, solved, report, seed=1)
    tt_db.commit()
    assert dropped is None
    assert version.version_number == 1
    assert version.status == "draft"

    reloaded = load_version_placements(tt_db, version.id)
    assert reloaded == solved.placements
    assert validate(data, reloaded).ok


def test_max_10_versions_cap_drops_worst_draft_and_protects_published(tt_db) -> None:
    term = _seed_small_term(tt_db)
    data = load_term_import_data(tt_db, term.id)
    solved = solve(data, SolveOptions(time_limit_seconds=5, random_seed=1))
    report = validate(data, solved.placements)

    # Save version 1 with worst objective (999.0) and publish it -> must be protected!
    v1, _ = save_solver_version(
        tt_db, term.id, replace(solved, objective_value=999.0), report, seed=1
    )
    publish_version(tt_db, v1.id, actor_id=1)
    tt_db.commit()

    # Save 10 more versions (objectives 10, 20, ..., 100) -> 11th triggers eviction
    for i in range(2, 12):
        save_solver_version(
            tt_db, term.id, replace(solved, objective_value=float(i * 10)), report, seed=i
        )
        tt_db.commit()

    kept = list(
        tt_db.scalars(
            select(TTVersion)
            .where(TTVersion.term_id == term.id, TTVersion.schedule_type == "class")
            .order_by(TTVersion.version_number)
        )
    )
    assert len(kept) == 10
    kept_ids = {v.id for v in kept}
    assert v1.id in kept_ids  # published version was protected even with worst objective 999.0
    # Version 10 (objective 100.0) was worst droppable draft when version 11 arrived (110.0 is protected as newly saved)
    assert all(v.objective_value != 100.0 for v in kept)


def test_single_published_rule_enforced_by_partial_unique_index(tt_db) -> None:
    term = _seed_small_term(tt_db)
    data = load_term_import_data(tt_db, term.id)
    solved = solve(data, SolveOptions(time_limit_seconds=5, random_seed=1))
    report = validate(data, solved.placements)

    v1, _ = save_solver_version(tt_db, term.id, solved, report, seed=1)
    v2, _ = save_solver_version(tt_db, term.id, solved, report, seed=2)
    publish_version(tt_db, v1.id, actor_id=1)
    tt_db.commit()

    # Direct DB update trying to mark a second class version published must fail IntegrityError
    v2.status = "published"
    with pytest.raises(IntegrityError):
        tt_db.commit()
    tt_db.rollback()

    # publish_version() safely swaps published from v1 to v2
    publish_version(tt_db, v2.id, actor_id=1)
    tt_db.commit()
    assert tt_db.get(TTVersion, v1.id).status == "draft"
    assert tt_db.get(TTVersion, v2.id).status == "published"

    # Unpublish works
    unpublish_version(tt_db, v2.id)
    tt_db.commit()
    assert tt_db.get(TTVersion, v2.id).status == "draft"

    # Publish blocked when violations exist
    bad_report = ValidationReport((Violation("room_clash", "Clash"),))
    v3, _ = save_solver_version(tt_db, term.id, solved, bad_report, seed=3)
    tt_db.commit()
    with pytest.raises(ValueError, match="violation"):
        publish_version(tt_db, v3.id, actor_id=1)


def test_cascade_deletes_and_startup_running_job_recovery(tt_db) -> None:
    term = _seed_small_term(tt_db)
    data = load_term_import_data(tt_db, term.id)
    solved = solve(data, SolveOptions(time_limit_seconds=5, random_seed=1))
    report = validate(data, solved.placements)
    v1, _ = save_solver_version(tt_db, term.id, solved, report, seed=1)

    job = TTGenerationJob(term_id=term.id, schedule_type="class", status="running")
    tt_db.add(job)
    tt_db.commit()

    marked = mark_running_jobs_failed(tt_db)
    tt_db.commit()
    assert marked == 1
    assert tt_db.get(TTGenerationJob, job.id).status == "failed"

    # Deleting term cascades versions, placed sessions, offerings, jobs
    tt_db.delete(term)
    tt_db.commit()
    assert list(tt_db.scalars(select(TTVersion))) == []
    assert list(tt_db.scalars(select(TTPlacedSession))) == []
    assert list(tt_db.scalars(select(TTViolation))) == []
    assert list(tt_db.scalars(select(TTGenerationJob))) == []
