"""Task 9: move, swap, unassign and assign while a cycle is generated."""

from __future__ import annotations

from sqlalchemy import select

from app.core.audit import AuditLog
from app.core.roles import ROLE_DORM_OFFICER
from app.modules.dorm.models import DormAllocation, DormBed, DormBlock, DormCycle, DormCycleStudent, DormRoom

from .conftest import auth, make_user, seeded_cycle, students

INV = [["M1", None, "M", "101", None, 3, None], ["F1", None, "F", "201", None, 3, None]]


def _setup(dorm_env, male=2, female=1, extra_male=0):
    _app, db, client = dorm_env
    h = auth(make_user(db, ROLE_DORM_OFFICER))
    rows = students(male + extra_male, "M", "2016", "SE") + students(female, "F", "2016", "SE")
    inv = INV if not extra_male else [["M1", None, "M", "101", None, male, None], INV[1]]
    cycle_id = seeded_cycle(client, h, inv, rows, generate=True)
    return db, client, h, cycle_id


def _alloc(db, cs_id):
    db.expire_all()
    return db.scalar(select(DormAllocation).where(DormAllocation.cycle_student_id == cs_id))


def _cs(db, sex):
    return [c.id for c in db.scalars(select(DormCycleStudent).where(DormCycleStudent.sex == sex).order_by(DormCycleStudent.id))]


def _beds(db, block):
    return [b.id for b in db.scalars(select(DormBed).join(DormRoom).join(DormBlock)
                                     .where(DormBlock.code == block).order_by(DormBed.id))]


def _post(client, h, cycle_id, action, body):
    return client.post(f"/dorm/cycles/{cycle_id}/{action}", json=body, headers=h)


