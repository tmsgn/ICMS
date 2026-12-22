"""add exam_snapshot_json column to tt_versions for immutable exam exports and validation

Revision ID: 0005_tt_exam_snapshot
Revises: 0004_tt_manual_edits
Create Date: 2026-12-22
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0005_tt_exam_snapshot"
down_revision: Union[str, None] = "0004_tt_manual_edits"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONB = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("tt_versions") as batch_op:
        batch_op.add_column(sa.Column("exam_snapshot_json", JSONB, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tt_versions") as batch_op:
        batch_op.drop_column("exam_snapshot_json")
