"""Task 8: generate an allocation, the review view and the unplaced list."""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.audit import AuditLog
from app.core.roles import ROLE_DORM_OFFICER
from app.modules.dorm.models import DormAllocation, DormBed, DormCycle
from app.modules.dorm.service import bed_status

from .conftest import auth, make_user, seeded_cycle, students

TWO_MALE = [["M1", None, "M", "101", None, 6, None], ["M2", None, "M", "201", None, 6, None]]


def _officer(db):
    return auth(make_user(db, ROLE_DORM_OFFICER))


def _view(client, h, cycle_id):
    resp = client.get(f"/dorm/cycles/{cycle_id}/allocation", headers=h)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _room_students(view, block_code):
    block = next(b for b in view["blocks"] if b["code"] == block_code)
    return [bed["student"] for room in block["rooms"] for bed in room["beds"] if bed["student"]]


def test_bed_status_rules():
    assert bed_status(False, True, None) == "unavailable"
    assert bed_status(True, False, None) == "vacant"
    assert bed_status(True, True, None) == "assigned"
    assert bed_status(True, True, "absent") == "assigned"
    assert bed_status(True, True, "present") == "verified"


def test_generate_places_and_sets_generated(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    rows = students(5, "M", "2016", "SE") + students(3, "M", "2016", "CS")
    cycle_id = seeded_cycle(client, h, TWO_MALE, rows)
    resp = client.post(f"/dorm/cycles/{cycle_id}/generate", headers=h)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "generated"
    assert (body["summary"]["placed"], body["summary"]["total_students"]) == (8, 8)
    view = _view(client, h, cycle_id)
    m1, m2 = _room_students(view, "M1"), _room_students(view, "M2")
    # default department order is alphabetical: CS fills first, SE continues in the same block
    assert [s["department"] for s in m1] == ["CS"] * 3 + ["SE"] * 3
    assert [s["department"] for s in m2] == ["SE"] * 2
    room1 = view["blocks"][0]["rooms"][0]
    assert room1["basis_set"] == ["department_mix"] and room1["assigned"] == 6 and room1["usable_beds"] == 6
    assert room1["departments"] == ["CS", "SE"] and room1["batches"] == ["2016"]


def test_generate_twice_replaces_allocations(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, TWO_MALE, students(7, "M", "2016", "SE"), generate=True)
    first = sorted(db.execute(select(DormAllocation.cycle_student_id, DormAllocation.bed_id)).all())
    assert client.post(f"/dorm/cycles/{cycle_id}/generate", headers=h).status_code == 200
    second = sorted(db.execute(select(DormAllocation.cycle_student_id, DormAllocation.bed_id)).all())
    assert first == second and len(second) == 7


def test_unavailable_beds_skipped(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, TWO_MALE, students(6, "M", "2016", "SE"))
    bed6 = db.scalar(select(DormBed).where(DormBed.label == "6"))
    client.request("PATCH", f"/dorm/beds/{bed6.id}", json={"is_available": False}, headers=h)
    client.post(f"/dorm/cycles/{cycle_id}/generate", headers=h)
    assert bed6.id not in set(db.scalars(select(DormAllocation.bed_id)))
    beds = _view(client, h, cycle_id)["blocks"][0]["rooms"][0]["beds"]
    assert beds[5]["status"] == "unavailable" and beds[5]["student"] is None


def test_unavailable_room_and_excluded_students(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    inv = [["M1", None, "M", "101", None, 6, "no"], ["M1", None, "M", "102", None, 6, None]]
    rows = students(2, "M", "2016", "SE") + students(1, "M", "2016", "SE", status="excluded")
    cycle_id = seeded_cycle(client, h, inv, rows, generate=True)
    view = _view(client, h, cycle_id)
    assert [r["code"] for r in view["blocks"][0]["rooms"] if r["assigned"]] == ["102"]
    assert view["summary"]["students"] == 3 and view["summary"]["placed"] == 2
    codes = [w["code"] for w in view["warnings"]]
    assert "excluded" in codes
    assert client.get(f"/dorm/cycles/{cycle_id}/unplaced", headers=h).json() == [], \
        "excluded students are not on the unplaced list"


def test_unplaced_list_with_reasons(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, TWO_MALE, students(14, "M", "2016", "SE"), generate=True)
    unplaced = client.get(f"/dorm/cycles/{cycle_id}/unplaced", headers=h).json()
    assert len(unplaced) == 2
    assert all(u["reason"] == "No free bed in male blocks (batch 2016)" for u in unplaced)
    assert set(unplaced[0]) >= {"cycle_student_id", "student_id", "full_name", "sex", "batch", "department", "reason"}
    view = _view(client, h, cycle_id)
    assert view["summary"]["unplaced"] == 2
    assert [w["code"] for w in view["warnings"]] == ["unplaced"]


def test_unplaced_before_generation(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, TWO_MALE, students(2, "M", "2016", "SE"))
    unplaced = client.get(f"/dorm/cycles/{cycle_id}/unplaced", headers=h).json()
    assert [u["reason"] for u in unplaced] == ["Not allocated yet"] * 2


def test_view_summary_counts_and_no_violations(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    rows = students(4, "M", "2016", "SE") + students(3, "F", "2016", "SE")
    inv = TWO_MALE + [["F1", None, "F", "301", None, 4, None]]
    cycle_id = seeded_cycle(client, h, inv, rows, generate=True)
    view = _view(client, h, cycle_id)
    assert view["summary"] == {"students": 7, "placed": 7, "unplaced": 0, "violations": 0, "warnings": 0}
    assert view["violations"] == [] and view["cycle"]["id"] == cycle_id
    assert [b["code"] for b in view["blocks"]] == ["M1", "M2", "F1"]
    f1 = view["blocks"][2]
    assert f1["sex"] == "F" and [b["status"] for b in f1["rooms"][0]["beds"]] == ["assigned"] * 3 + ["vacant"]


def test_view_reports_violation_after_bed_disabled(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, TWO_MALE, students(2, "M", "2016", "SE"), generate=True)
    used = db.scalar(select(DormAllocation.bed_id))
    assert client.request("PATCH", f"/dorm/beds/{used}", json={"is_available": False}, headers=h).status_code == 200
    view = _view(client, h, cycle_id)
    assert [v["code"] for v in view["violations"]] == ["unavailable_bed"]
    assert view["summary"]["violations"] == 1


def test_generate_refused_when_approved(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, TWO_MALE, students(2, "M", "2016", "SE"), generate=True)
    db.get(DormCycle, cycle_id).status = "approved"
    db.commit()
    assert client.post(f"/dorm/cycles/{cycle_id}/generate", headers=h).status_code == 409
    assert client.post("/dorm/cycles/9999/generate", headers=h).status_code == 404


def test_generate_writes_audit_and_last_run(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, TWO_MALE, students(13, "M", "2016", "SE"), generate=True)
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "dorm_allocate"))
    assert entry is not None and entry.entity_id == str(cycle_id)
    assert entry.details["placed"] == 12 and entry.details["unplaced"] == 1
    db.expire_all()
    last = db.get(DormCycle, cycle_id).last_run
    assert last["placed"] == 12 and len(last["unplaced"]) == 1 and "ran_at" in last
    assert last["settings"] == db.get(DormCycle, cycle_id).settings


def test_generate_with_no_students_or_beds(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, TWO_MALE, students(3, "F", "2016", "SE"), generate=True)
    assert db.scalar(select(func.count()).select_from(DormAllocation)) == 0
    reasons = {u["reason"] for u in client.get(f"/dorm/cycles/{cycle_id}/unplaced", headers=h).json()}
    assert reasons == {"No free bed in female blocks (batch 2016)"}