def test_move_to_empty_bed(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    m = _cs(db, "M")[0]
    free = _beds(db, "M1")[2]
    resp = _post(client, h, cid, "move", {"cycle_student_id": m, "bed_id": free})
    assert resp.status_code == 200, resp.text
    assert _alloc(db, m).bed_id == free and _alloc(db, m).basis == "manual"
    assert "blocks" in resp.json() and "summary" in resp.json()


def test_move_to_taken_bed_409(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    a, b = _cs(db, "M")
    resp = _post(client, h, cid, "move", {"cycle_student_id": a, "bed_id": _alloc(db, b).bed_id})
    assert resp.status_code == 409 and resp.json()["detail"] == "Bed is already taken."


def test_move_to_wrong_sex_block_409_message(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    f = _cs(db, "F")[0]
    name = db.get(DormCycleStudent, f)
    resp = _post(client, h, cid, "move", {"cycle_student_id": f, "bed_id": _beds(db, "M1")[2]})
    assert resp.status_code == 409
    assert resp.json()["detail"].endswith("is female; block M1 is for male students.")


def test_move_to_unavailable_bed_409(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    m = _cs(db, "M")[0]
    free = _beds(db, "M1")[2]
    client.request("PATCH", f"/dorm/beds/{free}", json={"is_available": False}, headers=h)
    resp = _post(client, h, cid, "move", {"cycle_student_id": m, "bed_id": free})
    assert resp.status_code == 409 and resp.json()["detail"] == "Bed is unavailable."


def test_move_unknown_student_or_bed_404(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    m = _cs(db, "M")[0]
    assert _post(client, h, cid, "move", {"cycle_student_id": 9999, "bed_id": _beds(db, "M1")[2]}).status_code == 404
    assert _post(client, h, cid, "move", {"cycle_student_id": m, "bed_id": 9999}).status_code == 404
    assert _post(client, h, cid, "move", {"cycle_student_id": m}).status_code == 422


def test_student_from_another_cycle_404(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    other = client.post("/dorm/cycles", json={"name": "Other", "academic_year": "2019", "semester": "2"}, headers=h).json()
    db.get(DormCycle, other["id"]).status = "generated"
    db.commit()
    m = _cs(db, "M")[0]
    assert _post(client, h, other["id"], "unassign", {"cycle_student_id": m}).status_code == 404


def test_swap_same_sex(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    a, b = _cs(db, "M")
    bed_a, bed_b = _alloc(db, a).bed_id, _alloc(db, b).bed_id
    resp = _post(client, h, cid, "swap", {"first_id": a, "second_id": b})
    assert resp.status_code == 200, resp.text
    assert (_alloc(db, a).bed_id, _alloc(db, b).bed_id) == (bed_b, bed_a)
    assert _alloc(db, a).basis == _alloc(db, b).basis == "manual"
    assert _post(client, h, cid, "swap", {"first_id": a, "second_id": a}).status_code == 409


def test_swap_across_sex_blocks_409(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    m, f = _cs(db, "M")[0], _cs(db, "F")[0]
    before = (_alloc(db, m).bed_id, _alloc(db, f).bed_id)
    resp = _post(client, h, cid, "swap", {"first_id": m, "second_id": f})
    assert resp.status_code == 409 and "is male; block F1 is for female students." in resp.json()["detail"]
    assert (_alloc(db, m).bed_id, _alloc(db, f).bed_id) == before


def test_swap_needs_both_placed(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    a, b = _cs(db, "M")
    _post(client, h, cid, "unassign", {"cycle_student_id": b})
    resp = _post(client, h, cid, "swap", {"first_id": a, "second_id": b})
    assert resp.status_code == 409 and resp.json()["detail"] == "Student has no bed; use assign."


def test_unassign_moves_to_unplaced_with_admin_reason(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    m = _cs(db, "M")[0]
    resp = _post(client, h, cid, "unassign", {"cycle_student_id": m})
    assert resp.status_code == 200 and _alloc(db, m) is None
    unplaced = client.get(f"/dorm/cycles/{cid}/unplaced", headers=h).json()
    assert [(u["cycle_student_id"], u["reason"]) for u in unplaced] == [(m, "Unassigned by administrator")]
    again = _post(client, h, cid, "unassign", {"cycle_student_id": m})
    assert again.status_code == 409 and again.json()["detail"] == "Student has no bed; use assign."


def test_assign_unplaced_student(dorm_env):
    db, client, h, cid = _setup(dorm_env, male=2, extra_male=1)   # 3 male students, 2 male beds
    unplaced = client.get(f"/dorm/cycles/{cid}/unplaced", headers=h).json()
    assert len(unplaced) == 1 and unplaced[0]["reason"].startswith("No free bed")
    loner = unplaced[0]["cycle_student_id"]
    placed = [c for c in _cs(db, "M") if c != loner][0]
    freed = _alloc(db, placed).bed_id
    _post(client, h, cid, "unassign", {"cycle_student_id": placed})
    resp = _post(client, h, cid, "assign", {"cycle_student_id": loner, "bed_id": freed})
    assert resp.status_code == 200, resp.text
    assert _alloc(db, loner).bed_id == freed and _alloc(db, loner).basis == "manual"
    reasons = {u["cycle_student_id"]: u["reason"] for u in client.get(f"/dorm/cycles/{cid}/unplaced", headers=h).json()}
    assert reasons == {placed: "Unassigned by administrator"}
    resp = _post(client, h, cid, "assign", {"cycle_student_id": loner, "bed_id": freed})
    assert resp.status_code == 409 and resp.json()["detail"] == "Student already has a bed; use move."


def test_assign_excluded_student_refused(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    f = _cs(db, "F")[0]
    _post(client, h, cid, "unassign", {"cycle_student_id": f})
    db.get(DormCycleStudent, f).status = "excluded"
    db.commit()
    resp = _post(client, h, cid, "assign", {"cycle_student_id": f, "bed_id": _beds(db, "F1")[0]})
    assert resp.status_code == 409 and "excluded" in resp.json()["detail"]


def test_changes_refused_unless_generated(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    m = _cs(db, "M")[0]
    free = _beds(db, "M1")[2]
    for status in ("draft", "approved", "published", "closed"):
        db.get(DormCycle, cid).status = status
        db.commit()
        for action, body in (("move", {"cycle_student_id": m, "bed_id": free}),
                             ("unassign", {"cycle_student_id": m}),
                             ("assign", {"cycle_student_id": m, "bed_id": free}),
                             ("swap", {"first_id": m, "second_id": _cs(db, "M")[1]})):
            resp = _post(client, h, cid, action, body)
            assert resp.status_code == 409, (status, action, resp.status_code)
            assert status in resp.json()["detail"]


def test_manual_change_basis_and_audit(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    a, b = _cs(db, "M")
    free = _beds(db, "M1")[2]
    _post(client, h, cid, "move", {"cycle_student_id": a, "bed_id": free})
    _post(client, h, cid, "swap", {"first_id": a, "second_id": b})
    left = _alloc(db, a).bed_id
    _post(client, h, cid, "unassign", {"cycle_student_id": a})
    assert _post(client, h, cid, "assign", {"cycle_student_id": a, "bed_id": free}).status_code == 409, \
        "after the swap, the moved-to bed belongs to b"
    assert _post(client, h, cid, "assign", {"cycle_student_id": a, "bed_id": left}).status_code == 200
    actions = [e.action for e in db.scalars(select(AuditLog).where(AuditLog.action.in_(
        ("dorm_move", "dorm_swap", "dorm_unassign", "dorm_assign"))).order_by(AuditLog.id))]
    assert actions == ["dorm_move", "dorm_swap", "dorm_unassign", "dorm_assign"]
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "dorm_move"))
    assert entry.entity_id == str(cid) and entry.details["cycle_student_id"] == a
    view = client.get(f"/dorm/cycles/{cid}/allocation", headers=h).json()
    bases = {bed["student"]["cycle_student_id"]: bed["basis"] for blk in view["blocks"] for r in blk["rooms"]
             for bed in r["beds"] if bed["student"]}
    assert bases[a] == "manual"


def test_move_to_own_bed_409(dorm_env):
    db, client, h, cid = _setup(dorm_env)
    m = _cs(db, "M")[0]
    resp = _post(client, h, cid, "move", {"cycle_student_id": m, "bed_id": _alloc(db, m).bed_id})
    assert resp.status_code == 409 and resp.json()["detail"] == "Student is already on this bed."
