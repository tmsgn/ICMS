"""SQLAlchemy models for the dorm module (dorm_* tables). See the design spec, section 6.

Inventory (blocks, rooms, beds) lives independently of allocation cycles. Each cycle holds the
students of one semester and their bed allocations. Proctor logins are core ``users`` rows with
role ``dorm_proctor``; their profile and assigned blocks live here.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

# A dorm-only JSON type. MutableDict must wrap its OWN type instance: wrapping the shared
# app.core.db.JSONBVariant would make every JSON column in every module (e.g. timetable lists)
# accept only dicts.
_DORM_JSON = JSON().with_variant(JSONB(), "postgresql")

CYCLE_STATUSES = ("draft", "generated", "approved", "published", "closed")
EDITABLE_STATUSES = ("draft", "generated")
ALLOCATION_BASES = ("grouped", "department_mix", "batch_overflow", "manual")
VERIFICATION_RESULTS = ("present", "absent", "discrepancy")
CYCLE_STUDENT_STATUSES = ("regular", "excluded")
SEXES = ("M", "F")

# TODO(rule): confirm the standard room capacity with the dorm office (the RAD says 6 per room).
DEFAULT_ROOM_CAPACITY = 6

DEFAULT_CYCLE_SETTINGS: dict[str, Any] = {
    "batch_order": [],
    "department_order": [],
    "fresh_block_per_batch": True,
    "allow_batch_overflow": True,
}


def default_cycle_settings() -> dict[str, Any]:
    """A fresh deep copy, so one cycle's settings never alias the module default."""
    return copy.deepcopy(DEFAULT_CYCLE_SETTINGS)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ inventory


class DormBlock(Base):
    __tablename__ = "dorm_blocks"
    __table_args__ = (UniqueConstraint("code", name="uq_dorm_blocks_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="", server_default="")
    sex: Mapped[str] = mapped_column(String(1), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))


class DormRoom(Base):
    __tablename__ = "dorm_rooms"
    __table_args__ = (UniqueConstraint("block_id", "code", name="uq_dorm_room_block_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    block_id: Mapped[int] = mapped_column(
        ForeignKey("dorm_blocks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    floor: Mapped[str | None] = mapped_column(String(16), nullable=True)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=DEFAULT_ROOM_CAPACITY)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class DormBed(Base):
    __tablename__ = "dorm_beds"
    __table_args__ = (UniqueConstraint("room_id", "label", name="uq_dorm_bed_room_label"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    room_id: Mapped[int] = mapped_column(
        ForeignKey("dorm_rooms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(16), nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))


# ------------------------------------------------------------------ proctors


class DormProctor(Base):
    __tablename__ = "dorm_proctors"
    __table_args__ = (UniqueConstraint("user_id", name="uq_dorm_proctors_user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class DormProctorBlock(Base):
    __tablename__ = "dorm_proctor_blocks"
    __table_args__ = (UniqueConstraint("user_id", "block_id", name="uq_dorm_proctor_block"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    block_id: Mapped[int] = mapped_column(
        ForeignKey("dorm_blocks.id", ondelete="CASCADE"), nullable=False, index=True
    )


# ------------------------------------------------------------------ cycles


class DormCycle(Base):
    __tablename__ = "dorm_cycles"
    __table_args__ = (
        UniqueConstraint("name", name="uq_dorm_cycles_name"),
        # at most one published cycle (spec §7), enforced by the database, not only by the service
        Index("uq_dorm_cycles_one_published", "status", unique=True,
              postgresql_where=text("status = 'published'"), sqlite_where=text("status = 'published'")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    academic_year: Mapped[str] = mapped_column(String(16), nullable=False)
    semester: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft", server_default="draft", index=True
    )
    # MutableDict tracks top-level key changes; replace nested lists (e.g. batch_order) rather than
    # appending to them in place, or the change will not be saved.
    settings: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(_DORM_JSON), nullable=False, default=default_cycle_settings
    )
    last_run: Mapped[dict[str, Any] | None] = mapped_column(MutableDict.as_mutable(_DORM_JSON), nullable=True)
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class DormCycleStudent(Base):
    __tablename__ = "dorm_cycle_students"
    __table_args__ = (UniqueConstraint("cycle_id", "student_pk", name="uq_dorm_cycle_student"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cycle_id: Mapped[int] = mapped_column(
        ForeignKey("dorm_cycles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_pk: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    sex: Mapped[str] = mapped_column(String(1), nullable=False)
    batch: Mapped[str] = mapped_column(String(32), nullable=False)
    department: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="regular", server_default="regular")


class DormAllocation(Base):
    __tablename__ = "dorm_allocations"
    __table_args__ = (
        UniqueConstraint("cycle_id", "bed_id", name="uq_dorm_alloc_cycle_bed"),
        UniqueConstraint("cycle_id", "cycle_student_id", name="uq_dorm_alloc_cycle_student"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cycle_id: Mapped[int] = mapped_column(
        ForeignKey("dorm_cycles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cycle_student_id: Mapped[int] = mapped_column(
        ForeignKey("dorm_cycle_students.id", ondelete="CASCADE"), nullable=False
    )
    bed_id: Mapped[int] = mapped_column(
        ForeignKey("dorm_beds.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    basis: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class DormVerification(Base):
    """Append-only proctor checks; the latest row per (cycle, bed) counts."""

    __tablename__ = "dorm_verifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cycle_id: Mapped[int] = mapped_column(
        ForeignKey("dorm_cycles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bed_id: Mapped[int] = mapped_column(
        ForeignKey("dorm_beds.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
