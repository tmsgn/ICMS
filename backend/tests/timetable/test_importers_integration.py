"""T4 integration tests: core-integrated timetable importers, re-import semantics, and RBAC."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.imports import confirm_preview, create_preview
from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
import app.modules.timetable.importers  # noqa: F401 — registers timetable importers
from app.modules.timetable.importer import read_workbook
from app.modules.timetable.models import TTCourse, TTOffering, TTRoom, TTTeacher, TTTerm
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient

SAMPLE_REAL = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "sample_data"
    / "sample_input_real.xlsx"
)


def _xlsx(rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def imp_env(tmp_path: Path):
    db_file = tmp_path / "tt_imp.db"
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
        yield db, SyncASGIClient(app)
    finally:
        db.close()
        eng.dispose()


def test_anonymised_real_sample_imports_with_zero_errors() -> None:
    res = read_workbook(SAMPLE_REAL)
    assert res.ok, [i.as_dict() for i in res.errors][:5]
    assert res.data is not None
    assert len(res.data.sessions) == 386
    assert len(res.data.sections) == 30
    assert len(res.data.teachers) == 136
    assert len(res.data.rooms) == 39


def test_workbook_preview_then_commit_and_reimport_non_destructive(imp_env) -> None:
    db, _client = imp_env
    raw = template_bytes()

    preview = create_preview(
        db,
        kind="timetable_workbook",
        file_bytes=raw,
        filename="template.xlsx",
        uploaded_by=1,
    )
    assert preview["status"] == "preview"
    assert preview["errors"] == []
    # Nothing persisted to tt_terms before confirm
    assert list(db.scalars(select(TTTerm))) == []

    committed = confirm_preview(db, batch_id=preview["batch_id"], actor_id=1)
    assert committed["status"] == "committed"
    assert committed["counts"]["offerings"] == 3
    assert len(list(db.scalars(select(TTOffering)))) == 3

    # Re-import same workbook updates existing rows without duplicating or deleting
    preview2 = create_preview(
        db,
        kind="timetable_workbook",
        file_bytes=raw,
        filename="template_v2.xlsx",
        uploaded_by=1,
    )
    committed2 = confirm_preview(db, batch_id=preview2["batch_id"], actor_id=1)
    assert committed2["counts"]["deleted"] == 0
    assert len(list(db.scalars(select(TTOffering)))) == 3


def test_courses_teachers_rooms_importers_errors_duplicates_and_reimport(imp_env) -> None:
    db, _client = imp_env

    # Courses: valid + bad credits + duplicate
    c_raw = _xlsx(
        [
            ["code", "name", "credits"],
            ["SE301", "Databases", 3],
            ["SE302", "Bad Credits", -1],
            ["SE301", "Duplicate", 3],
        ]
    )
    p = create_preview(db, kind="timetable_courses", file_bytes=c_raw, filename="c.xlsx", uploaded_by=1)
    assert p["counts"]["valid_rows"] == 1
    assert p["counts"]["error_rows"] == 1
    assert p["counts"]["duplicate_rows"] == 1
    confirm_preview(db, batch_id=p["batch_id"], actor_id=1)
    assert len(list(db.scalars(select(TTCourse)))) == 1

    # Re-import adds SE303 without deleting SE301
    c_raw2 = _xlsx([["code", "name", "credits"], ["SE303", "OS", 4]])
    p2 = create_preview(db, kind="timetable_courses", file_bytes=c_raw2, filename="c2.xlsx", uploaded_by=1)
    confirm_preview(db, batch_id=p2["batch_id"], actor_id=1)
    assert sorted(c.code for c in db.scalars(select(TTCourse))) == ["SE301", "SE303"]

    # Teachers: matches by staff_id on re-import
    t_raw = _xlsx([["staff_id", "name", "title"], ["STF-1", "Dr. Old Name", "Dr."]])
    tp1 = create_preview(db, kind="timetable_teachers", file_bytes=t_raw, filename="t1.xlsx", uploaded_by=1)
    confirm_preview(db, batch_id=tp1["batch_id"], actor_id=1)

    t_raw2 = _xlsx([["staff_id", "name", "title"], ["STF-1", "Dr. New Name", "Prof."]])
    tp2 = create_preview(db, kind="timetable_teachers", file_bytes=t_raw2, filename="t2.xlsx", uploaded_by=1)
    confirm_preview(db, batch_id=tp2["batch_id"], actor_id=1)
    teachers = list(db.scalars(select(TTTeacher)))
    assert len(teachers) == 1
    assert teachers[0].name == "Dr. New Name"

    # Rooms: wrong columns rejected cleanly
    bad_rooms = _xlsx([["wrong_col"], ["LH-1"]])
    with pytest.raises(ValueError, match="Required column"):
        create_preview(db, kind="timetable_rooms", file_bytes=bad_rooms, filename="r.xlsx", uploaded_by=1)

    good_rooms = _xlsx([["code", "building", "capacity", "room_type", "features"], ["LH-1", "Main", 80, "lecture_hall", "PROJECTOR"]])
    rp = create_preview(db, kind="timetable_rooms", file_bytes=good_rooms, filename="r.xlsx", uploaded_by=1)
    confirm_preview(db, batch_id=rp["batch_id"], actor_id=1)
    rooms = list(db.scalars(select(TTRoom)))
    assert len(rooms) == 1 and rooms[0].has_projector is True


def test_timetable_import_routes_enforce_admin_only_to_prevent_cross_faculty_bypass(imp_env) -> None:
    db, client = imp_env
    raw = template_bytes()
    files = {"file": ("tt.xlsx", raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}

    # Anonymous -> 401
    assert client.post("/imports/timetable_workbook/preview", files=files).status_code == 401

    computing = get_or_create_default_faculty(db)
    for role in ALL_ROLES:
        u = User(
            username=f"u_{role}",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=role,
            faculty_id=computing.id if role == ROLE_TIMETABLE_OFFICER else None,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        hdr = {"Authorization": f"Bearer {create_access_token(u)}"}
        resp = client.post("/imports/timetable_workbook/preview", headers=hdr, files=files)
        # Generic /imports/timetable_* routes are admin-only; timetable_officers must use
        # faculty-scoped /timetable/terms/{term_id}/import/* and /exams/import/* routes.
        expected = 200 if role == ROLE_ADMIN else 403
        assert resp.status_code == expected, (role, resp.status_code)
