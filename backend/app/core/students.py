"""Shared ``students`` table and repository (the only table shared across modules)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base
from .student_id import normalise


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[str] = mapped_column(String(16), unique=True, nullable=False, index=True)
    full_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    department: Mapped[str | None] = mapped_column(String(150), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class StudentRepository:
    """Repository for the shared ``students`` table (upsert-by-student_id)."""

    @staticmethod
    def get_by_student_id(db: Session, raw_student_id: object) -> Student | None:
        canonical = normalise(raw_student_id)
        return db.scalar(select(Student).where(Student.student_id == canonical))

    @staticmethod
    def list_all(db: Session) -> list[Student]:
        return list(db.scalars(select(Student).order_by(Student.student_id)))

    @staticmethod
    def upsert(
        db: Session,
        *,
        student_id: object,
        full_name: str | None = None,
        department: str | None = None,
    ) -> tuple[Student, str]:
        """Insert or update a student by canonical ``student_id``.

        Returns ``(student, status)`` where status is ``'created'``, ``'updated'``,
        or ``'unchanged'``. Blank/None optional fields do not overwrite existing values.
        """
        canonical = normalise(student_id)
        clean_name = full_name.strip() if isinstance(full_name, str) and full_name.strip() else None
        clean_dept = (
            department.strip() if isinstance(department, str) and department.strip() else None
        )

        existing = db.scalar(select(Student).where(Student.student_id == canonical))
        if existing is None:
            student = Student(
                student_id=canonical,
                full_name=clean_name,
                department=clean_dept,
            )
            db.add(student)
            db.flush()
            return student, "created"

        changed = False
        if clean_name is not None and existing.full_name != clean_name:
            existing.full_name = clean_name
            changed = True
        if clean_dept is not None and existing.department != clean_dept:
            existing.department = clean_dept
            changed = True
        if changed:
            existing.updated_at = _utcnow()
            db.flush()
            return existing, "updated"
        return existing, "unchanged"
