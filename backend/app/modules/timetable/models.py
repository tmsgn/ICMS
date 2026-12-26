"""SQLAlchemy 2.x ORM models for the timetable module (tt_* tables).

Follows docs/decisions/0002-timetable-port-plan.md (amended):
- Term-wide versions and generation jobs (no department_id on tt_versions/tt_generation_jobs).
- Portable JSON/JSONB columns via app.core.db.JSONBVariant.
- Portable partial unique indexes (postgresql_where + sqlite_where) for:
  * single published version per (term_id, schedule_type)
  * unique non-null staff_id per term on tt_teachers
- Join tables for offerings-sections, offerings-teachers, exam-sections, exam-invigilators.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, JSONBVariant
from app.core.faculties import Faculty


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ join tables

tt_offering_sections = Table(
    "tt_offering_sections",
    Base.metadata,
    Column(
        "offering_id",
        Integer,
        ForeignKey("tt_offerings.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "section_id",
        Integer,
        ForeignKey("tt_sections.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

tt_offering_teachers = Table(
    "tt_offering_teachers",
    Base.metadata,
    Column(
        "offering_id",
        Integer,
        ForeignKey("tt_offerings.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "teacher_id",
        Integer,
        ForeignKey("tt_teachers.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

tt_exam_sections = Table(
    "tt_exam_sections",
    Base.metadata,
    Column(
        "exam_id",
        Integer,
        ForeignKey("tt_exams.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "section_id",
        Integer,
        ForeignKey("tt_sections.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

tt_exam_invigilator_links = Table(
    "tt_exam_invigilator_links",
    Base.metadata,
    Column(
        "exam_id",
        Integer,
        ForeignKey("tt_exams.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "invigilator_id",
        Integer,
        ForeignKey("tt_exam_invigilators.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


# ------------------------------------------------------------------ campus shared registries


class TTCampusRoom(Base):
    __tablename__ = "tt_campus_rooms"
    __table_args__ = (
        UniqueConstraint("canonical_code", name="uq_tt_campus_rooms_canonical_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canonical_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True, unique=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    building: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    room_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    room_types: Mapped[list[str] | None] = mapped_column(JSONBVariant, nullable=True, default=list)
    features: Mapped[list[str]] = mapped_column(JSONBVariant, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class TTCampusLecturer(Base):
    __tablename__ = "tt_campus_lecturers"
    __table_args__ = (
        Index(
            "uq_tt_campus_lecturers_staff_id_not_null",
            "staff_id",
            unique=True,
            postgresql_where=text("staff_id IS NOT NULL"),
            sqlite_where=text("staff_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    staff_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    canonical_name: Mapped[str] = mapped_column(String(150), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class TTCampusPublishLock(Base):
    __tablename__ = "tt_campus_publish_locks"
    __table_args__ = (
        UniqueConstraint("lock_key", name="uq_tt_campus_publish_locks_lock_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lock_key: Mapped[str] = mapped_column(String(150), nullable=False, index=True, unique=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ------------------------------------------------------------------ core term & master data


class TTTerm(Base):
    __tablename__ = "tt_terms"
    __table_args__ = (UniqueConstraint("faculty_id", "name", name="uq_tt_terms_faculty_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    faculty_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    academic_year: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    semester: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    working_days: Mapped[list[int]] = mapped_column(
        JSONBVariant, nullable=False, default=lambda: [1, 2, 3, 4, 5]
    )
    default_settings: Mapped[dict[str, Any]] = mapped_column(
        JSONBVariant, nullable=False, default=dict
    )
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    faculty: Mapped[Faculty] = relationship()

    time_blocks: Mapped[list[TTTimeBlock]] = relationship(
        back_populates="term", cascade="all, delete-orphan", order_by="TTTimeBlock.sort_order"
    )
    rooms: Mapped[list[TTRoom]] = relationship(back_populates="term", cascade="all, delete-orphan")
    sections: Mapped[list[TTSection]] = relationship(
        back_populates="term", cascade="all, delete-orphan"
    )
    courses: Mapped[list[TTCourse]] = relationship(
        back_populates="term", cascade="all, delete-orphan"
    )
    teachers: Mapped[list[TTTeacher]] = relationship(
        back_populates="term", cascade="all, delete-orphan"
    )
    offerings: Mapped[list[TTOffering]] = relationship(
        back_populates="term", cascade="all, delete-orphan"
    )
    versions: Mapped[list[TTVersion]] = relationship(
        back_populates="term", cascade="all, delete-orphan"
    )
    jobs: Mapped[list[TTGenerationJob]] = relationship(
        back_populates="term", cascade="all, delete-orphan"
    )
    exam_slots: Mapped[list[TTExamSlot]] = relationship(
        back_populates="term", cascade="all, delete-orphan", order_by="TTExamSlot.sort_order"
    )
    exam_invigilators: Mapped[list[TTExamInvigilator]] = relationship(
        back_populates="term", cascade="all, delete-orphan"
    )
    exams: Mapped[list[TTExam]] = relationship(back_populates="term", cascade="all, delete-orphan")


class TTDepartment(Base):
    __tablename__ = "tt_departments"
    __table_args__ = (
        UniqueConstraint("faculty_id", "code", name="uq_tt_departments_faculty_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    faculty_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)

    faculty: Mapped[Faculty | None] = relationship()


class TTTimeBlock(Base):
    __tablename__ = "tt_time_blocks"
    __table_args__ = (UniqueConstraint("term_id", "code", name="uq_tt_time_blocks_term_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    start_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    end_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # teaching | lunch
    band: Mapped[int | None] = mapped_column(Integer, nullable=True)
    label: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    term: Mapped[TTTerm] = relationship(back_populates="time_blocks")


class TTRoom(Base):
    __tablename__ = "tt_rooms"
    __table_args__ = (UniqueConstraint("term_id", "code", name="uq_tt_rooms_term_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    building: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    room_type: Mapped[str] = mapped_column(String(64), nullable=False)
    room_types: Mapped[list[str] | None] = mapped_column(JSONBVariant, nullable=True, default=list)
    is_lab: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_projector: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    features: Mapped[list[str]] = mapped_column(JSONBVariant, nullable=False, default=list)
    campus_room_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tt_campus_rooms.id", ondelete="SET NULL"), nullable=True, index=True
    )
    import_batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    term: Mapped[TTTerm] = relationship(back_populates="rooms")
    campus_room: Mapped[TTCampusRoom | None] = relationship()


class TTSection(Base):
    __tablename__ = "tt_sections"
    __table_args__ = (UniqueConstraint("term_id", "code", name="uq_tt_sections_term_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    department_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_departments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    program: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    year_of_study_label: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    year: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    enrollment: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    group1_enrollment: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    group2_enrollment: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    home_room_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tt_rooms.id", ondelete="SET NULL"), nullable=True
    )
    home_room_codes: Mapped[list[str] | None] = mapped_column(
        JSONBVariant, nullable=True, default=list
    )
    reserved_slots: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONBVariant, nullable=True, default=list
    )
    import_batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    term: Mapped[TTTerm] = relationship(back_populates="sections")
    department: Mapped[TTDepartment] = relationship()
    home_room: Mapped[TTRoom | None] = relationship()


class TTCourse(Base):
    __tablename__ = "tt_courses"
    __table_args__ = (UniqueConstraint("term_id", "code", name="uq_tt_courses_term_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    credits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    import_batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    term: Mapped[TTTerm] = relationship(back_populates="courses")


class TTTeacher(Base):
    __tablename__ = "tt_teachers"
    __table_args__ = (
        UniqueConstraint("term_id", "name", name="uq_tt_teachers_term_name"),
        Index(
            "uq_tt_teachers_term_staff_id_not_null",
            "term_id",
            "staff_id",
            unique=True,
            postgresql_where=text("staff_id IS NOT NULL"),
            sqlite_where=text("staff_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    staff_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    title: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    available_days: Mapped[list[int]] = mapped_column(JSONBVariant, nullable=False, default=list)
    available_from_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    available_to_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_minutes_per_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_minutes_per_week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    campus_lecturer_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("tt_campus_lecturers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    import_batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    term: Mapped[TTTerm] = relationship(back_populates="teachers")
    campus_lecturer: Mapped[TTCampusLecturer | None] = relationship()


class TTOffering(Base):
    __tablename__ = "tt_offerings"
    __table_args__ = (UniqueConstraint("term_id", "code", name="uq_tt_offerings_term_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    course_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    session_type: Mapped[str] = mapped_column(String(32), nullable=False)
    is_lab: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    weekly_frequency: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    consecutive_periods: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="whole_section")
    group_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    min_capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    required_room_type: Mapped[str] = mapped_column(String(64), nullable=False)
    required_features: Mapped[list[str]] = mapped_column(JSONBVariant, nullable=False, default=list)
    pair_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    parallel_lab_key: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    teacher_roles: Mapped[dict[str, str] | None] = mapped_column(
        JSONBVariant, nullable=True, default=dict
    )
    instructor_attends_lab: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    import_batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    term: Mapped[TTTerm] = relationship(back_populates="offerings")
    course: Mapped[TTCourse] = relationship()
    sections: Mapped[list[TTSection]] = relationship(secondary=tt_offering_sections)
    teachers: Mapped[list[TTTeacher]] = relationship(secondary=tt_offering_teachers)


# ------------------------------------------------------------------ versions, jobs, placements


class TTVersion(Base):
    __tablename__ = "tt_versions"
    __table_args__ = (
        UniqueConstraint(
            "term_id",
            "schedule_type",
            "exam_kind",
            "version_number",
            name="uq_tt_versions_term_type_kind_num",
        ),
        Index(
            "uq_tt_versions_single_published",
            "term_id",
            "schedule_type",
            "exam_kind",
            unique=True,
            postgresql_where=text("status = 'published'"),
            sqlite_where=text("status = 'published'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schedule_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="class", index=True
    )
    exam_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="", index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft", index=True)
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    settings_json: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
    objective_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    objective_bound: Mapped[float | None] = mapped_column(Float, nullable=True)
    objective_gap_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    solver_status: Mapped[str] = mapped_column(String(32), nullable=False, default="FEASIBLE")
    runtime_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_solution_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
    exam_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONBVariant, nullable=True, default=None
    )
    manually_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    term: Mapped[TTTerm] = relationship(back_populates="versions")
    placed_sessions: Mapped[list[TTPlacedSession]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )
    exam_placements: Mapped[list[TTExamPlacement]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )
    violations: Mapped[list[TTViolation]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )
    manual_edits: Mapped[list[TTManualEdit]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        order_by="TTManualEdit.seq",
    )


class TTGenerationJob(Base):
    __tablename__ = "tt_generation_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schedule_type: Mapped[str] = mapped_column(String(16), nullable=False, default="class")
    exam_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    time_limit_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    settings_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONBVariant, nullable=False, default=dict
    )
    version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tt_versions.id", ondelete="SET NULL"), nullable=True
    )
    diagnostics: Mapped[list[str]] = mapped_column(JSONBVariant, nullable=False, default=list)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    term: Mapped[TTTerm] = relationship(back_populates="jobs")


class TTPlacedSession(Base):
    __tablename__ = "tt_placed_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    offering_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_offerings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    occurrence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    day: Mapped[int] = mapped_column(Integer, nullable=False)
    start_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    end_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    start_period_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    room_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_rooms.id", ondelete="RESTRICT"), nullable=False
    )
    group_code: Mapped[str | None] = mapped_column(String(16), nullable=True)

    version: Mapped[TTVersion] = relationship(back_populates="placed_sessions")
    offering: Mapped[TTOffering] = relationship()
    room: Mapped[TTRoom] = relationship()


class TTViolation(Base):
    __tablename__ = "tt_violations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    version: Mapped[TTVersion] = relationship(back_populates="violations")


class TTManualEdit(Base):
    """Normalized undo/redo manual edit log for a timetable version (capped at 100 entries)."""

    __tablename__ = "tt_manual_edits"
    __table_args__ = (
        UniqueConstraint("version_id", "seq", name="uq_tt_manual_edits_version_seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    op: Mapped[str] = mapped_column(String(24), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    before_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONBVariant, nullable=False, default=list
    )
    after_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONBVariant, nullable=False, default=list
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    version: Mapped[TTVersion] = relationship(back_populates="manual_edits")


# ------------------------------------------------------------------ exam schedule entities


class TTExamSlot(Base):
    __tablename__ = "tt_exam_slots"
    __table_args__ = (
        UniqueConstraint(
            "term_id", "exam_kind", "code", name="uq_tt_exam_slots_term_kind_code"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    exam_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="mid", index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(150), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    start_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_exception_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    term: Mapped[TTTerm] = relationship(back_populates="exam_slots")


class TTExamInvigilator(Base):
    __tablename__ = "tt_exam_invigilators"
    __table_args__ = (
        UniqueConstraint(
            "term_id", "exam_kind", "name", name="uq_tt_exam_invigilators_term_kind_name"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    exam_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="mid", index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    available_days: Mapped[list[str]] = mapped_column(JSONBVariant, nullable=False, default=list)
    campus_lecturer_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("tt_campus_lecturers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    term: Mapped[TTTerm] = relationship(back_populates="exam_invigilators")
    campus_lecturer: Mapped[TTCampusLecturer | None] = relationship()


class TTExam(Base):
    __tablename__ = "tt_exams"
    __table_args__ = (
        UniqueConstraint("term_id", "exam_kind", "code", name="uq_tt_exams_term_kind_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_terms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    exam_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="mid", index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    course_code: Mapped[str] = mapped_column(String(64), nullable=False)
    course_name: Mapped[str] = mapped_column(String(200), nullable=False)
    common_group: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    min_capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    allowed_slot_codes: Mapped[list[str] | None] = mapped_column(
        JSONBVariant, nullable=True, default=None
    )
    fixed_day: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    fixed_slot_code: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    rest_day_exception: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rest_day_exception_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    import_batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    term: Mapped[TTTerm] = relationship(back_populates="exams")
    sections: Mapped[list[TTSection]] = relationship(secondary=tt_exam_sections)
    invigilators: Mapped[list[TTExamInvigilator]] = relationship(
        secondary=tt_exam_invigilator_links
    )


class TTExamPlacement(Base):
    __tablename__ = "tt_exam_placements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    exam_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_exams.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day_label: Mapped[str] = mapped_column(String(64), nullable=False)
    slot_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_exam_slots.id", ondelete="RESTRICT"), nullable=False
    )
    room_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tt_rooms.id", ondelete="RESTRICT"), nullable=False
    )

    version: Mapped[TTVersion] = relationship(back_populates="exam_placements")
    exam: Mapped[TTExam] = relationship()
    slot: Mapped[TTExamSlot] = relationship()
    room: Mapped[TTRoom] = relationship()
