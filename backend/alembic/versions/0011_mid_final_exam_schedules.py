"""Separate mid and final exam schedules per term, exception-only slots, and officer rest-day exceptions.

Revision ID: 0011_mid_final_exam_schedules
Revises: 0010_class_engine_gaps
Create Date: 2026-12-26
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011_mid_final_exam_schedules"
down_revision: Union[str, None] = "0010_class_engine_gaps"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "sqlite":
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        # 1. tt_versions: add exam_kind ('mid' | 'final' for exams, '' for class)
        op.drop_index("uq_tt_versions_single_published", table_name="tt_versions")
        with op.batch_alter_table("tt_versions") as batch_op:
            batch_op.add_column(
                sa.Column("exam_kind", sa.String(length=16), nullable=False, server_default="")
            )
            batch_op.drop_constraint("uq_tt_versions_term_type_num", type_="unique")
            batch_op.create_unique_constraint(
                "uq_tt_versions_term_type_kind_num",
                ["term_id", "schedule_type", "exam_kind", "version_number"],
            )
        op.execute(
            sa.text("UPDATE tt_versions SET exam_kind = 'mid' WHERE schedule_type = 'exam'")
        )
        op.create_index("ix_tt_versions_exam_kind", "tt_versions", ["exam_kind"])
        op.create_index(
            "uq_tt_versions_single_published",
            "tt_versions",
            ["term_id", "schedule_type", "exam_kind"],
            unique=True,
            postgresql_where=sa.text("status = 'published'"),
            sqlite_where=sa.text("status = 'published'"),
        )

        # 2. tt_generation_jobs: add exam_kind
        with op.batch_alter_table("tt_generation_jobs") as batch_op:
            batch_op.add_column(
                sa.Column("exam_kind", sa.String(length=16), nullable=False, server_default="")
            )
        op.execute(
            sa.text("UPDATE tt_generation_jobs SET exam_kind = 'mid' WHERE schedule_type = 'exam'")
        )

        # 3. tt_exam_slots: add exam_kind & is_exception_only
        with op.batch_alter_table("tt_exam_slots") as batch_op:
            batch_op.add_column(
                sa.Column("exam_kind", sa.String(length=16), nullable=False, server_default="mid")
            )
            batch_op.add_column(
                sa.Column(
                    "is_exception_only",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                )
            )
            batch_op.drop_constraint("uq_tt_exam_slots_term_code", type_="unique")
            batch_op.create_unique_constraint(
                "uq_tt_exam_slots_term_kind_code",
                ["term_id", "exam_kind", "code"],
            )
        op.create_index("ix_tt_exam_slots_exam_kind", "tt_exam_slots", ["exam_kind"])
        op.execute(
            sa.text("UPDATE tt_exam_slots SET is_exception_only = TRUE WHERE start_minute = 600")
            if dialect == "postgresql"
            else sa.text("UPDATE tt_exam_slots SET is_exception_only = 1 WHERE start_minute = 600")
        )

        # 4. tt_exam_invigilators: add exam_kind
        with op.batch_alter_table("tt_exam_invigilators") as batch_op:
            batch_op.add_column(
                sa.Column("exam_kind", sa.String(length=16), nullable=False, server_default="mid")
            )
            batch_op.drop_constraint("uq_tt_exam_invigilators_term_name", type_="unique")
            batch_op.create_unique_constraint(
                "uq_tt_exam_invigilators_term_kind_name",
                ["term_id", "exam_kind", "name"],
            )
        op.create_index("ix_tt_exam_invigilators_exam_kind", "tt_exam_invigilators", ["exam_kind"])

        # 5. tt_exams: add exam_kind, rest_day_exception, rest_day_exception_reason
        with op.batch_alter_table("tt_exams") as batch_op:
            batch_op.add_column(
                sa.Column("exam_kind", sa.String(length=16), nullable=False, server_default="mid")
            )
            batch_op.add_column(
                sa.Column(
                    "rest_day_exception",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                )
            )
            batch_op.add_column(
                sa.Column(
                    "rest_day_exception_reason",
                    sa.String(length=255),
                    nullable=False,
                    server_default="",
                )
            )
            batch_op.drop_constraint("uq_tt_exams_term_code", type_="unique")
            batch_op.create_unique_constraint(
                "uq_tt_exams_term_kind_code",
                ["term_id", "exam_kind", "code"],
            )
        op.create_index("ix_tt_exams_exam_kind", "tt_exams", ["exam_kind"])
    finally:
        if dialect == "sqlite":
            op.execute(sa.text("PRAGMA foreign_keys=ON"))


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "sqlite":
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        op.drop_index("ix_tt_exams_exam_kind", table_name="tt_exams")
        with op.batch_alter_table("tt_exams") as batch_op:
            batch_op.drop_constraint("uq_tt_exams_term_kind_code", type_="unique")
            batch_op.create_unique_constraint("uq_tt_exams_term_code", ["term_id", "code"])
            batch_op.drop_column("rest_day_exception_reason")
            batch_op.drop_column("rest_day_exception")
            batch_op.drop_column("exam_kind")

        op.drop_index("ix_tt_exam_invigilators_exam_kind", table_name="tt_exam_invigilators")
        with op.batch_alter_table("tt_exam_invigilators") as batch_op:
            batch_op.drop_constraint("uq_tt_exam_invigilators_term_kind_name", type_="unique")
            batch_op.create_unique_constraint("uq_tt_exam_invigilators_term_name", ["term_id", "name"])
            batch_op.drop_column("exam_kind")

        op.drop_index("ix_tt_exam_slots_exam_kind", table_name="tt_exam_slots")
        with op.batch_alter_table("tt_exam_slots") as batch_op:
            batch_op.drop_constraint("uq_tt_exam_slots_term_kind_code", type_="unique")
            batch_op.create_unique_constraint("uq_tt_exam_slots_term_code", ["term_id", "code"])
            batch_op.drop_column("is_exception_only")
            batch_op.drop_column("exam_kind")

        with op.batch_alter_table("tt_generation_jobs") as batch_op:
            batch_op.drop_column("exam_kind")

        op.drop_index("uq_tt_versions_single_published", table_name="tt_versions")
        op.drop_index("ix_tt_versions_exam_kind", table_name="tt_versions")
        with op.batch_alter_table("tt_versions") as batch_op:
            batch_op.drop_constraint("uq_tt_versions_term_type_kind_num", type_="unique")
            batch_op.create_unique_constraint(
                "uq_tt_versions_term_type_num",
                ["term_id", "schedule_type", "version_number"],
            )
            batch_op.drop_column("exam_kind")
        op.create_index(
            "uq_tt_versions_single_published",
            "tt_versions",
            ["term_id", "schedule_type"],
            unique=True,
            postgresql_where=sa.text("status = 'published'"),
            sqlite_where=sa.text("status = 'published'"),
        )
    finally:
        if dialect == "sqlite":
            op.execute(sa.text("PRAGMA foreign_keys=ON"))
