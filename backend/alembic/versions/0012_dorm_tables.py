"""add dorm module tables (dorm_*)

Revision ID: 0012_dorm_tables
Revises: 0011_mid_final_exam_schedules
Create Date: 2026-12-31
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_dorm_tables"
down_revision: Union[str, None] = "0011_mid_final_exam_schedules"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "dorm_blocks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(120), nullable=False, server_default=""),
        sa.Column("sex", sa.String(1), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.UniqueConstraint("code", name="uq_dorm_blocks_code"),
    )
    op.create_table(
        "dorm_rooms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("block_id", sa.Integer(), sa.ForeignKey("dorm_blocks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("floor", sa.String(16), nullable=True),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("block_id", "code", name="uq_dorm_room_block_code"),
    )
    op.create_index("ix_dorm_rooms_block_id", "dorm_rooms", ["block_id"])
    op.create_table(
        "dorm_beds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("room_id", sa.Integer(), sa.ForeignKey("dorm_rooms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(16), nullable=False),
        sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.UniqueConstraint("room_id", "label", name="uq_dorm_bed_room_label"),
    )
    op.create_index("ix_dorm_beds_room_id", "dorm_beds", ["room_id"])
    op.create_table(
        "dorm_proctors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("full_name", sa.String(160), nullable=False),
        sa.Column("phone", sa.String(40), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("user_id", name="uq_dorm_proctors_user_id"),
    )
    op.create_table(
        "dorm_proctor_blocks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("block_id", sa.Integer(), sa.ForeignKey("dorm_blocks.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("user_id", "block_id", name="uq_dorm_proctor_block"),
    )
    op.create_index("ix_dorm_proctor_blocks_user_id", "dorm_proctor_blocks", ["user_id"])
    op.create_index("ix_dorm_proctor_blocks_block_id", "dorm_proctor_blocks", ["block_id"])
    op.create_table(
        "dorm_cycles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("academic_year", sa.String(16), nullable=False),
        sa.Column("semester", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("settings", _JSON, nullable=False),
        sa.Column("last_run", _JSON, nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        _ts("approved_at", nullable=True),
        _ts("published_at", nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("name", name="uq_dorm_cycles_name"),
    )
    op.create_index("ix_dorm_cycles_status", "dorm_cycles", ["status"])
    op.create_table(
        "dorm_cycle_students",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cycle_id", sa.Integer(), sa.ForeignKey("dorm_cycles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_pk", sa.Integer(), sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("sex", sa.String(1), nullable=False),
        sa.Column("batch", sa.String(32), nullable=False),
        sa.Column("department", sa.String(160), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="regular"),
        sa.UniqueConstraint("cycle_id", "student_pk", name="uq_dorm_cycle_student"),
    )
    op.create_index("ix_dorm_cycle_students_cycle_id", "dorm_cycle_students", ["cycle_id"])
    op.create_index("ix_dorm_cycle_students_student_pk", "dorm_cycle_students", ["student_pk"])
    op.create_table(
        "dorm_allocations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cycle_id", sa.Integer(), sa.ForeignKey("dorm_cycles.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "cycle_student_id", sa.Integer(),
            sa.ForeignKey("dorm_cycle_students.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("bed_id", sa.Integer(), sa.ForeignKey("dorm_beds.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("basis", sa.String(32), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("cycle_id", "bed_id", name="uq_dorm_alloc_cycle_bed"),
        sa.UniqueConstraint("cycle_id", "cycle_student_id", name="uq_dorm_alloc_cycle_student"),
    )
    op.create_index("ix_dorm_allocations_cycle_id", "dorm_allocations", ["cycle_id"])
    op.create_index("ix_dorm_allocations_bed_id", "dorm_allocations", ["bed_id"])
    op.create_table(
        "dorm_verifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cycle_id", sa.Integer(), sa.ForeignKey("dorm_cycles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bed_id", sa.Integer(), sa.ForeignKey("dorm_beds.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("verified_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        _ts("verified_at"),
    )
    op.create_index("ix_dorm_verifications_cycle_id", "dorm_verifications", ["cycle_id"])
    op.create_index("ix_dorm_verifications_bed_id", "dorm_verifications", ["bed_id"])


def downgrade() -> None:
    for table in (
        "dorm_verifications",
        "dorm_allocations",
        "dorm_cycle_students",
        "dorm_cycles",
        "dorm_proctor_blocks",
        "dorm_proctors",
        "dorm_beds",
        "dorm_rooms",
        "dorm_blocks",
    ):
        op.drop_table(table)
