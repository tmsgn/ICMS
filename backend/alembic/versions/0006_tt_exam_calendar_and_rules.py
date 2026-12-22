"""add exam slot time fields and per-exam allowed_slot_codes

Revision ID: 0006_tt_exam_calendar_and_rules
Revises: 0005_tt_exam_snapshot
Create Date: 2026-12-22
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_tt_exam_calendar_and_rules"
down_revision: Union[str, None] = "0005_tt_exam_snapshot"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONB = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("tt_exam_slots") as batch_op:
        batch_op.add_column(sa.Column("start_minute", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("duration_minutes", sa.Integer(), nullable=True))
    with op.batch_alter_table("tt_exams") as batch_op:
        batch_op.add_column(sa.Column("allowed_slot_codes", JSONB, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tt_exams") as batch_op:
        batch_op.drop_column("allowed_slot_codes")
    with op.batch_alter_table("tt_exam_slots") as batch_op:
        batch_op.drop_column("duration_minutes")
        batch_op.drop_column("start_minute")
