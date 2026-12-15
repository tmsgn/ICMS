"""create timetable module tables (tt_*)

Revision ID: 0003_timetable_tables
Revises: 0002_core_hardening
Create Date: 2026-12-15
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_timetable_tables"
down_revision = "0002_core_hardening"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "tt_terms",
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

    op.create_table(
        "tt_departments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )

    op.create_table(
        "tt_time_blocks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("start_minute", sa.Integer(), nullable=False),
        sa.Column("end_minute", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("band", sa.Integer(), nullable=True),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "code", name="uq_tt_time_blocks_term_code"),
    )
    op.create_index("ix_tt_time_blocks_term_id", "tt_time_blocks", ["term_id"])

    op.create_table(
        "tt_rooms",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=150), nullable=False),
        sa.Column("building", sa.String(length=150), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("room_type", sa.String(length=64), nullable=False),
        sa.Column("is_lab", sa.Boolean(), nullable=False),
        sa.Column("has_projector", sa.Boolean(), nullable=False),
        sa.Column("features", _JSON, nullable=False),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "code", name="uq_tt_rooms_term_code"),
    )
    op.create_index("ix_tt_rooms_term_id", "tt_rooms", ["term_id"])

    op.create_table(
        "tt_sections",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("department_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=150), nullable=False),
        sa.Column("program", sa.String(length=150), nullable=False),
        sa.Column("year_of_study_label", sa.String(length=64), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("enrollment", sa.Integer(), nullable=False),
        sa.Column("group1_enrollment", sa.Integer(), nullable=False),
        sa.Column("group2_enrollment", sa.Integer(), nullable=False),
        sa.Column("home_room_id", sa.Integer(), nullable=True),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["department_id"], ["tt_departments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["home_room_id"], ["tt_rooms.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "code", name="uq_tt_sections_term_code"),
    )
    op.create_index("ix_tt_sections_term_id", "tt_sections", ["term_id"])
    op.create_index("ix_tt_sections_department_id", "tt_sections", ["department_id"])

    op.create_table(
        "tt_courses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("credits", sa.Integer(), nullable=True),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "code", name="uq_tt_courses_term_code"),
    )
    op.create_index("ix_tt_courses_term_id", "tt_courses", ["term_id"])

    op.create_table(
        "tt_teachers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("staff_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("title", sa.String(length=64), nullable=False),
        sa.Column("available_days", _JSON, nullable=False),
        sa.Column("available_from_minute", sa.Integer(), nullable=True),
        sa.Column("available_to_minute", sa.Integer(), nullable=True),
        sa.Column("max_minutes_per_day", sa.Integer(), nullable=True),
        sa.Column("max_minutes_per_week", sa.Integer(), nullable=True),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "name", name="uq_tt_teachers_term_name"),
    )
    op.create_index("ix_tt_teachers_term_id", "tt_teachers", ["term_id"])
    op.create_index(
        "uq_tt_teachers_term_staff_id_not_null",
        "tt_teachers",
        ["term_id", "staff_id"],
        unique=True,
        postgresql_where=sa.text("staff_id IS NOT NULL"),
        sqlite_where=sa.text("staff_id IS NOT NULL"),
    )

    op.create_table(
        "tt_offerings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("session_type", sa.String(length=32), nullable=False),
        sa.Column("is_lab", sa.Boolean(), nullable=False),
        sa.Column("weekly_frequency", sa.Integer(), nullable=False),
        sa.Column("consecutive_periods", sa.Integer(), nullable=False),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("group_code", sa.String(length=16), nullable=True),
        sa.Column("min_capacity", sa.Integer(), nullable=False),
        sa.Column("required_room_type", sa.String(length=64), nullable=False),
        sa.Column("required_features", _JSON, nullable=False),
        sa.Column("pair_key", sa.String(length=64), nullable=False),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["course_id"], ["tt_courses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "code", name="uq_tt_offerings_term_code"),
    )
    op.create_index("ix_tt_offerings_term_id", "tt_offerings", ["term_id"])
    op.create_index("ix_tt_offerings_course_id", "tt_offerings", ["course_id"])

    op.create_table(
        "tt_offering_sections",
        sa.Column("offering_id", sa.Integer(), nullable=False),
        sa.Column("section_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["offering_id"], ["tt_offerings.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["section_id"], ["tt_sections.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("offering_id", "section_id"),
    )

    op.create_table(
        "tt_offering_teachers",
        sa.Column("offering_id", sa.Integer(), nullable=False),
        sa.Column("teacher_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["offering_id"], ["tt_offerings.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["teacher_id"], ["tt_teachers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("offering_id", "teacher_id"),
    )

    op.create_table(
        "tt_versions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("schedule_type", sa.String(length=16), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("settings_json", _JSON, nullable=False),
        sa.Column("objective_value", sa.Float(), nullable=True),
        sa.Column("objective_bound", sa.Float(), nullable=True),
        sa.Column("objective_gap_percent", sa.Float(), nullable=True),
        sa.Column("solver_status", sa.String(length=32), nullable=False),
        sa.Column("runtime_ms", sa.Integer(), nullable=True),
        sa.Column("first_solution_ms", sa.Integer(), nullable=True),
        sa.Column("metrics_json", _JSON, nullable=False),
        sa.Column("manually_edited", sa.Boolean(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "term_id", "schedule_type", "version_number", name="uq_tt_versions_term_type_num"
        ),
    )
    op.create_index("ix_tt_versions_term_id", "tt_versions", ["term_id"])
    op.create_index("ix_tt_versions_schedule_type", "tt_versions", ["schedule_type"])
    op.create_index("ix_tt_versions_status", "tt_versions", ["status"])
    op.create_index(
        "uq_tt_versions_single_published",
        "tt_versions",
        ["term_id", "schedule_type"],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
        sqlite_where=sa.text("status = 'published'"),
    )

    op.create_table(
        "tt_generation_jobs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("schedule_type", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("time_limit_seconds", sa.Integer(), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("settings_snapshot", _JSON, nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=True),
        sa.Column("diagnostics", _JSON, nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_id"], ["tt_versions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tt_generation_jobs_term_id", "tt_generation_jobs", ["term_id"])
    op.create_index("ix_tt_generation_jobs_status", "tt_generation_jobs", ["status"])

    op.create_table(
        "tt_placed_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("offering_id", sa.Integer(), nullable=False),
        sa.Column("occurrence", sa.Integer(), nullable=False),
        sa.Column("day", sa.Integer(), nullable=False),
        sa.Column("start_minute", sa.Integer(), nullable=False),
        sa.Column("end_minute", sa.Integer(), nullable=False),
        sa.Column("start_period_code", sa.String(length=32), nullable=False),
        sa.Column("room_id", sa.Integer(), nullable=False),
        sa.Column("group_code", sa.String(length=16), nullable=True),
        sa.ForeignKeyConstraint(["version_id"], ["tt_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["offering_id"], ["tt_offerings.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["room_id"], ["tt_rooms.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tt_placed_sessions_version_id", "tt_placed_sessions", ["version_id"])
    op.create_index("ix_tt_placed_sessions_offering_id", "tt_placed_sessions", ["offering_id"])

    op.create_table(
        "tt_violations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["version_id"], ["tt_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tt_violations_version_id", "tt_violations", ["version_id"])
    op.create_index("ix_tt_violations_kind", "tt_violations", ["kind"])

    op.create_table(
        "tt_exam_slots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=150), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "code", name="uq_tt_exam_slots_term_code"),
    )
    op.create_index("ix_tt_exam_slots_term_id", "tt_exam_slots", ["term_id"])

    op.create_table(
        "tt_exam_invigilators",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("available_days", _JSON, nullable=False),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "name", name="uq_tt_exam_invigilators_term_name"),
    )
    op.create_index("ix_tt_exam_invigilators_term_id", "tt_exam_invigilators", ["term_id"])

    op.create_table(
        "tt_exams",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("term_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("course_code", sa.String(length=64), nullable=False),
        sa.Column("course_name", sa.String(length=200), nullable=False),
        sa.Column("common_group", sa.String(length=64), nullable=False),
        sa.Column("min_capacity", sa.Integer(), nullable=False),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["term_id"], ["tt_terms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("term_id", "code", name="uq_tt_exams_term_code"),
    )
    op.create_index("ix_tt_exams_term_id", "tt_exams", ["term_id"])

    op.create_table(
        "tt_exam_sections",
        sa.Column("exam_id", sa.Integer(), nullable=False),
        sa.Column("section_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["exam_id"], ["tt_exams.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["section_id"], ["tt_sections.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("exam_id", "section_id"),
    )

    op.create_table(
        "tt_exam_invigilator_links",
        sa.Column("exam_id", sa.Integer(), nullable=False),
        sa.Column("invigilator_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["exam_id"], ["tt_exams.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invigilator_id"], ["tt_exam_invigilators.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("exam_id", "invigilator_id"),
    )

    op.create_table(
        "tt_exam_placements",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("exam_id", sa.Integer(), nullable=False),
        sa.Column("day_label", sa.String(length=64), nullable=False),
        sa.Column("slot_id", sa.Integer(), nullable=False),
        sa.Column("room_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["version_id"], ["tt_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["exam_id"], ["tt_exams.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["slot_id"], ["tt_exam_slots.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["room_id"], ["tt_rooms.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tt_exam_placements_version_id", "tt_exam_placements", ["version_id"])
    op.create_index("ix_tt_exam_placements_exam_id", "tt_exam_placements", ["exam_id"])


def downgrade() -> None:
    for table in (
        "tt_exam_placements",
        "tt_exam_invigilator_links",
        "tt_exam_sections",
        "tt_exams",
        "tt_exam_invigilators",
        "tt_exam_slots",
        "tt_violations",
        "tt_placed_sessions",
        "tt_generation_jobs",
        "tt_versions",
        "tt_offering_teachers",
        "tt_offering_sections",
        "tt_offerings",
        "tt_teachers",
        "tt_courses",
        "tt_sections",
        "tt_rooms",
        "tt_time_blocks",
        "tt_departments",
        "tt_terms",
    ):
        op.drop_table(table)
