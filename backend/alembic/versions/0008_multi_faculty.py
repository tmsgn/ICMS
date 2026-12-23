"""add faculties table and multi-faculty scoping to users, tt_terms, tt_departments

Revision ID: 0008_multi_faculty
Revises: 0007_tt_exam_fixed_slot
Create Date: 2026-12-23
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0008_multi_faculty"
down_revision: Union[str, None] = "0007_tt_exam_fixed_slot"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

DEFAULT_FACULTY_CODE = "COMPUTING"
DEFAULT_FACULTY_NAME = "Faculty of Computing"
DEFAULT_FACULTY_SHORT_NAME = "Computing"


def _find_unique_constraint_name(
    bind: sa.Connection, table_name: str, columns: list[str]
) -> str | None:
    insp = sa.inspect(bind)
    target = set(columns)
    for uc in insp.get_unique_constraints(table_name):
        cols = set(uc.get("column_names") or [])
        if cols == target and uc.get("name"):
            return str(uc["name"])
    return None


def _ensure_default_faculty(bind: sa.Connection) -> int:
    row = bind.execute(
        sa.text("SELECT id FROM faculties WHERE code = :code"),
        {"code": DEFAULT_FACULTY_CODE},
    ).fetchone()
    if row is not None:
        return int(row[0])
    bind.execute(
        sa.text(
            "INSERT INTO faculties (code, name, short_name, is_active, created_at) "
            "VALUES (:code, :name, :short_name, :is_active, :created_at)"
        ),
        {
            "code": DEFAULT_FACULTY_CODE,
            "name": DEFAULT_FACULTY_NAME,
            "short_name": DEFAULT_FACULTY_SHORT_NAME,
            "is_active": True,
            "created_at": datetime.now(timezone.utc),
        },
    )
    row = bind.execute(
        sa.text("SELECT id FROM faculties WHERE code = :code"),
        {"code": DEFAULT_FACULTY_CODE},
    ).fetchone()
    assert row is not None
    return int(row[0])


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # 1. Create faculties table
    op.create_table(
        "faculties",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("short_name", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_faculties_code"),
    )
    op.create_index("ix_faculties_code", "faculties", ["code"], unique=True)

    # 2. Seed default COMPUTING faculty idempotently
    computing_id = _ensure_default_faculty(bind)

    # 3. users.faculty_id (nullable FK -> faculties.id ON DELETE SET NULL)
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("faculty_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_users_faculty_id", ["faculty_id"])
        batch_op.create_foreign_key(
            "fk_users_faculty_id",
            "faculties",
            ["faculty_id"],
            ["id"],
            ondelete="SET NULL",
        )

    # 4. Backfill timetable_officer users to COMPUTING
    bind.execute(
        sa.text(
            "UPDATE users SET faculty_id = :fid "
            "WHERE role = 'timetable_officer' AND faculty_id IS NULL"
        ),
        {"fid": computing_id},
    )

    if dialect == "sqlite":
        # Rebuild tt_terms with NOT NULL faculty_id + UNIQUE(faculty_id, name) (dropping unnamed UNIQUE(name))
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))
        op.create_table(
            "_tt_terms_new",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("faculty_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=150), nullable=False),
            sa.Column("academic_year", sa.String(length=40), nullable=False),
            sa.Column("semester", sa.String(length=40), nullable=False),
            sa.Column("working_days", _JSON, nullable=False),
            sa.Column("default_settings", _JSON, nullable=False),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["faculty_id"], ["faculties.id"], name="fk_tt_terms_faculty_id", ondelete="RESTRICT"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("faculty_id", "name", name="uq_tt_terms_faculty_name"),
        )
        bind.execute(
            sa.text(
                "INSERT INTO _tt_terms_new "
                "(id, faculty_id, name, academic_year, semester, working_days, default_settings, created_by, created_at, updated_at) "
                "SELECT id, :fid, name, academic_year, semester, working_days, default_settings, created_by, created_at, updated_at "
                "FROM tt_terms"
            ),
            {"fid": computing_id},
        )
        op.drop_table("tt_terms")
        op.rename_table("_tt_terms_new", "tt_terms")
        op.create_index("ix_tt_terms_faculty_id", "tt_terms", ["faculty_id"])

        # Rebuild tt_departments with nullable faculty_id + UNIQUE(faculty_id, code) (dropping unnamed UNIQUE(code))
        op.create_table(
            "_tt_departments_new",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("faculty_id", sa.Integer(), nullable=True),
            sa.Column("code", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=150), nullable=False),
            sa.ForeignKeyConstraint(
                ["faculty_id"],
                ["faculties.id"],
                name="fk_tt_departments_faculty_id",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("faculty_id", "code", name="uq_tt_departments_faculty_code"),
        )
        bind.execute(
            sa.text(
                "INSERT INTO _tt_departments_new (id, faculty_id, code, name) "
                "SELECT id, :fid, code, name FROM tt_departments"
            ),
            {"fid": computing_id},
        )
        op.drop_table("tt_departments")
        op.rename_table("_tt_departments_new", "tt_departments")
        op.create_index("ix_tt_departments_faculty_id", "tt_departments", ["faculty_id"])
        op.execute(sa.text("PRAGMA foreign_keys=ON"))
    else:
        # PostgreSQL / other SQLAlchemy dialects
        op.add_column("tt_terms", sa.Column("faculty_id", sa.Integer(), nullable=True))
        op.add_column("tt_departments", sa.Column("faculty_id", sa.Integer(), nullable=True))

        bind.execute(
            sa.text("UPDATE tt_terms SET faculty_id = :fid WHERE faculty_id IS NULL"),
            {"fid": computing_id},
        )
        bind.execute(
            sa.text("UPDATE tt_departments SET faculty_id = :fid WHERE faculty_id IS NULL"),
            {"fid": computing_id},
        )

        old_terms_uc = _find_unique_constraint_name(bind, "tt_terms", ["name"])
        if old_terms_uc is not None:
            op.drop_constraint(old_terms_uc, "tt_terms", type_="unique")
        op.alter_column("tt_terms", "faculty_id", existing_type=sa.Integer(), nullable=False)
        op.create_index("ix_tt_terms_faculty_id", "tt_terms", ["faculty_id"])
        op.create_foreign_key(
            "fk_tt_terms_faculty_id",
            "tt_terms",
            "faculties",
            ["faculty_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        op.create_unique_constraint(
            "uq_tt_terms_faculty_name", "tt_terms", ["faculty_id", "name"]
        )

        old_depts_uc = _find_unique_constraint_name(bind, "tt_departments", ["code"])
        if old_depts_uc is not None:
            op.drop_constraint(old_depts_uc, "tt_departments", type_="unique")
        op.create_index("ix_tt_departments_faculty_id", "tt_departments", ["faculty_id"])
        op.create_foreign_key(
            "fk_tt_departments_faculty_id",
            "tt_departments",
            "faculties",
            ["faculty_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        op.create_unique_constraint(
            "uq_tt_departments_faculty_code", "tt_departments", ["faculty_id", "code"]
        )


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "sqlite":
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))
        op.create_table(
            "_tt_departments_old",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("code", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=150), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("code"),
        )
        op.execute(
            sa.text(
                "INSERT INTO _tt_departments_old (id, code, name) "
                "SELECT id, code, name FROM tt_departments"
            )
        )
        op.drop_index("ix_tt_departments_faculty_id", table_name="tt_departments")
        op.drop_table("tt_departments")
        op.rename_table("_tt_departments_old", "tt_departments")

        op.create_table(
            "_tt_terms_old",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("name", sa.String(length=150), nullable=False),
            sa.Column("academic_year", sa.String(length=40), nullable=False),
            sa.Column("semester", sa.String(length=40), nullable=False),
            sa.Column("working_days", _JSON, nullable=False),
            sa.Column("default_settings", _JSON, nullable=False),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("name"),
        )
        op.execute(
            sa.text(
                "INSERT INTO _tt_terms_old "
                "(id, name, academic_year, semester, working_days, default_settings, created_by, created_at, updated_at) "
                "SELECT id, name, academic_year, semester, working_days, default_settings, created_by, created_at, updated_at "
                "FROM tt_terms"
            )
        )
        op.drop_index("ix_tt_terms_faculty_id", table_name="tt_terms")
        op.drop_table("tt_terms")
        op.rename_table("_tt_terms_old", "tt_terms")
        op.execute(sa.text("PRAGMA foreign_keys=ON"))
    else:
        op.drop_constraint("uq_tt_departments_faculty_code", "tt_departments", type_="unique")
        op.drop_constraint("fk_tt_departments_faculty_id", "tt_departments", type_="foreignkey")
        op.drop_index("ix_tt_departments_faculty_id", table_name="tt_departments")
        op.drop_column("tt_departments", "faculty_id")
        op.create_unique_constraint("tt_departments_code_key", "tt_departments", ["code"])

        op.drop_constraint("uq_tt_terms_faculty_name", "tt_terms", type_="unique")
        op.drop_constraint("fk_tt_terms_faculty_id", "tt_terms", type_="foreignkey")
        op.drop_index("ix_tt_terms_faculty_id", table_name="tt_terms")
        op.drop_column("tt_terms", "faculty_id")
        op.create_unique_constraint("tt_terms_name_key", "tt_terms", ["name"])

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("fk_users_faculty_id", type_="foreignkey")
        batch_op.drop_index("ix_users_faculty_id")
        batch_op.drop_column("faculty_id")

    op.drop_index("ix_faculties_code", table_name="faculties")
    op.drop_table("faculties")
