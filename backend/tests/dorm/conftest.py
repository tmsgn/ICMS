"""Shared fixtures for the dorm module tests."""

from __future__ import annotations

import io
from itertools import count
from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy.orm import Session, sessionmaker

import app.core.models  # noqa: F401
import app.modules.dorm.models  # noqa: F401
from app.core.db import Base, build_engine, get_db
from app.core.security import User, create_access_token, hash_password
from app.main import create_app

from tests.core.conftest import SyncASGIClient

_usernames = count(1)


@pytest.fixture
def dorm_env(tmp_path: Path):
    """Yield ``(app, db_session, client)`` on a fresh SQLite database with every table."""
    db_file = tmp_path / "dorm.db"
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
        yield application, db, SyncASGIClient(application)
    finally:
        db.close()
        eng.dispose()


def make_user(db: Session, role: str, username: str | None = None) -> User:
    user = User(
        username=username or f"{role}_{next(_usernames)}",
        email=None,
        password_hash=hash_password("TestPass!123"),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user)}"}


def xlsx_bytes(rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_cycle_names = count(1)


def allocate_bed(db: Session, bed_id: int, *, status: str = "draft", sex: str = "M") -> int:
    """Put one new student on ``bed_id`` in a new cycle with ``status``; return the cycle id."""
    from app.core.students import Student
    from app.modules.dorm.models import DormAllocation, DormCycle, DormCycleStudent

    n = next(_cycle_names)
    cycle = DormCycle(name=f"Cycle {n}", academic_year="2019", semester="1", status=status)
    student = Student(student_id=f"BDU17{n:05d}", full_name=f"Student {n}", department="SE")
    db.add_all([cycle, student])
    db.flush()
    cs = DormCycleStudent(cycle_id=cycle.id, student_pk=student.id, sex=sex, batch="2016", department="SE")
    db.add(cs)
    db.flush()
    db.add(DormAllocation(cycle_id=cycle.id, cycle_student_id=cs.id, bed_id=bed_id, basis="grouped"))
    db.commit()
    return cycle.id


INVENTORY_HEADER = ["block_code", "block_name", "sex", "room", "floor", "capacity", "available"]
STUDENT_HEADER = ["student_id", "full_name", "sex", "batch", "department", "status"]
_student_ids = count(1)


def upload(client, url: str, header: list, rows: list, headers: dict):
    files = {"file": ("upload.xlsx", xlsx_bytes([header, *rows]), "application/octet-stream")}
    return client.post(url, files=files, headers=headers)


def import_inventory(client, headers: dict, rows: list) -> None:
    prev = upload(client, "/dorm/inventory/import/preview", INVENTORY_HEADER, rows, headers)
    assert prev.status_code == 200, prev.text
    conf = client.post(f"/dorm/inventory/import/{prev.json()['batch_id']}/confirm", headers=headers)
    assert conf.status_code == 200, conf.text


def import_students(client, headers: dict, cycle_id: int, rows: list):
    prev = upload(client, f"/dorm/cycles/{cycle_id}/students/import/preview", STUDENT_HEADER, rows, headers)
    assert prev.status_code == 200, prev.text
    conf = client.post(f"/dorm/cycles/{cycle_id}/students/import/{prev.json()['batch_id']}/confirm",
                       headers=headers)
    return prev.json(), conf


def students(n: int, sex: str, batch: str, dept: str, *, status: str | None = None) -> list[list]:
    """``n`` student rows with fresh, increasing IDs."""
    out = []
    for _ in range(n):
        i = next(_student_ids)
        out.append([f"BDU16{i:05d}", f"{dept} Student {i}", sex, batch, dept, status])
    return out


def new_cycle(client, headers: dict, name: str | None = None) -> int:
    resp = client.post("/dorm/cycles", json={"name": name or f"Cycle {next(_cycle_names)}",
                                             "academic_year": "2019", "semester": "1"}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def seeded_cycle(client, headers: dict, inventory_rows: list, student_rows: list, *,
                 generate: bool = False) -> int:
    """Inventory + a cycle with its student list, built through the routes; optionally generated."""
    import_inventory(client, headers, inventory_rows)
    cycle_id = new_cycle(client, headers)
    _prev, conf = import_students(client, headers, cycle_id, student_rows)
    assert conf.status_code == 200, conf.text
    if generate:
        resp = client.post(f"/dorm/cycles/{cycle_id}/generate", headers=headers)
        assert resp.status_code == 200, resp.text
    return cycle_id
