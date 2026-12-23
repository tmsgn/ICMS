"""add campus shared rooms, lecturers, publish locks, and backfill links

Revision ID: 0009_campus_shared_resources
Revises: 0008_multi_faculty
Create Date: 2026-12-23
"""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0009_campus_shared_resources"
down_revision: Union[str, None] = "0008_multi_faculty"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

_TITLE_PREFIXES = (
    "professor",
    "prof",
    "doctor",
    "dr",
    "engineer",
    "engr",
    "eng",
    "miss",
    "mrs",
    "ms",
    "mr",
    "ato",
    "w/ro",
    "w/rt",
    "wro",
    "wrt",
    "rev",
)
_TITLE_RE = re.compile(
    r"^(?:(?:" + "|".join(re.escape(t) for t in _TITLE_PREFIXES) + r")\.?\s+)+",
    re.IGNORECASE,
)


def _canonical_room_code(raw: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (raw or "").strip().upper())


def _normalize_lecturer_name(raw: str) -> str:
    text = (raw or "").strip()
    text = _TITLE_RE.sub("", text)
    text = text.lower()
    text = re.sub(r"[^\w\s]", " ", text)
    text = text.replace("_", " ")
    return " ".join(text.split())


def _clean_staff_id(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    return cleaned or None


def _backfill_campus_resources(bind: sa.Connection) -> None:
    now = datetime.now(timezone.utc)
    campus_rooms_tbl = sa.table(
        "tt_campus_rooms",
        sa.column("id", sa.Integer),
        sa.column("canonical_code", sa.String),
        sa.column("code", sa.String),
        sa.column("display_name", sa.String),
        sa.column("building", sa.String),
        sa.column("capacity", sa.Integer),
        sa.column("room_type", sa.String),
        sa.column("features", _JSON),
        sa.column("created_at", sa.DateTime),
        sa.column("updated_at", sa.DateTime),
    )
    campus_lecturers_tbl = sa.table(
        "tt_campus_lecturers",
        sa.column("id", sa.Integer),
        sa.column("staff_id", sa.String),
        sa.column("canonical_name", sa.String),
        sa.column("normalized_name", sa.String),
        sa.column("title", sa.String),
        sa.column("created_at", sa.DateTime),
        sa.column("updated_at", sa.DateTime),
    )

    # 1. Backfill tt_rooms -> tt_campus_rooms (dedup by canonical_code)
    rooms_by_canon: dict[str, int] = {}
    room_rows = bind.execute(
        sa.text(
            "SELECT id, code, display_name, building, capacity, room_type, features "
            "FROM tt_rooms ORDER BY id"
        )
    ).mappings().all()
    for row in room_rows:
        code = str(row["code"] or "").strip()
        canon = _canonical_room_code(code) or code.upper()
        campus_id = rooms_by_canon.get(canon)
        if campus_id is None:
            raw_feats = row["features"]
            feats = raw_feats if isinstance(raw_feats, list) else []
            res = bind.execute(
                campus_rooms_tbl.insert().values(
                    canonical_code=canon[:64],
                    code=code[:64],
                    display_name=str(row["display_name"] or "")[:150],
                    building=str(row["building"] or "")[:150],
                    capacity=int(row["capacity"] or 0),
                    room_type=str(row["room_type"] or "")[:64],
                    features=feats,
                    created_at=now,
                    updated_at=now,
                )
            )
            if res.inserted_primary_key:
                campus_id = int(res.inserted_primary_key[0])
            else:
                campus_id = int(
                    bind.execute(
                        sa.text(
                            "SELECT id FROM tt_campus_rooms WHERE canonical_code = :c"
                        ),
                        {"c": canon[:64]},
                    ).scalar_one()
                )
            rooms_by_canon[canon] = campus_id
        bind.execute(
            sa.text("UPDATE tt_rooms SET campus_room_id = :cid WHERE id = :id"),
            {"cid": campus_id, "id": int(row["id"])},
        )

    # 2. Backfill tt_teachers -> tt_campus_lecturers (exact staff_id or exact normalized_name)
    lecturers_by_staff: dict[str, int] = {}
    lecturers_by_norm: dict[str, list[tuple[int, str | None]]] = {}

    teacher_rows = bind.execute(
        sa.text("SELECT id, staff_id, name, title FROM tt_teachers ORDER BY id")
    ).mappings().all()
    for row in teacher_rows:
        raw_name = str(row["name"] or "").strip()
        norm_name = _normalize_lecturer_name(raw_name) or raw_name.lower()
        staff_id = _clean_staff_id(row["staff_id"])
        title = str(row["title"] or "").strip()[:64]

        campus_id: int | None = None
        if staff_id is not None:
            campus_id = lecturers_by_staff.get(staff_id)
        if campus_id is None:
            for cand_id, cand_staff in lecturers_by_norm.get(norm_name, ()):
                if staff_id is None or cand_staff is None or cand_staff == staff_id:
                    campus_id = cand_id
                    if staff_id is not None and cand_staff is None:
                        bind.execute(
                            sa.text(
                                "UPDATE tt_campus_lecturers SET staff_id = :sid, updated_at = :now "
                                "WHERE id = :id"
                            ),
                            {"sid": staff_id, "now": now, "id": campus_id},
                        )
                        lecturers_by_staff[staff_id] = campus_id
                        lecturers_by_norm[norm_name] = [
                            (cid, staff_id if cid == campus_id else cs)
                            for cid, cs in lecturers_by_norm[norm_name]
                        ]
                    break
        if campus_id is None:
            res = bind.execute(
                campus_lecturers_tbl.insert().values(
                    staff_id=staff_id,
                    canonical_name=raw_name[:150],
                    normalized_name=norm_name[:150],
                    title=title,
                    created_at=now,
                    updated_at=now,
                )
            )
            if res.inserted_primary_key:
                campus_id = int(res.inserted_primary_key[0])
            else:
                campus_id = int(
                    bind.execute(
                        sa.text(
                            "SELECT id FROM tt_campus_lecturers WHERE normalized_name = :n ORDER BY id DESC LIMIT 1"
                        ),
                        {"n": norm_name[:150]},
                    ).scalar_one()
                )
            if staff_id is not None:
                lecturers_by_staff[staff_id] = campus_id
            lecturers_by_norm.setdefault(norm_name, []).append((campus_id, staff_id))

        bind.execute(
            sa.text("UPDATE tt_teachers SET campus_lecturer_id = :cid WHERE id = :id"),
            {"cid": campus_id, "id": int(row["id"])},
        )

    # 3. Backfill tt_exam_invigilators -> tt_campus_lecturers (exact normalized_name)
    invig_rows = bind.execute(
        sa.text("SELECT id, name FROM tt_exam_invigilators ORDER BY id")
    ).mappings().all()
    for row in invig_rows:
        raw_name = str(row["name"] or "").strip()
        norm_name = _normalize_lecturer_name(raw_name) or raw_name.lower()
        campus_id = None
        existing = lecturers_by_norm.get(norm_name)
        if existing:
            campus_id = existing[0][0]
        else:
            res = bind.execute(
                campus_lecturers_tbl.insert().values(
                    staff_id=None,
                    canonical_name=raw_name[:150],
                    normalized_name=norm_name[:150],
                    title="",
                    created_at=now,
                    updated_at=now,
                )
            )
            if res.inserted_primary_key:
                campus_id = int(res.inserted_primary_key[0])
            else:
                campus_id = int(
                    bind.execute(
                        sa.text(
                            "SELECT id FROM tt_campus_lecturers WHERE normalized_name = :n ORDER BY id DESC LIMIT 1"
                        ),
                        {"n": norm_name[:150]},
                    ).scalar_one()
                )
            lecturers_by_norm.setdefault(norm_name, []).append((campus_id, None))
        bind.execute(
            sa.text("UPDATE tt_exam_invigilators SET campus_lecturer_id = :cid WHERE id = :id"),
            {"cid": campus_id, "id": int(row["id"])},
        )


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # 1. tt_campus_rooms
    op.create_table(
        "tt_campus_rooms",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("canonical_code", sa.String(length=64), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=150), nullable=False, server_default=""),
        sa.Column("building", sa.String(length=150), nullable=False, server_default=""),
        sa.Column("capacity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("room_type", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("features", _JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("canonical_code", name="uq_tt_campus_rooms_canonical_code"),
    )
    op.create_index(
        "ix_tt_campus_rooms_canonical_code",
        "tt_campus_rooms",
        ["canonical_code"],
        unique=True,
    )

    # 2. tt_campus_lecturers
    op.create_table(
        "tt_campus_lecturers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("staff_id", sa.String(length=64), nullable=True),
        sa.Column("canonical_name", sa.String(length=150), nullable=False),
        sa.Column("normalized_name", sa.String(length=150), nullable=False),
        sa.Column("title", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tt_campus_lecturers_normalized_name",
        "tt_campus_lecturers",
        ["normalized_name"],
        unique=False,
    )
    op.create_index(
        "uq_tt_campus_lecturers_staff_id_not_null",
        "tt_campus_lecturers",
        ["staff_id"],
        unique=True,
        postgresql_where=sa.text("staff_id IS NOT NULL"),
        sqlite_where=sa.text("staff_id IS NOT NULL"),
    )

    # 3. tt_campus_publish_locks
    op.create_table(
        "tt_campus_publish_locks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("lock_key", sa.String(length=150), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("lock_key", name="uq_tt_campus_publish_locks_lock_key"),
    )
    op.create_index(
        "ix_tt_campus_publish_locks_lock_key",
        "tt_campus_publish_locks",
        ["lock_key"],
        unique=True,
    )

    # 4. Nullable FKs on tt_rooms, tt_teachers, tt_exam_invigilators
    if dialect == "sqlite":
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        with op.batch_alter_table("tt_rooms") as batch_op:
            batch_op.add_column(sa.Column("campus_room_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_tt_rooms_campus_room_id", ["campus_room_id"])
            batch_op.create_foreign_key(
                "fk_tt_rooms_campus_room_id",
                "tt_campus_rooms",
                ["campus_room_id"],
                ["id"],
                ondelete="SET NULL",
            )

        with op.batch_alter_table("tt_teachers") as batch_op:
            batch_op.add_column(sa.Column("campus_lecturer_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_tt_teachers_campus_lecturer_id", ["campus_lecturer_id"])
            batch_op.create_foreign_key(
                "fk_tt_teachers_campus_lecturer_id",
                "tt_campus_lecturers",
                ["campus_lecturer_id"],
                ["id"],
                ondelete="SET NULL",
            )

        with op.batch_alter_table("tt_exam_invigilators") as batch_op:
            batch_op.add_column(sa.Column("campus_lecturer_id", sa.Integer(), nullable=True))
            batch_op.create_index(
                "ix_tt_exam_invigilators_campus_lecturer_id", ["campus_lecturer_id"]
            )
            batch_op.create_foreign_key(
                "fk_tt_exam_invigilators_campus_lecturer_id",
                "tt_campus_lecturers",
                ["campus_lecturer_id"],
                ["id"],
                ondelete="SET NULL",
            )

        # 5. Backfill existing records
        _backfill_campus_resources(bind)
    finally:
        if dialect == "sqlite":
            op.execute(sa.text("PRAGMA foreign_keys=ON"))


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "sqlite":
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        with op.batch_alter_table("tt_exam_invigilators") as batch_op:
            batch_op.drop_constraint(
                "fk_tt_exam_invigilators_campus_lecturer_id", type_="foreignkey"
            )
            batch_op.drop_index("ix_tt_exam_invigilators_campus_lecturer_id")
            batch_op.drop_column("campus_lecturer_id")

        with op.batch_alter_table("tt_teachers") as batch_op:
            batch_op.drop_constraint("fk_tt_teachers_campus_lecturer_id", type_="foreignkey")
            batch_op.drop_index("ix_tt_teachers_campus_lecturer_id")
            batch_op.drop_column("campus_lecturer_id")

        with op.batch_alter_table("tt_rooms") as batch_op:
            batch_op.drop_constraint("fk_tt_rooms_campus_room_id", type_="foreignkey")
            batch_op.drop_index("ix_tt_rooms_campus_room_id")
            batch_op.drop_column("campus_room_id")

        op.drop_index("ix_tt_campus_publish_locks_lock_key", table_name="tt_campus_publish_locks")
        op.drop_table("tt_campus_publish_locks")

        op.drop_index(
            "uq_tt_campus_lecturers_staff_id_not_null", table_name="tt_campus_lecturers"
        )
        op.drop_index("ix_tt_campus_lecturers_normalized_name", table_name="tt_campus_lecturers")
        op.drop_table("tt_campus_lecturers")

        op.drop_index("ix_tt_campus_rooms_canonical_code", table_name="tt_campus_rooms")
        op.drop_table("tt_campus_rooms")
    finally:
        if dialect == "sqlite":
            op.execute(sa.text("PRAGMA foreign_keys=ON"))
