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
