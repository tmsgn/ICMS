"""add fixed_day and fixed_slot_code to tt_exams

Revision ID: 0007_tt_exam_fixed_slot
Revises: 0006_tt_exam_calendar_and_rules
Create Date: 2026-12-22
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_tt_exam_fixed_slot"
down_revision: Union[str, None] = "0006_tt_exam_calendar_and_rules"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("tt_exams") as batch_op:
        batch_op.add_column(sa.Column("fixed_day", sa.String(64), nullable=True))
        batch_op.add_column(sa.Column("fixed_slot_code", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tt_exams") as batch_op:
        batch_op.drop_column("fixed_slot_code")
        batch_op.drop_column("fixed_day")
