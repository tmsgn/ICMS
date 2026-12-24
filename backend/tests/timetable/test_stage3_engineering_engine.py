"""Comprehensive Stage 3 tests for multi-faculty engineering class engine gaps (1-9).

Covers:
1. Alembic migration 0009 -> 0010 -> 0009 -> 0010 (SQLite + PG16) with backfill preservation.
2. Saturday teaching (working_days 1..6).
3. 1-period sessions & cross-band sessions in band_mode=True.
4. Per-student-group one_lab_per_half_day (lab_mix).
5. Parallel rotating G1/G2 labs (parallel_lab_key).
6. Multi-type rooms (room_types).
7. Section-level Reserved blocked slots (reserved_slots).
8. Per-faculty / per-term period time labels (3:50-4:40 vs 3:50-4:30).
9. Multiple home rooms per section (home_rooms).
10. 'prac' session type & instructor_attends_lab (default True vs False with TA).
11. Exhaustive feasibility-vs-validator equivalence across Stage 3 rules.
12. AST purity across all files in engine/.
"""

from __future__ import annotations

import ast
import os
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from openpyxl import load_workbook
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.display import (
    RULE_LABELS,
    format_time_range,
    format_violation_message,
    rule_label,
)
from app.modules.timetable.engine.adjust import move_parallel_labs, move_session
from app.modules.timetable.engine.feasibility import check_candidate_fast, compute_feasible_moves
from app.modules.timetable.engine.keys import normalize_key
from app.modules.timetable.engine.models import (
    Course,
    ImportData,
    Placement,
    ReservedSlot,
    Room,
    Section,
    Session as EngineSession,
    Settings,
    Teacher,
    TimeBlock,
)
from app.modules.timetable.engine.rules import (
    is_lab_session,
    lab_mix_details,
    room_churn_metrics,
    room_fits,
    rooms_per_section,
    window_band_ok,
)
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import KINDS, validate
from app.modules.timetable.export import (
    _short_type,
    export_excel,
    export_pdf,
    section_cell_lines,
)
from app.modules.timetable.importer import read_workbook
from app.modules.timetable.importers import upsert_import_data_into_term
from app.modules.timetable.layout import block_label, build_day_grid, grid_to_matrix
from app.modules.timetable.models import TTOffering, TTRoom, TTSection, TTTerm
from app.modules.timetable.repository import load_term_import_data
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
ENGINE_DIR = BACKEND_DIR / "app" / "modules" / "timetable" / "engine"
FORBIDDEN_IMPORTS = {"fastapi", "sqlalchemy", "openpyxl", "reportlab", "starlette"}
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _standard_blocks(*, p3_label: str = "3:50-4:30") -> tuple[TimeBlock, ...]:
    return (
        TimeBlock("P1", 480, 540, "teaching", 2, 1, "2:00-2:50"),
        TimeBlock("P2", 540, 600, "teaching", 3, 1, "2:55-3:45"),
        TimeBlock("P3", 600, 660, "teaching", 4, 2, p3_label),
        TimeBlock("P4", 660, 720, "teaching", 5, 2, "4:35-5:25"),
        TimeBlock("P5", 720, 780, "teaching", 6, 2, "5:30-6:20"),
        TimeBlock("LUNCH", 780, 840, "lunch", 7, None, "6:30-7:30"),
        TimeBlock("P6", 840, 900, "teaching", 8, 3, "7:35-8:25"),
        TimeBlock("P7", 900, 960, "teaching", 9, 3, "8:30-9:20"),
        TimeBlock("P8", 960, 1020, "teaching", 10, 4, "9:25-10:15"),
        TimeBlock("P9", 1020, 1080, "teaching", 11, 4, "10:20-11:10"),
        TimeBlock("P10", 1080, 1140, "teaching", 12, 4, "11:15-12:05"),
    )


