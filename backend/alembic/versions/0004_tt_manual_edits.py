"""create tt_manual_edits table for normalized version undo/redo history

Revision ID: 0004_tt_manual_edits
Revises: 0003_timetable_tables
Create Date: 2026-12-16
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0004_tt_manual_edits"
down_revision: Union[str, None] = "0003_timetable_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONB = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "tt_manual_edits",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("op", sa.String(length=24), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("before_json", JSONB, nullable=False),
        sa.Column("after_json", JSONB, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["version_id"], ["tt_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version_id", "seq", name="uq_tt_manual_edits_version_seq"),
    )
    op.create_index("ix_tt_manual_edits_version_id", "tt_manual_edits", ["version_id"])


def downgrade() -> None:
    op.drop_index("ix_tt_manual_edits_version_id", table_name="tt_manual_edits")
    op.drop_table("tt_manual_edits")
