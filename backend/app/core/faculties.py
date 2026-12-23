"""Faculty master entity for multi-faculty scoping (see docs/decisions/0003-multi-faculty.md)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Integer, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base

DEFAULT_FACULTY_CODE = "COMPUTING"
DEFAULT_FACULTY_NAME = "Faculty of Computing"
DEFAULT_FACULTY_SHORT_NAME = "Computing"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_faculty_code(code: str) -> str:
    """Return canonical uppercase faculty code with collapsed separators."""
    cleaned = " ".join((code or "").strip().split()).upper()
    return cleaned.replace(" ", "_")


class Faculty(Base):
    __tablename__ = "faculties"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    short_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


def get_faculty_by_code(db: Session, code: str) -> Faculty | None:
    """Look up a faculty by canonical uppercase code."""
    normalized = normalize_faculty_code(code)
    if not normalized:
        return None
    return db.scalar(select(Faculty).where(Faculty.code == normalized))


def get_or_create_default_faculty(db: Session) -> Faculty:
    """Ensure and return the default ``COMPUTING`` faculty row."""
    existing = get_faculty_by_code(db, DEFAULT_FACULTY_CODE)
    if existing is not None:
        return existing
    faculty = Faculty(
        code=DEFAULT_FACULTY_CODE,
        name=DEFAULT_FACULTY_NAME,
        short_name=DEFAULT_FACULTY_SHORT_NAME,
        is_active=True,
    )
    db.add(faculty)
    db.flush()
    return faculty