def _alembic_cfg(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _wb_bytes(modifier) -> bytes:
    wb = load_workbook(BytesIO(template_bytes()))
    modifier(wb)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


@pytest.fixture
def api_env(tmp_path: Path):
    db_file = tmp_path / "tt_s3.db"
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
        fac = get_or_create_default_faculty(db)
        u_off = User(
            username="s3_officer",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=ROLE_TIMETABLE_OFFICER,
            faculty_id=fac.id,
            is_active=True,
        )
        u_adm = User(
            username="s3_admin",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=ROLE_ADMIN,
            faculty_id=None,
            is_active=True,
        )
        db.add_all([u_off, u_adm])
        db.commit()
        db.refresh(u_off)
        db.refresh(u_adm)
        yield (
            db,
            SyncASGIClient(app),
            {"Authorization": f"Bearer {create_access_token(u_off)}"},
            {"Authorization": f"Bearer {create_access_token(u_adm)}"},
        )
    finally:
        db.close()
        eng.dispose()


# ------------------------------------------------------------------ 0. AST Purity & Rule Labels


def test_engine_ast_purity_all_files() -> None:
    py_files = sorted(ENGINE_DIR.rglob("*.py"))
    assert py_files
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in FORBIDDEN_IMPORTS, (path, alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in FORBIDDEN_IMPORTS, (path, node.module)


def test_new_validator_kinds_and_rule_labels() -> None:
    assert "parallel_lab" in KINDS
    assert "section_reserved" in KINDS
    assert RULE_LABELS["parallel_lab"] == "Parallel labs must run at the same time"
    assert RULE_LABELS["section_reserved"] == "Overlaps section reserved slot"
    assert rule_label("parallel_lab") == "Parallel labs must run at the same time"
    assert rule_label("section_reserved") == "Overlaps section reserved slot"


# ------------------------------------------------------------------ 1. Migration Round-Trip (SQLite & PG16)


def _run_migration_roundtrip(db_url: str, *, is_sqlite: bool) -> None:
    cfg = _alembic_cfg(db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0009_campus_shared_resources")

    eng = build_engine(db_url)
    try:
        with eng.begin() as conn:
            # Clean any leftover rows in PG test DB
            if not is_sqlite:
                conn.execute(text("TRUNCATE TABLE tt_terms, tt_departments, faculties RESTART IDENTITY CASCADE"))
                conn.execute(text("TRUNCATE TABLE tt_campus_rooms, tt_campus_lecturers RESTART IDENTITY CASCADE"))
            conn.execute(
                text(
                    "INSERT INTO faculties (code, name, short_name, is_active, created_at) "
                    "VALUES ('ENG', 'Civil Engineering', 'Civil', TRUE, CURRENT_TIMESTAMP)"
                )
            )
            fac_id = int(conn.execute(text("SELECT id FROM faculties WHERE code='ENG'")).scalar_one())
            conn.execute(
                text(
                    "INSERT INTO tt_terms (faculty_id, name, academic_year, semester, working_days, default_settings, created_at, updated_at) "
                    "VALUES (:fid, 'Mig Term', '2019', 'I', :wd, :ds, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"fid": fac_id, "wd": "[1,2,3,4,5]", "ds": "{}"},
            )
            term_id = int(conn.execute(text("SELECT id FROM tt_terms WHERE name='Mig Term'")).scalar_one())
            conn.execute(
                text(
                    "INSERT INTO tt_campus_rooms (canonical_code, code, display_name, building, capacity, room_type, features, created_at, updated_at) "
                    "VALUES ('HALL2A', 'HALL-2A', 'Hall 2A', 'B2', 80, 'lecture_hall', '[]', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            cr_id = int(conn.execute(text("SELECT id FROM tt_campus_rooms WHERE canonical_code='HALL2A'")).scalar_one())
            conn.execute(
                text(
                    "INSERT INTO tt_rooms (term_id, code, display_name, building, capacity, room_type, is_lab, has_projector, features, campus_room_id) "
                    "VALUES (:tid, 'HALL-2A', 'Hall 2A', 'B2', 80, 'lecture_hall', FALSE, FALSE, '[]', :cid)"
                ),
                {"tid": term_id, "cid": cr_id},
            )
            rm_id = int(conn.execute(text("SELECT id FROM tt_rooms WHERE code='HALL-2A'")).scalar_one())
            conn.execute(
                text(
                    "INSERT INTO tt_departments (faculty_id, code, name) VALUES (:fid, 'CE', 'Civil Eng')"
                ),
                {"fid": fac_id},
            )
            dept_id = int(conn.execute(text("SELECT id FROM tt_departments WHERE code='CE'")).scalar_one())
            conn.execute(
                text(
                    "INSERT INTO tt_sections (term_id, department_id, code, display_name, program, year_of_study_label, year, enrollment, group1_enrollment, group2_enrollment, home_room_id) "
                    "VALUES (:tid, :did, 'CE-2A', 'CE 2A', 'Civil', '2', 2, 60, 30, 30, :rid)"
                ),
                {"tid": term_id, "did": dept_id, "rid": rm_id},
            )
            conn.execute(
                text(
                    "INSERT INTO tt_courses (term_id, code, name) VALUES (:tid, 'CE201', 'Statics')"
                ),
                {"tid": term_id},
            )
            cid = int(conn.execute(text("SELECT id FROM tt_courses WHERE code='CE201'")).scalar_one())
            conn.execute(
                text(
                    "INSERT INTO tt_offerings (term_id, course_id, code, name, session_type, is_lab, weekly_frequency, consecutive_periods, scope, min_capacity, required_room_type, required_features, pair_key) "
                    "VALUES (:tid, :cid, 'CE201-LEC', 'Statics', 'lecture', FALSE, 1, 2, 'whole_section', 60, 'lecture_hall', '[]', '')"
                ),
                {"tid": term_id, "cid": cid},
            )

        # Upgrade to 0010 and verify backfill
        command.upgrade(cfg, "0010_class_engine_gaps")
        with eng.connect() as conn:
            rm_types = conn.execute(text("SELECT room_types FROM tt_rooms WHERE code='HALL-2A'")).scalar_one()
            crm_types = conn.execute(text("SELECT room_types FROM tt_campus_rooms WHERE canonical_code='HALL2A'")).scalar_one()
            hr_codes = conn.execute(text("SELECT home_room_codes FROM tt_sections WHERE code='CE-2A'")).scalar_one()
            res_slots = conn.execute(text("SELECT reserved_slots FROM tt_sections WHERE code='CE-2A'")).scalar_one()
            t_roles = conn.execute(text("SELECT teacher_roles FROM tt_offerings WHERE code='CE201-LEC'")).scalar_one()
            attends = conn.execute(text("SELECT instructor_attends_lab FROM tt_offerings WHERE code='CE201-LEC'")).scalar_one()

            import json as _json
            norm = lambda v: _json.loads(v) if isinstance(v, str) else v
            assert norm(rm_types) == ["lecture_hall"]
            assert norm(crm_types) == ["lecture_hall"]
            assert norm(hr_codes) == ["HALL-2A"]
            assert norm(res_slots) == []
            assert norm(t_roles) == {}
            assert bool(attends) is True

            if is_sqlite:
                fk_state = conn.execute(text("PRAGMA foreign_keys")).scalar_one()
                assert int(fk_state) == 1

        # Downgrade back to 0009 and verify columns removed & data preserved
        command.downgrade(cfg, "0009_campus_shared_resources")
        insp = inspect(eng)
        assert "room_types" not in {c["name"] for c in insp.get_columns("tt_rooms")}
        assert "room_types" not in {c["name"] for c in insp.get_columns("tt_campus_rooms")}
        assert "home_room_codes" not in {c["name"] for c in insp.get_columns("tt_sections")}
        assert "reserved_slots" not in {c["name"] for c in insp.get_columns("tt_sections")}
        off_cols = {c["name"] for c in insp.get_columns("tt_offerings")}
        assert "parallel_lab_key" not in off_cols
        assert "teacher_roles" not in off_cols
        assert "instructor_attends_lab" not in off_cols
        with eng.connect() as conn:
            assert conn.execute(text("SELECT code FROM tt_rooms WHERE code='HALL-2A'")).scalar_one() == "HALL-2A"
            assert conn.execute(text("SELECT code FROM tt_sections WHERE code='CE-2A'")).scalar_one() == "CE-2A"
            if is_sqlite:
                assert int(conn.execute(text("PRAGMA foreign_keys")).scalar_one()) == 1

        # Re-upgrade cleanly to 0010
        command.upgrade(cfg, "0010_class_engine_gaps")
        insp2 = inspect(eng)
        assert "room_types" in {c["name"] for c in insp2.get_columns("tt_rooms")}
        assert "instructor_attends_lab" in {c["name"] for c in insp2.get_columns("tt_offerings")}
    finally:
        eng.dispose()


def test_migration_0010_roundtrip_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_s3.db"
    _run_migration_roundtrip(f"sqlite:///{db_file.as_posix()}", is_sqlite=True)


@pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="PostgreSQL migration test runs only when TEST_DATABASE_URL is set",
)
def test_migration_0010_roundtrip_postgres() -> None:
    _run_migration_roundtrip(os.environ["TEST_DATABASE_URL"], is_sqlite=False)


# ------------------------------------------------------------------ 2. Capability 1: Saturday (1..6)


def test_capability1_saturday_end_to_end(api_env) -> None:
    _db, client, hdr, _adm = api_env
    # Reject Sunday (7)
    r_bad = client.post("/timetable/terms", headers=hdr, json={"name": "Bad Sun", "working_days": [1, 2, 7]})
    assert r_bad.status_code == 422

    # Create term with Saturday (1..6)
    r_ok = client.post("/timetable/terms", headers=hdr, json={"name": "Civil Sat Term", "working_days": [1, 2, 3, 4, 5, 6]})
    assert r_ok.status_code == 201
    tid = r_ok.json()["id"]
    assert r_ok.json()["working_days"] == [1, 2, 3, 4, 5, 6]

    # Patch working_days via settings API
    r_patch = client.request("PATCH", f"/timetable/terms/{tid}/settings", headers=hdr, json={"working_days": [1, 2, 3, 4, 5]})
    assert r_patch.status_code == 200
    assert r_patch.json()["settings"]["working_days"] == [1, 2, 3, 4, 5]
    r_patch_sat = client.request("PATCH", f"/timetable/terms/{tid}/settings", headers=hdr, json={"working_days": [1, 2, 3, 4, 5, 6]})
    assert r_patch_sat.status_code == 200
    assert r_patch_sat.json()["settings"]["working_days"] == [1, 2, 3, 4, 5, 6]

    # Engine solve places session on Saturday when working_days=(6,)
    blocks = _standard_blocks()
    data = ImportData(
        settings=Settings("Sat Only", (6,), solver_time_limit_seconds=5, ethiopian_time_labels=True),
        time_blocks=blocks,
        teachers={normalize_key("Eng T1"): Teacher("Eng T1", "", (6,), None, None, None, None, 2)},
        rooms={normalize_key("R1"): Room("R1", "", 60, "lecture_hall", (), 2)},
        sections={normalize_key("CE-1A"): Section("CE-1A", "Civil", "CE", 1, 50, 25, 25, 2)},
        courses={normalize_key("CE101"): Course("CE101", "Drawing", 3, 2)},
        sessions=(EngineSession("S1", "CE101", "Drawing", "lecture", 1, 2, "whole_section", ("CE-1A",), None, ("Eng T1",), 50, "lecture_hall", (), 2),),
    )
    res = solve(data, SolveOptions(time_limit_seconds=5))
    assert res.status in {"OPTIMAL", "FEASIBLE"}
    assert res.placements[0].day == 6
    assert validate(data, res.placements).ok
    grid = build_day_grid(data, "CE-1A", res.placements, kind="section", header_section="CE-1A", lines_fn=lambda d, s, p: [s.name])
    assert grid.columns == ("Saturday",)


# ------------------------------------------------------------------ 3. Capability 2: 1-hr & Cross-Band


def test_capability2_single_period_and_cross_band_in_band_mode(api_env) -> None:
    blocks = _standard_blocks()
    base_teachers = {normalize_key("T1"): Teacher("T1", "", (1,), None, None, None, None, 2)}
    base_rooms = {normalize_key("R1"): Room("R1", "", 60, "lecture_hall", (), 2)}
    base_secs = {normalize_key("CE-2A"): Section("CE-2A", "CE", "CE", 2, 50, 25, 25, 2)}
    base_courses = {normalize_key("C1"): Course("C1", "Hydrology", 2, 2)}

    # 1-period session at P2 (index 1, mid-band) allowed when allow_single_period_in_band_mode=True
    s_1p = EngineSession("H-1P", "C1", "Hydrology Tut", "tutorial", 1, 1, "whole_section", ("CE-2A",), None, ("T1",), 40, "lecture_hall", (), 2)
    settings_allow1 = Settings("B1", (1,), band_mode=True, allow_single_period_in_band_mode=True, allow_cross_band_sessions=False)
    settings_strict = Settings("B2", (1,), band_mode=True, allow_single_period_in_band_mode=False, allow_cross_band_sessions=False)
    assert window_band_ok(blocks, 1, 1, settings_allow1) is True
    assert window_band_ok(blocks, 1, 1, settings_strict) is False

    data_1p = ImportData(settings_allow1, blocks, base_teachers, base_rooms, base_secs, base_courses, (s_1p,))
    p_1p = (Placement("H-1P", 0, 1, 540, 600, "R1"),)  # P2
    assert validate(data_1p, p_1p).ok
    assert validate(replace(data_1p, settings=settings_strict), p_1p).count("band") == 1

    # Cross-band P2-P3 (540..660, crosses band 1 -> band 2, still never crosses lunch!)
    s_2p = EngineSession("H-2P", "C1", "Hydrology", "lecture", 1, 2, "whole_section", ("CE-2A",), None, ("T1",), 40, "lecture_hall", (), 2)
    settings_cross = Settings("B3", (1,), band_mode=True, allow_single_period_in_band_mode=True, allow_cross_band_sessions=True)
    p_cross = (Placement("H-2P", 0, 1, 540, 660, "R1"),)  # P2-P3
    data_strict2 = ImportData(settings_allow1, blocks, base_teachers, base_rooms, base_secs, base_courses, (s_2p,))
    assert validate(data_strict2, p_cross).count("band") == 1
    assert validate(replace(data_strict2, settings=settings_cross), p_cross).ok
    # Lunch crossing still rejected even with allow_cross_band_sessions=True
    p_lunch = (Placement("H-2P", 0, 1, 720, 840, "R1"),)  # P5-LUNCH
    assert validate(replace(data_strict2, settings=settings_cross), p_lunch).count("lunch") >= 1

    # API settings round-trip
    _db, client, hdr, _adm = api_env
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Band Flex Term"}).json()["id"]
    g = client.get(f"/timetable/terms/{tid}/settings", headers=hdr).json()["settings"]
    assert g["allow_single_period_in_band_mode"] is True
    assert g["allow_cross_band_sessions"] is False
    p = client.request(
        "PATCH",
        f"/timetable/terms/{tid}/settings",
        headers=hdr,
        json={"band_mode": True, "allow_single_period_in_band_mode": True, "allow_cross_band_sessions": True},
    ).json()["settings"]
    assert p["allow_cross_band_sessions"] is True


# ------------------------------------------------------------------ 4. Capability 3: Per-Group lab_mix


def test_capability3_per_group_lab_mix() -> None:
    blocks = _standard_blocks()[:5]  # single morning half-day only!
    data = ImportData(
        settings=Settings("Group LabMix", (1,), solver_time_limit_seconds=5, one_lab_per_half_day=True),
        time_blocks=blocks,
        teachers={
            normalize_key("T1"): Teacher("T1", "", (1,), None, None, None, None, 2),
            normalize_key("T2"): Teacher("T2", "", (1,), None, None, None, None, 3),
        },
        rooms={
            normalize_key("L1"): Room("L1", "", 30, "lab", (), 2),
            normalize_key("L2"): Room("L2", "", 30, "lab", (), 3),
        },
        sections={normalize_key("CE-2A"): Section("CE-2A", "CE", "CE", 2, 60, 30, 30, 2)},
        courses={
            normalize_key("A"): Course("A", "Soil Lab", 1, 2),
            normalize_key("B"): Course("B", "Concrete Lab", 1, 3),
        },
        sessions=(
            EngineSession("A-G1", "A", "Soil Lab", "lab", 1, 2, "group", ("CE-2A",), "G1", ("T1",), 25, "lab", (), 2),
            EngineSession("B-G2", "B", "Concrete Lab", "lab", 1, 2, "group", ("CE-2A",), "G2", ("T2",), 25, "lab", (), 3),
        ),
    )
    # Course A (G1) + Course B (G2) in SAME half-day -> VALID!
    res = solve(data, SolveOptions(time_limit_seconds=5))
    assert res.status in {"OPTIMAL", "FEASIBLE"}, res.diagnostics
    assert validate(data, res.placements).ok
    assert lab_mix_details(data, res.placements) == []

    # Two labs for G1 in same half-day -> REJECTED!
    data_2g1 = replace(
        data,
        sessions=(
            data.sessions[0],
            replace(data.sessions[1], group="G1"),
        ),
    )
    p_2g1 = (
        Placement("A-G1", 0, 1, 480, 600, "L1"),
        Placement("B-G2", 0, 1, 600, 720, "L2"),
    )
    rep = validate(data_2g1, p_2g1)
    assert rep.count("lab_mix") == 1
    assert "G1" in rep.messages("lab_mix")[0]


# ------------------------------------------------------------------ 5. Capability 4: parallel_lab_key


def test_capability4_parallel_rotating_labs() -> None:
    blocks = _standard_blocks()
    data = ImportData(
        settings=Settings("Parallel Labs", (1, 2), solver_time_limit_seconds=5),
        time_blocks=blocks,
        teachers={
            normalize_key("T1"): Teacher("T1", "", (1, 2), None, None, None, None, 2),
            normalize_key("T2"): Teacher("T2", "", (1, 2), None, None, None, None, 3),
        },
        rooms={
            normalize_key("SOIL-LAB"): Room("SOIL-LAB", "", 30, "soil_lab", (), 2),
            normalize_key("CONC-LAB"): Room("CONC-LAB", "", 30, "conc_lab", (), 3),
        },
        sections={normalize_key("CE-3A"): Section("CE-3A", "CE", "CE", 3, 60, 30, 30, 2)},
        courses={
            normalize_key("A"): Course("A", "Soil Lab", 1, 2),
            normalize_key("B"): Course("B", "Concrete Lab", 1, 3),
        },
        sessions=(
            EngineSession("A-G1", "A", "Soil Lab", "lab", 1, 2, "group", ("CE-3A",), "G1", ("T1",), 25, "soil_lab", (), 2, parallel_lab_key="ROT-1"),
            EngineSession("B-G2", "B", "Concrete Lab", "lab", 1, 2, "group", ("CE-3A",), "G2", ("T2",), 25, "conc_lab", (), 3, parallel_lab_key="ROT-1"),
        ),
    )
    res = solve(data, SolveOptions(time_limit_seconds=5))
    assert res.status in {"OPTIMAL", "FEASIBLE"}, res.diagnostics
    assert validate(data, res.placements).ok
    p_a, p_b = sorted(res.placements, key=lambda p: p.session_code)
    assert (p_a.day, p_a.start, p_a.end) == (p_b.day, p_b.start, p_b.end)
    assert p_a.room_code != p_b.room_code

    # Desynchronizing one half triggers parallel_lab violation
    bad_move = move_session(data, res.placements, session_code="A-G1", day=2, start_block="P6", room_code="SOIL-LAB")
    assert "parallel_lab" in bad_move.violation_kinds

    # Feasibility blocks desynchronized slot with parallel_lab
    ok_fast, reasons_fast = check_candidate_fast(
        data, res.placements, session_code="A-G1", day=2, start_block="P6", room_code="SOIL-LAB"
    )
    assert not ok_fast
    assert any(r.kind == "parallel_lab" for r in reasons_fast)

    # Atomic move_parallel_labs succeeds with 0 violations
    ok_par = move_parallel_labs(data, res.placements, session_code="A-G1", day=2, start_block="P6", room_code="SOIL-LAB")
    assert ok_par.ok, ok_par.report.as_dict()


# ------------------------------------------------------------------ 6. Capability 5: multi-type rooms


def test_capability5_multi_type_rooms(api_env) -> None:
    room = Room("KOREA-LAB", "Main", 60, "computer_lab", ("PROJECTOR",), 2, room_types=("computer_lab", "lecture_hall"))
    s_lab = EngineSession("S-L", "C1", "Lab", "lab", 1, 2, "whole_section", ("SE-1A",), None, ("T1",), 50, "computer_lab", (), 2)
    s_lec = EngineSession("S-H", "C2", "Lec", "lecture", 1, 2, "whole_section", ("SE-1A",), None, ("T1",), 50, "lecture_hall", (), 3)
    s_wet = EngineSession("S-W", "C3", "Wet", "lab", 1, 2, "whole_section", ("SE-1A",), None, ("T1",), 50, "wet_lab", (), 4)
    assert room_fits(room, s_lab) is True
    assert room_fits(room, s_lec) is True
    assert room_fits(room, s_wet) is False

    # API POST/GET /timetable/terms/{id}/rooms preserves multi-type room_types
    _db, client, hdr, _adm = api_env
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "MultiType Room Term"}).json()["id"]
    r_up = client.post(
        f"/timetable/terms/{tid}/rooms",
        headers=hdr,
        json={
            "code": "KOREA-LAB",
            "capacity": 60,
            "room_type": "computer_lab",
            "room_types": ["computer_lab", "lecture_hall"],
        },
    )
    assert r_up.status_code == 200
    assert r_up.json()["room_types"] == ["computer_lab", "lecture_hall"]
    listed = client.get(f"/timetable/terms/{tid}/rooms", headers=hdr).json()
    assert listed[0]["room_types"] == ["computer_lab", "lecture_hall"]


# ------------------------------------------------------------------ 7. Capability 6: reserved_slots


def test_capability6_section_reserved_slots() -> None:
    blocks = _standard_blocks()
    res_slot = ReservedSlot(day=1, start=480, end=660, label="Lab Prep")  # Mon P1-P3
    sec = Section("CE-4A", "CE", "CE", 4, 40, 20, 20, 2, reserved_slots=(res_slot,))
    data = ImportData(
        settings=Settings("Reserved", (1,), solver_time_limit_seconds=5),
        time_blocks=blocks,
        teachers={normalize_key("T1"): Teacher("T1", "", (1,), None, None, None, None, 2)},
        rooms={normalize_key("R1"): Room("R1", "", 60, "lecture_hall", (), 2)},
        sections={normalize_key("CE-4A"): sec},
        courses={normalize_key("C1"): Course("C1", "Hydraulics", 3, 2)},
        sessions=(EngineSession("H1", "C1", "Hydraulics", "lecture", 1, 2, "whole_section", ("CE-4A",), None, ("T1",), 40, "lecture_hall", (), 2),),
    )
    res = solve(data, SolveOptions(time_limit_seconds=5))
    assert res.status in {"OPTIMAL", "FEASIBLE"}
    assert validate(data, res.placements).ok
    assert res.placements[0].start >= 660

    # Overlapping placement rejected by validator & feasibility
    bad = (Placement("H1", 0, 1, 480, 600, "R1"),)
    rep = validate(data, bad)
    assert rep.count("section_reserved") == 1
    assert "Lab Prep" in rep.messages("section_reserved")[0]

    ok_fast, reasons = check_candidate_fast(data, res.placements, session_code="H1", day=1, start_block="P1", room_code="R1")
    assert not ok_fast
    assert any(r.kind == "section_reserved" and "Lab Prep" in r.message for r in reasons)

    # Layout + Excel + PDF render "Lab Prep"
    grid = build_day_grid(data, "CE-4A", res.placements, kind="section", header_section="CE-4A", lines_fn=lambda d, s, p: [s.name])
    reserved_cells = [c for c in grid.cells if c.kind == "reserved"]
    assert len(reserved_cells) == 1
    assert reserved_cells[0].label == "Lab Prep"
    assert reserved_cells[0].rowspan == 3
    matrix, _merges = grid_to_matrix(grid, header_rows=2)
    assert matrix[2][1] == ["Lab Prep"]

    xlsx = export_excel(data, res.placements)
    wb = load_workbook(BytesIO(xlsx))
    ws = wb["CE-4A"]
    all_vals = [str(cell.value or "") for row in ws.iter_rows() for cell in row]
    assert any("Lab Prep" in v for v in all_vals)
    pdf = export_pdf(data, res.placements)
    assert pdf.startswith(b"%PDF")


# ------------------------------------------------------------------ 8. Capability 7: per-term period times


def test_capability7_per_term_period_times_preserve_computing() -> None:
    blocks_eng = _standard_blocks(p3_label="3:50-4:40")
    blocks_comp = _standard_blocks(p3_label="3:50-4:30")
    data_eng = ImportData(Settings("Eng", (1,), ethiopian_time_labels=True), blocks_eng, {}, {}, {}, {}, ())
    data_comp = ImportData(Settings("Comp", (1,), ethiopian_time_labels=True), blocks_comp, {}, {}, {}, {}, ())

    assert block_label(data_eng, blocks_eng[2]) == "3:50-4:40"
    assert format_time_range(data_eng, 600, 660) == "3:50-4:40 EC"
    assert "3:50-4:40 EC" in format_violation_message("Room X clash on Day 1 at 10:00-11:00 (P3).", data_eng)

    assert block_label(data_comp, blocks_comp[2]) == "3:50-4:30"
    assert format_time_range(data_comp, 600, 660) == "3:50-4:30 EC"
    assert "3:50-4:30 EC" in format_violation_message("Room X clash on Day 1 at 10:00-11:00 (P3).", data_comp)


# ------------------------------------------------------------------ 9. Capability 8: multiple home_rooms


def test_capability8_multiple_home_rooms() -> None:
    blocks = _standard_blocks()
    sec = Section("CE-2B", "CE", "CE", 2, 50, 25, 25, 2, home_room="HALL-2A", home_rooms=("HALL-2A", "NDB-5"))
    data = ImportData(
        settings=Settings("Multi Home", (1, 2)),
        time_blocks=blocks,
        teachers={normalize_key("T1"): Teacher("T1", "", (1, 2), None, None, None, None, 2)},
        rooms={
            normalize_key("HALL-2A"): Room("HALL-2A", "", 60, "lecture_hall", (), 2),
            normalize_key("NDB-5"): Room("NDB-5", "", 60, "lecture_hall", (), 3),
            normalize_key("FAR-9"): Room("FAR-9", "", 60, "lecture_hall", (), 4),
        },
        sections={normalize_key("CE-2B"): sec},
        courses={normalize_key("C1"): Course("C1", "Mechanics", 3, 2)},
        sessions=(EngineSession("M1", "C1", "Mechanics", "lecture", 2, 2, "whole_section", ("CE-2B",), None, ("T1",), 50, "lecture_hall", (), 2),),
    )
    placements = (
        Placement("M1", 0, 1, 480, 600, "HALL-2A"),
        Placement("M1", 1, 2, 480, 600, "NDB-5"),
    )
    churn = room_churn_metrics(data, placements)
    assert churn["non_home_room_sessions"] == 0
    rows = rooms_per_section(data, placements)
    assert rows[0]["home_rooms"] == ["HALL-2A", "NDB-5"]
    assert rows[0]["uses_home_room"] is True

    # Moving occurrence 1 from NDB-5 to HALL-2A or staying in NDB-5 reports is_home_room=True & not leaves_home_room
    feas = compute_feasible_moves(data, placements, session_code="M1", occurrence=1, include_swaps=False)
    slot = next(s for s in feas.slots if s.day == 2 and s.start_block == "P1")
    by_r = {r.room_code: r for r in slot.valid_rooms}
    assert by_r["HALL-2A"].is_home_room is True
    assert by_r["NDB-5"].is_home_room is True
    assert by_r["FAR-9"].is_home_room is False
    assert by_r["FAR-9"].quality_delta.leaves_home_room is True


# ------------------------------------------------------------------ 10. Capability 9: prac & TA booking


def test_capability9_prac_and_instructor_attends_lab() -> None:
    blocks = _standard_blocks()[:4]  # P1..P4 only -> forces overlap if allowed
    sec_a = Section("WR-1A", "WR", "WR", 1, 30, 15, 15, 2)
    sec_b = Section("WR-1B", "WR", "WR", 1, 30, 15, 15, 3)
    teachers = {
        normalize_key("Inst A"): Teacher("Inst A", "", (1,), None, None, None, None, 2),
        normalize_key("TA One"): Teacher("TA One", "", (1,), None, None, None, None, 3),
    }
    rooms = {
        normalize_key("LH-1"): Room("LH-1", "", 40, "lecture_hall", (), 2),
        normalize_key("PRAC-1"): Room("PRAC-1", "", 40, "lab", (), 3),
    }
    courses = {
        normalize_key("C1"): Course("C1", "Fluid Mechanics", 3, 2),
        normalize_key("C2"): Course("C2", "Hydrology", 3, 3),
    }
    prac_no_inst = EngineSession(
        "FM-PRAC", "C1", "Fluid Mechanics Prac", "prac", 1, 4, "whole_section", ("WR-1A",), None,
        ("Inst A", "TA One"), 30, "lab", (), 2,
        teacher_roles=(("Inst A", "instructor"), ("TA One", "ta")),
        instructor_attends_lab=False,
    )
    lec_same_inst = EngineSession(
        "HY-LEC", "C2", "Hydrology", "lecture", 1, 4, "whole_section", ("WR-1B",), None,
        ("Inst A",), 30, "lecture_hall", (), 3,
    )
    assert is_lab_session(prac_no_inst) is True
    assert _short_type(prac_no_inst) == "Prac"

    # instructor_attends_lab=False -> Inst A can teach HY-LEC at the same time as TA-led FM-PRAC!
    data_free = ImportData(Settings("TA Lab", (1,), solver_time_limit_seconds=5), blocks, teachers, rooms, {normalize_key("WR-1A"): sec_a, normalize_key("WR-1B"): sec_b}, courses, (prac_no_inst, lec_same_inst))
    res_free = solve(data_free, SolveOptions(time_limit_seconds=5))
    assert res_free.status in {"OPTIMAL", "FEASIBLE"}, res_free.diagnostics
    assert validate(data_free, res_free.placements).ok
    # Display on section schedule still shows BOTH Inst A and TA One!
    lines = section_cell_lines(data_free, prac_no_inst, res_free.placements[0], sec_a)
    assert "Prac" in lines
    assert "Inst A" in lines[-1] and "TA One" in lines[-1]
    # Teacher PDF export succeeds without GridCollision!
    from app.modules.timetable.export import ExportOptions
    assert export_pdf(data_free, res_free.placements, ExportOptions(sections=True, teachers=True, rooms=True)).startswith(b"%PDF")

    # instructor_attends_lab=True (DEFAULT!) -> Inst A IS booked for full lab -> INFEASIBLE in 4 periods!
    prac_with_inst = replace(prac_no_inst, instructor_attends_lab=True)
    data_busy = replace(data_free, sessions=(prac_with_inst, lec_same_inst))
    res_busy = solve(data_busy, SolveOptions(time_limit_seconds=5))
    assert res_busy.status == "INFEASIBLE"


# ------------------------------------------------------------------ 11. Importer + DB Round-Trip


def test_importer_and_db_roundtrip_all_engineering_columns(api_env) -> None:
    db, _client, _hdr, _adm = api_env

    def _mod(wb) -> None:
        ws_set = wb["Settings"]
        ws_set.cell(row=3, column=2, value="1,2,3,4,5,6")  # working_days incl. Saturday
        ws_set.append(["allow_single_period_in_band_mode", "yes"])
        ws_set.append(["allow_cross_band_sessions", "yes"])
        ws_set.cell(row=5, column=2, value="yes")  # band_mode=yes
        # Custom P3 label 3:50-4:40
        wb["TimeBlocks"].cell(row=4, column=6, value="3:50-4:40")

        def _col(ws, name: str) -> int:
            for c_idx in range(1, ws.max_column + 1):
                if str(ws.cell(row=1, column=c_idx).value or "").strip().casefold() == name.casefold():
                    return c_idx
            new_idx = ws.max_column + 1
            ws.cell(row=1, column=new_idx, value=name)
            return new_idx

        ws_r = wb["Rooms"]
        ws_r.cell(row=2, column=_col(ws_r, "room_types"), value="lecture_hall, project_lab")
        ws_r.append(["LAB-3", "Eng Bld", 40, "project_lab", "GPU", "Lab 3", "project_lab"])

        ws_s = wb["Sections"]
        ws_s.cell(row=2, column=_col(ws_s, "home_room"), value="LH-1, LAB-1")
        ws_s.cell(row=2, column=_col(ws_s, "reserved_slots"), value="1:P1-P2(Lab Prep); 6:P4-P5(Reserved)")

        ws_t = wb["Teachers"]
        ws_t.append(["Eng TA 001", "Mr.", "1,2,3,4,5,6", None, None, 360, 1200])

        ws_ses = wb["Sessions"]
        c_pk = _col(ws_ses, "parallel_lab_key")
        c_tr = _col(ws_ses, "teacher_roles")
        c_att = _col(ws_ses, "instructor_attends_lab")
        # Change SE301-LAB-G1 / G2 to parallel rotating labs (different room types OK) with prac + TA!
        ws_ses.cell(row=3, column=4, value="prac")
        ws_ses.cell(row=3, column=10, value="Sara Tesfaye, Eng TA 001")
        ws_ses.cell(row=3, column=c_pk, value="ROT-1")
        ws_ses.cell(row=3, column=c_tr, value="Sara Tesfaye:instructor; Eng TA 001:ta")
        ws_ses.cell(row=3, column=c_att, value="no")
        ws_ses.cell(row=4, column=4, value="prac")
        ws_ses.cell(row=4, column=c_pk, value="ROT-1")
        ws_ses.cell(row=4, column=c_att, value="yes")

    parsed = read_workbook(BytesIO(_wb_bytes(_mod)))
    assert parsed.ok, [e.as_dict() for e in parsed.errors]
    assert parsed.data is not None
    d = parsed.data
    assert d.settings.working_days == (1, 2, 3, 4, 5, 6)
    assert d.settings.allow_single_period_in_band_mode is True
    assert d.settings.allow_cross_band_sessions is True
    assert d.rooms[normalize_key("LH-1")].effective_room_types == ("lecture_hall", "project_lab")
    assert d.sections[normalize_key("SE-3A")].effective_home_rooms == ("LH-1", "LAB-1")
    assert len(d.sections[normalize_key("SE-3A")].reserved_slots) == 2
    assert d.sections[normalize_key("SE-3A")].reserved_slots[0].label == "Lab Prep"

    # Persist into DB and reload via repository
    fac = get_or_create_default_faculty(db)
    term = TTTerm(faculty_id=fac.id, name="Eng RT Term", academic_year="2019", semester="I", working_days=[1, 2, 3, 4, 5], default_settings={})
    db.add(term)
    db.flush()
    upsert_import_data_into_term(db, term, d, provided_settings_keys=parsed.provided_settings_keys)
    db.commit()

    reloaded = load_term_import_data(db, term.id, include_external=False)
    assert reloaded.settings.working_days == (1, 2, 3, 4, 5, 6)
    assert reloaded.settings.allow_cross_band_sessions is True
    assert reloaded.time_blocks[2].label == "3:50-4:40"
    assert reloaded.rooms[normalize_key("LH-1")].effective_room_types == ("lecture_hall", "project_lab")
    assert reloaded.sections[normalize_key("SE-3A")].effective_home_rooms == ("LH-1", "LAB-1")
    assert len(reloaded.sections[normalize_key("SE-3A")].reserved_slots) == 2
    g1_sess = next(s for s in reloaded.sessions if s.code == "SE301-LAB-G1")
    assert g1_sess.parallel_lab_key == "ROT-1"
    assert g1_sess.instructor_attends_lab is False
    assert dict(g1_sess.teacher_roles)["Eng TA 001"] == "ta"


# ------------------------------------------------------------------ 12. Feasibility Equivalence


def test_feasibility_equivalence_with_all_stage3_features() -> None:
    blocks = _standard_blocks()
    data = ImportData(
        settings=Settings(
            "Stage3 Equiv",
            (1, 2, 6),  # includes Saturday
            solver_time_limit_seconds=10,
            band_mode=True,
            allow_single_period_in_band_mode=True,
            allow_cross_band_sessions=False,
            one_lab_per_half_day=True,
        ),
        time_blocks=blocks,
        teachers={
            normalize_key("Inst A"): Teacher("Inst A", "", (1, 2, 6), None, None, None, None, 2),
            normalize_key("TA 1"): Teacher("TA 1", "", (1, 2, 6), None, None, None, None, 3),
            normalize_key("TA 2"): Teacher("TA 2", "", (1, 2, 6), None, None, None, None, 4),
        },
        rooms={
            normalize_key("HALL-2A"): Room("HALL-2A", "", 60, "lecture_hall", (), 2),
            normalize_key("NDB-5"): Room("NDB-5", "", 60, "lecture_hall", (), 3),
            normalize_key("KOREA-LAB"): Room("KOREA-LAB", "", 60, "computer_lab", (), 4, room_types=("computer_lab", "lecture_hall")),
            normalize_key("PRAC-2"): Room("PRAC-2", "", 30, "computer_lab", (), 5),
        },
        sections={
            normalize_key("CE-3A"): Section(
                "CE-3A", "CE", "CE", 3, 60, 30, 30, 2,
                home_room="HALL-2A",
                home_rooms=("HALL-2A", "NDB-5"),
                reserved_slots=(ReservedSlot(day=1, start=480, end=600, label="Reserved"),),
            )
        },
        courses={
            normalize_key("C1"): Course("C1", "Statics", 3, 2),
            normalize_key("C2"): Course("C2", "CAD Prac", 1, 3),
            normalize_key("C3"): Course("C3", "GIS Prac", 1, 4),
            normalize_key("C4"): Course("C4", "Tut 1hr", 1, 5),
        },
        sessions=(
            EngineSession("LEC1", "C1", "Statics", "lecture", 1, 2, "whole_section", ("CE-3A",), None, ("Inst A",), 50, "lecture_hall", (), 2),
            EngineSession("TUT1", "C4", "Tut 1hr", "tutorial", 1, 1, "whole_section", ("CE-3A",), None, ("Inst A",), 50, "lecture_hall", (), 3),
            EngineSession(
                "PRAC-G1", "C2", "CAD Prac", "prac", 1, 2, "group", ("CE-3A",), "G1",
                ("Inst A", "TA 1"), 25, "computer_lab", (), 4,
                parallel_lab_key="ROT-X",
                teacher_roles=(("Inst A", "instructor"), ("TA 1", "ta")),
                instructor_attends_lab=False,
            ),
            EngineSession(
                "PRAC-G2", "C3", "GIS Prac", "prac", 1, 2, "group", ("CE-3A",), "G2",
                ("TA 2",), 25, "computer_lab", (), 5,
                parallel_lab_key="ROT-X",
            ),
        ),
    )
    res = solve(data, SolveOptions(time_limit_seconds=10))
    assert res.status in {"OPTIMAL", "FEASIBLE"}, res.diagnostics
    assert validate(data, res.placements).ok

    teaching_codes = [b.code for b in blocks if b.kind == "teaching"]
    for sess in data.sessions:
        for day in data.settings.working_days:
            for bcode in teaching_codes:
                for rcode in data.rooms:
                    fast_ok, fast_reasons = check_candidate_fast(
                        data, res.placements, session_code=sess.code, day=day, start_block=bcode, room_code=rcode
                    )
                    full = move_session(
                        data, res.placements, session_code=sess.code, day=day, start_block=bcode, room_code=rcode
                    )
                    assert fast_ok == full.ok, (
                        sess.code, day, bcode, rcode, fast_ok, fast_reasons, full.violation_kinds
                    )


# ------------------------------------------------------------------ 13. Multi-Faculty Custom Types & Global INFEASIBLE Diagnostics


def test_custom_faculty_room_types_no_allowlist_and_title_case(api_env) -> None:
    from app.modules.timetable.export import format_room_type

    assert format_room_type("electrical_lab") == "Electrical Lab"
    assert format_room_type("mechanical_workshop") == "Mechanical Workshop"
    assert format_room_type("chemical_process_lab") == "Chemical Process Lab"

    _db, client, _hdr, adm = api_env
    fac_r = client.post("/timetable/faculties", headers=adm, json={"code": "ELEC", "name": "Electrical Engineering"})
    assert fac_r.status_code in (200, 201), fac_r.text
    fac_id = fac_r.json()["id"]
    term_r = client.post("/timetable/terms", headers=adm, json={"name": "Elec Custom Term", "faculty_id": fac_id})
    assert term_r.status_code == 201
    tid = term_r.json()["id"]
    rm_r = client.post(
        f"/timetable/terms/{tid}/rooms",
        headers=adm,
        json={
            "code": "EL-WK-1",
            "capacity": 45,
            "room_type": "electrical_lab",
            "room_types": ["electrical_lab", "mechanical_workshop", "chemical_process_lab"],
        },
    )
    assert rm_r.status_code == 200
    assert rm_r.json()["room_types"] == ["electrical_lab", "mechanical_workshop", "chemical_process_lab"]


def test_class_solver_global_infeasible_names_external_blocking_faculties() -> None:
    from app.modules.timetable.engine.models import ExternalBooking

    blocks = _standard_blocks()[:2]  # Mon P1 (480-540), P2 (540-600) -> 2 periods total
    # Shared room R1 has P1 booked by Mechanical Engineering -> P2 is free (so every task has >=1 choice!)
    # Shared lecturer Prof Shared has P1 booked by Chemical Engineering -> P2 is free.
    # Two sessions each need 1 period -> globally INFEASIBLE in CP-SAT even though each task has >=1 choice!
    data = ImportData(
        settings=Settings("Elec Blocked", (1,), solver_time_limit_seconds=5),
        time_blocks=blocks,
        teachers={
            normalize_key("Prof Shared"): Teacher("Prof Shared", "", (1,), None, None, None, None, 2),
        },
        rooms={
            normalize_key("EL-SH-1"): Room("EL-SH-1", "", 40, "electrical_lab", (), 2),
            normalize_key("EL-SH-2"): Room("EL-SH-2", "", 40, "electrical_lab", (), 3),
        },
        sections={
            normalize_key("EE-1A"): Section("EE-1A", "EE", "EE", 1, 30, 15, 15, 2),
            normalize_key("EE-1B"): Section("EE-1B", "EE", "EE", 1, 30, 15, 15, 3),
        },
        courses={
            normalize_key("EE101"): Course("EE101", "Circuits", 2, 2),
            normalize_key("EE102"): Course("EE102", "Machines", 2, 3),
        },
        sessions=(
            EngineSession("E1", "EE101", "Circuits", "lab", 1, 1, "whole_section", ("EE-1A",), None, ("Prof Shared",), 25, "electrical_lab", (), 2),
            EngineSession("E2", "EE102", "Machines", "lab", 1, 1, "whole_section", ("EE-1B",), None, ("Prof Shared",), 25, "electrical_lab", (), 3),
        ),
        external_bookings=(
            ExternalBooking("room", "EL-SH-1", 1, 480, 540, "Mechanical Engineering", "class", "ME Lab"),
            ExternalBooking("teacher", "Prof Shared", 1, 480, 540, "Chemical Engineering", "class", "Chem Lec"),
        ),
    )
    res = solve(data, SolveOptions(time_limit_seconds=5))
    assert res.status == "INFEASIBLE"
    joined = "\n".join(res.diagnostics)
    assert "electrical_lab" in joined
    assert "EL-SH-1" in joined
    assert "Mechanical Engineering" in joined
    assert "Prof Shared" in joined
    assert "Chemical Engineering" in joined


def test_exam_solver_global_infeasible_names_external_blocking_faculties() -> None:
    from app.modules.timetable.engine.exam import (
        ExamExternalBooking,
        ExamImportData,
        ExamInvigilator,
        ExamItem,
        ExamRoom,
        ExamSection,
        ExamSettings,
        ExamSlot,
        solve_exams,
        solve_exams_joint,
    )

    # 1 day, 2 slots; Hall H1 blocked in S1 by Civil Engineering; Invigilator Inv1 blocked in S1 by Mechanical Engineering.
    # Two exams for the same invigilator -> each exam has >=1 legal slot (S2), globally INFEASIBLE in CP-SAT!
    data = ExamImportData(
        settings=ExamSettings("Chem Exams", ("Day 1",), solver_time_limit_seconds=5, exam_duration_minutes=90),
        slots=(
            ExamSlot("S1", "Morning", 0, 2, start_minute=510, duration_minutes=90),
            ExamSlot("S2", "Afternoon", 1, 3, start_minute=840, duration_minutes=90),
        ),
        rooms={
            normalize_key("H1"): ExamRoom("H1", "Main", 60, 2),
            normalize_key("H2"): ExamRoom("H2", "Main", 60, 3),
        },
        sections={
            normalize_key("CH-1A"): ExamSection("CH-1A", "Chemical", 1, 40, "CH 1A", 2),
            normalize_key("CH-1B"): ExamSection("CH-1B", "Chemical", 1, 40, "CH 1B", 3),
        },
        invigilators={
            normalize_key("Inv Shared"): ExamInvigilator("Inv Shared", ("Day 1",), 2),
        },
        exams=(
            ExamItem("EX1", "CH101", "Thermo", ("CH-1A",), "", ("Inv Shared",), 40, 2),
            ExamItem("EX2", "CH102", "Kinetics", ("CH-1B",), "", ("Inv Shared",), 40, 3),
        ),
        external_bookings=(
            ExamExternalBooking("room", "H1", "Day 1", 510, 600, "S1", "Civil Engineering", "exam", "Statics"),
            ExamExternalBooking("invigilator", "Inv Shared", "Day 1", 510, 600, "S1", "Mechanical Engineering", "exam", "Dynamics"),
        ),
    )
    for fn in (solve_exams, solve_exams_joint):
        res = fn(data)
        assert res.status == "INFEASIBLE"
        joined = "\n".join(res.diagnostics)
        assert "H1" in joined
        assert "Civil Engineering" in joined
        assert "Inv Shared" in joined
        assert "Mechanical Engineering" in joined


def test_exam_solver_global_infeasible_ethiopian_date_external_diagnostics() -> None:
    """Ethiopian-formatted exam dates must match canonical eth: keys in blocker diagnostics."""
    from app.modules.timetable.engine.exam import (
        ExamExternalBooking,
        ExamImportData,
        ExamInvigilator,
        ExamItem,
        ExamRoom,
        ExamSection,
        ExamSettings,
        ExamSlot,
        solve_exams,
        solve_exams_joint,
    )

    # Term uses "10/5/2019", external booking uses equivalent "10/05/2019"
    # (both canonicalize to "eth:2019-5-10"; raw normalize_key would NOT match!).
    data = ExamImportData(
        settings=ExamSettings("Eth Exam Blocked", ("10/5/2019",), solver_time_limit_seconds=5, exam_duration_minutes=90),
        slots=(
            ExamSlot("S1", "Morning", 0, 2, start_minute=510, duration_minutes=90),
            ExamSlot("S2", "Afternoon", 1, 3, start_minute=840, duration_minutes=90),
        ),
        rooms={
            normalize_key("EH1"): ExamRoom("EH1", "Main", 60, 2),
            normalize_key("EH2"): ExamRoom("EH2", "Main", 60, 3),
        },
        sections={
            normalize_key("EE-2A"): ExamSection("EE-2A", "Electrical", 2, 40, "EE 2A", 2),
            normalize_key("EE-2B"): ExamSection("EE-2B", "Electrical", 2, 40, "EE 2B", 3),
        },
        invigilators={
            normalize_key("Inv Eth"): ExamInvigilator("Inv Eth", ("10/5/2019",), 2),
        },
        exams=(
            ExamItem("EX1", "EE201", "Signals", ("EE-2A",), "", ("Inv Eth",), 40, 2),
            ExamItem("EX2", "EE202", "Control", ("EE-2B",), "", ("Inv Eth",), 40, 3),
        ),
        external_bookings=(
            ExamExternalBooking("room", "EH1", "10/05/2019", 510, 600, "S1", "Civil Engineering", "exam", "Statics"),
            ExamExternalBooking("invigilator", "Inv Eth", "10/05/2019", 510, 600, "S1", "Chemical Engineering", "exam", "Kinetics"),
        ),
    )
    for fn in (solve_exams, solve_exams_joint):
        res = fn(data)
        assert res.status == "INFEASIBLE"
        joined = "\n".join(res.diagnostics)
        assert "EH1" in joined, joined
        assert "Civil Engineering" in joined, joined
        assert "Inv Eth" in joined, joined
        assert "Chemical Engineering" in joined, joined
