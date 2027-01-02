"""Dorm tables: the migration creates them and the database enforces the hard uniqueness rules."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError

from app.core.roles import ROLE_DORM_PROCTOR
from app.core.students import Student
from app.modules.dorm.models import (
    ALLOCATION_BASES,
    CYCLE_STATUSES,
    DEFAULT_CYCLE_SETTINGS,
    DEFAULT_ROOM_CAPACITY,
    EDITABLE_STATUSES,
    VERIFICATION_RESULTS,
    DormAllocation,
    DormBed,
    DormBlock,
    DormCycle,
    DormCycleStudent,
    DormProctor,
    DormProctorBlock,
    DormRoom,
)

from tests.dorm.conftest import make_user

DORM_TABLES = {
    "dorm_blocks", "dorm_rooms", "dorm_beds", "dorm_proctors", "dorm_proctor_blocks",
    "dorm_cycles", "dorm_cycle_students", "dorm_allocations", "dorm_verifications",
}
BACKEND = Path(__file__).resolve().parents[2]


def _alembic(db_file: Path, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file.as_posix()}"}
    proc = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                          capture_output=True, text=True)
    assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"


def test_alembic_upgrade_creates_dorm_tables_and_downgrade_removes_them(tmp_path):
    db_file = tmp_path / "dorm_mig.db"
    _alembic(db_file, "upgrade", "head")
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        assert DORM_TABLES <= set(inspect(engine).get_table_names())
        uniques = {u["name"] for u in inspect(engine).get_unique_constraints("dorm_allocations")}
        assert {"uq_dorm_alloc_cycle_bed", "uq_dorm_alloc_cycle_student"} <= uniques
    finally:
        engine.dispose()
    _alembic(db_file, "downgrade", "0011_mid_final_exam_schedules")  # drops 0013 then 0012
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        assert not DORM_TABLES & set(inspect(engine).get_table_names())
        assert "students" in inspect(engine).get_table_names()  # core tables untouched
    finally:
        engine.dispose()
    _alembic(db_file, "upgrade", "head")  # and it can come back


def test_constants():
    assert CYCLE_STATUSES == ("draft", "generated", "approved", "published", "closed")
    assert EDITABLE_STATUSES == ("draft", "generated")
    assert ALLOCATION_BASES == ("grouped", "department_mix", "batch_overflow", "manual")
    assert VERIFICATION_RESULTS == ("present", "absent", "discrepancy")
    assert DEFAULT_ROOM_CAPACITY == 6
    assert DEFAULT_CYCLE_SETTINGS == {
        "batch_order": [], "department_order": [],
        "fresh_block_per_batch": True, "allow_batch_overflow": True,
    }


def _seed(db):
    """A block with one room of two beds, a cycle, and two cycle students."""
    block = DormBlock(code="B1", name="Block 1", sex="M", sort_order=1)
    db.add(block)
    db.flush()
    room = DormRoom(block_id=block.id, code="101", capacity=2)
    db.add(room)
    db.flush()
    beds = [DormBed(room_id=room.id, label=str(i)) for i in (1, 2)]
    cycle = DormCycle(name="2019 E.C. Semester 1", academic_year="2019", semester="1")
    students = [Student(student_id=f"BDU160000{i}", full_name=f"S{i}", department="SE") for i in (1, 2)]
    db.add_all([*beds, cycle, *students])
    db.flush()
    cs = [DormCycleStudent(cycle_id=cycle.id, student_pk=s.id, sex="M", batch="2016", department="SE")
          for s in students]
    db.add_all(cs)
    db.commit()
    return cycle, beds, cs


def test_defaults(dorm_env):
    _app, db, _client = dorm_env
    cycle, beds, cs = _seed(db)
    db.refresh(cycle)
    assert cycle.status == "draft"
    assert cycle.settings == DEFAULT_CYCLE_SETTINGS
    assert beds[0].is_available is True
    assert cs[0].status == "regular"
    # mutating one cycle's settings must not leak into the module default
    cycle.settings["batch_order"].append("2016")
    assert DEFAULT_CYCLE_SETTINGS["batch_order"] == []
    db.rollback()


def test_settings_key_changes_are_saved(dorm_env):
    """Assigning a settings key persists (MutableDict); the stored value survives a fresh session."""
    _app, db, _client = dorm_env
    cycle, _beds, _cs = _seed(db)
    cycle.settings["batch_order"] = ["2017", "2016"]
    cycle.last_run = {"placed": 3}
    db.commit()
    db.expire_all()
    again = db.get(DormCycle, cycle.id)
    assert again.settings["batch_order"] == ["2017", "2016"]
    assert again.settings["fresh_block_per_batch"] is True
    assert again.last_run == {"placed": 3}


def test_raw_insert_uses_server_defaults(dorm_env):
    """Rows inserted outside the ORM (seed scripts, SQL) get the same defaults."""
    from sqlalchemy import text
    _app, db, _client = dorm_env
    db.execute(text("INSERT INTO dorm_blocks (code, sex) VALUES ('RAW', 'F')"))
    db.commit()
    row = db.execute(text("SELECT name, sort_order, is_active FROM dorm_blocks WHERE code='RAW'")).one()
    assert tuple(row) == ("", 0, 1)


def test_allocation_bed_unique_per_cycle(dorm_env):
    _app, db, _client = dorm_env
    cycle, beds, cs = _seed(db)
    db.add_all([
        DormAllocation(cycle_id=cycle.id, cycle_student_id=cs[0].id, bed_id=beds[0].id, basis="grouped"),
        DormAllocation(cycle_id=cycle.id, cycle_student_id=cs[1].id, bed_id=beds[0].id, basis="grouped"),
    ])
    with pytest.raises(IntegrityError):
        db.commit()


def test_allocation_student_unique_per_cycle(dorm_env):
    _app, db, _client = dorm_env
    cycle, beds, cs = _seed(db)
    db.add_all([
        DormAllocation(cycle_id=cycle.id, cycle_student_id=cs[0].id, bed_id=beds[0].id, basis="grouped"),
        DormAllocation(cycle_id=cycle.id, cycle_student_id=cs[0].id, bed_id=beds[1].id, basis="grouped"),
    ])
    with pytest.raises(IntegrityError):
        db.commit()


def test_same_bed_allowed_in_different_cycles(dorm_env):
    _app, db, _client = dorm_env
    cycle, beds, cs = _seed(db)
    other = DormCycle(name="2019 E.C. Semester 2", academic_year="2019", semester="2")
    db.add(other)
    db.flush()
    other_cs = DormCycleStudent(cycle_id=other.id, student_pk=cs[0].student_pk, sex="M", batch="2016",
                                department="SE")
    db.add(other_cs)
    db.flush()
    db.add_all([
        DormAllocation(cycle_id=cycle.id, cycle_student_id=cs[0].id, bed_id=beds[0].id, basis="grouped"),
        DormAllocation(cycle_id=other.id, cycle_student_id=other_cs.id, bed_id=beds[0].id, basis="grouped"),
    ])
    db.commit()  # must not raise


@pytest.mark.parametrize(
    "make",
    [
        lambda db, b, r, c: DormBlock(code="B1", name="dup", sex="F"),
        lambda db, b, r, c: DormRoom(block_id=b.id, code="101", capacity=6),
        lambda db, b, r, c: DormBed(room_id=r.id, label="1"),
        lambda db, b, r, c: DormCycle(name="2019 E.C. Semester 1", academic_year="2019", semester="1"),
    ],
    ids=["block_code", "room_code_in_block", "bed_label_in_room", "cycle_name"],
)
def test_inventory_and_cycle_uniques(dorm_env, make):
    _app, db, _client = dorm_env
    cycle, beds, _cs = _seed(db)
    block = db.get(DormBlock, 1)
    room = db.get(DormRoom, 1)
    db.add(make(db, block, room, cycle))
    with pytest.raises(IntegrityError):
        db.commit()


def test_cycle_student_unique_per_cycle(dorm_env):
    _app, db, _client = dorm_env
    cycle, _beds, cs = _seed(db)
    db.add(DormCycleStudent(cycle_id=cycle.id, student_pk=cs[0].student_pk, sex="M", batch="2016",
                            department="SE"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_proctor_profile_and_block_links_are_unique(dorm_env):
    _app, db, _client = dorm_env
    _seed(db)
    user = make_user(db, ROLE_DORM_PROCTOR)
    db.add(DormProctor(user_id=user.id, full_name="Abebe K.", phone="0911000000"))
    db.add(DormProctorBlock(user_id=user.id, block_id=1))
    db.commit()
    db.add(DormProctorBlock(user_id=user.id, block_id=1))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(DormProctor(user_id=user.id, full_name="Again"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_deleting_a_student_with_a_cycle_row_is_refused(dorm_env):
    """students.id is RESTRICT from dorm_cycle_students: a placed student can't vanish silently."""
    _app, db, _client = dorm_env
    _cycle, _beds, cs = _seed(db)
    db.delete(db.get(Student, cs[0].student_pk))
    with pytest.raises(IntegrityError):
        db.commit()


