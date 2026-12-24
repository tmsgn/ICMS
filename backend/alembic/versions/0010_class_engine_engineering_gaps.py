"""add class engine engineering gaps: room_types, home_room_codes, reserved_slots, parallel_lab_key, teacher_roles, instructor_attends_lab

Revision ID: 0010_class_engine_engineering_gaps
Revises: 0009_campus_shared_resources
Create Date: 2026-12-23
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0010_class_engine_gaps"
down_revision: Union[str, None] = "0009_campus_shared_resources"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _backfill_engineering_fields(bind: sa.Connection) -> None:
    # 1. tt_rooms.room_types <- [room_type] when NULL
    rooms_tbl = sa.table(
        "tt_rooms",
        sa.column("id", sa.Integer),
        sa.column("room_types", _JSON),
    )
    room_rows = bind.execute(
        sa.text("SELECT id, room_type FROM tt_rooms WHERE room_types IS NULL ORDER BY id")
    ).mappings().all()
    for row in room_rows:
        rt = str(row["room_type"] or "").strip()
        val = [rt] if rt else []
        bind.execute(
            rooms_tbl.update().where(rooms_tbl.c.id == int(row["id"])).values(room_types=val)
        )

    # 2. tt_campus_rooms.room_types <- [room_type] when NULL
    c_rooms_tbl = sa.table(
        "tt_campus_rooms",
        sa.column("id", sa.Integer),
        sa.column("room_types", _JSON),
    )
    c_room_rows = bind.execute(
        sa.text("SELECT id, room_type FROM tt_campus_rooms WHERE room_types IS NULL ORDER BY id")
    ).mappings().all()
    for row in c_room_rows:
        rt = str(row["room_type"] or "").strip()
        val = [rt] if rt else []
        bind.execute(
            c_rooms_tbl.update().where(c_rooms_tbl.c.id == int(row["id"])).values(room_types=val)
        )

    # 3. tt_sections.home_room_codes <- [home_room.code] where home_room_id IS NOT NULL, else []
    #    tt_sections.reserved_slots <- [] when NULL
    sec_tbl = sa.table(
        "tt_sections",
        sa.column("id", sa.Integer),
        sa.column("home_room_codes", _JSON),
        sa.column("reserved_slots", _JSON),
    )
    sec_rows = bind.execute(
        sa.text(
            "SELECT s.id, s.home_room_id, r.code AS home_code, s.home_room_codes, s.reserved_slots "
            "FROM tt_sections s "
            "LEFT JOIN tt_rooms r ON r.id = s.home_room_id "
            "WHERE s.home_room_codes IS NULL OR s.reserved_slots IS NULL "
            "ORDER BY s.id"
        )
    ).mappings().all()
    for row in sec_rows:
        updates: dict[str, object] = {}
        if row["home_room_codes"] is None:
            hc = str(row["home_code"] or "").strip() if row["home_room_id"] is not None else ""
            updates["home_room_codes"] = [hc] if hc else []
        if row["reserved_slots"] is None:
            updates["reserved_slots"] = []
        if updates:
            bind.execute(
                sec_tbl.update().where(sec_tbl.c.id == int(row["id"])).values(**updates)
            )

    # 4. tt_offerings.teacher_roles <- {} when NULL
    off_tbl = sa.table(
        "tt_offerings",
        sa.column("id", sa.Integer),
        sa.column("teacher_roles", _JSON),
    )
    off_rows = bind.execute(
        sa.text("SELECT id FROM tt_offerings WHERE teacher_roles IS NULL ORDER BY id")
    ).mappings().all()
    for row in off_rows:
        bind.execute(
            off_tbl.update().where(off_tbl.c.id == int(row["id"])).values(teacher_roles={})
        )


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "sqlite":
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        with op.batch_alter_table("tt_rooms") as batch_op:
            batch_op.add_column(sa.Column("room_types", _JSON, nullable=True))

        with op.batch_alter_table("tt_campus_rooms") as batch_op:
            batch_op.add_column(sa.Column("room_types", _JSON, nullable=True))

        with op.batch_alter_table("tt_sections") as batch_op:
            batch_op.add_column(sa.Column("home_room_codes", _JSON, nullable=True))
            batch_op.add_column(sa.Column("reserved_slots", _JSON, nullable=True))

        with op.batch_alter_table("tt_offerings") as batch_op:
            batch_op.add_column(sa.Column("parallel_lab_key", sa.String(length=64), nullable=True))
            batch_op.add_column(sa.Column("teacher_roles", _JSON, nullable=True))
            batch_op.add_column(
                sa.Column(
                    "instructor_attends_lab",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.true(),
                )
            )

        _backfill_engineering_fields(bind)
    finally:
        if dialect == "sqlite":
            op.execute(sa.text("PRAGMA foreign_keys=ON"))


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "sqlite":
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        with op.batch_alter_table("tt_offerings") as batch_op:
            batch_op.drop_column("instructor_attends_lab")
            batch_op.drop_column("teacher_roles")
            batch_op.drop_column("parallel_lab_key")

        with op.batch_alter_table("tt_sections") as batch_op:
            batch_op.drop_column("reserved_slots")
            batch_op.drop_column("home_room_codes")

        with op.batch_alter_table("tt_campus_rooms") as batch_op:
            batch_op.drop_column("room_types")

        with op.batch_alter_table("tt_rooms") as batch_op:
            batch_op.drop_column("room_types")
    finally:
        if dialect == "sqlite":
            op.execute(sa.text("PRAGMA foreign_keys=ON"))
