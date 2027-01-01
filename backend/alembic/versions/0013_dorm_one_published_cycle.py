"""Dorm: at most one published cycle (partial unique index).

Revision ID: 0013_dorm_one_published
Revises: 0012_dorm_tables
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013_dorm_one_published"
down_revision: Union[str, None] = "0012_dorm_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_WHERE = sa.text("status = 'published'")


def upgrade() -> None:
    op.create_index("uq_dorm_cycles_one_published", "dorm_cycles", ["status"], unique=True,
                    postgresql_where=_WHERE, sqlite_where=_WHERE)


def downgrade() -> None:
    op.drop_index("uq_dorm_cycles_one_published", table_name="dorm_cycles")