def test_migration_matches_models(tmp_path):
    """The dorm tables built by Alembic match the ORM models (no column/index/FK drift)."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.core.db import Base

    db_file = tmp_path / "dorm_drift.db"
    _alembic(db_file, "upgrade", "head")
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"compare_type": True, "compare_server_default": True})
            diffs = compare_metadata(ctx, Base.metadata)
    finally:
        engine.dispose()

    def touches_dorm(diff) -> bool:
        # Known SQLite reflection quirk: an empty-string server default reads back as "''" and
        # never compares equal to the model's "". Every other default is compared for real.
        if diff[0] == "modify_default" and diff[2:4] == ("dorm_blocks", "name"):
            return False
        return "dorm_" in repr(diff)

    flat = []
    for d in diffs:
        flat.extend(d if isinstance(d, list) else [d])
    assert [d for d in flat if touches_dorm(d)] == []



def test_dorm_models_do_not_change_the_shared_json_type(tmp_path):
    """Regression: loading the dorm models must not make shared JSON columns dict-only.

    Another module's list-valued JSON column (built on app.core.db.JSONBVariant) must still
    accept a list after app.modules.dorm.models is imported.
    """
    from sqlalchemy import Column, Integer
    from sqlalchemy.orm import DeclarativeBase, Session

    import app.modules.dorm.models  # noqa: F401  (already imported; make the dependency explicit)
    from app.core.db import JSONBVariant

    class _B(DeclarativeBase):
        pass

    class _Other(_B):
        __tablename__ = "other_module_rows"
        id = Column(Integer, primary_key=True)
        days = Column(JSONBVariant, nullable=False)

    engine = create_engine(f"sqlite:///{(tmp_path / 'json.db').as_posix()}")
    try:
        _B.metadata.create_all(engine)
        with Session(engine) as s:
            s.add(_Other(days=[1, 2, 3]))   # raised ValueError when MutableDict wrapped JSONBVariant
            s.commit()
            assert s.query(_Other).one().days == [1, 2, 3]
    finally:
        engine.dispose()
