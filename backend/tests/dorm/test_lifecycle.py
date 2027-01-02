"""Task 10: approve, reopen, publish and close."""

from __future__ import annotations

from sqlalchemy import select

from app.core.audit import AuditLog
from app.core.roles import ROLE_DORM_OFFICER
from app.modules.dorm.models import DormAllocation, DormCycle

from .conftest import STUDENT_HEADER, auth, import_inventory, make_user, new_cycle, students, upload, import_students

INV = [["M1", None, "M", "101", None, 6, None]]


def _setup(dorm_env, n=2):
    _app, db, client = dorm_env
    h = auth(make_user(db, ROLE_DORM_OFFICER))
    import_inventory(client, h, INV)
    return db, client, h


def _cycle(client, h, n=2, *, generate=True):
    cid = new_cycle(client, h)
    import_students(client, h, cid, students(n, "M", "2016", "SE"))
    if generate:
        assert client.post(f"/dorm/cycles/{cid}/generate", headers=h).status_code == 200
    return cid


def _act(client, h, cid, action, **params):
    return client.post(f"/dorm/cycles/{cid}/{action}", params=params, headers=h)


def _status(db, cid):
    db.expire_all()
    return db.get(DormCycle, cid).status


def test_approve_clean_cycle(dorm_env):
    db, client, h = _setup(dorm_env)
    cid = _cycle(client, h)
    resp = _act(client, h, cid, "approve")
    assert resp.status_code == 200 and resp.json()["status"] == "approved"
    cycle = db.get(DormCycle, cid)
    db.refresh(cycle)
    assert cycle.approved_by is not None and cycle.approved_at is not None
    assert _act(client, h, cid, "approve").status_code == 409


def test_approve_blocked_by_violation(dorm_env):
    db, client, h = _setup(dorm_env)
    cid = _cycle(client, h)
    used = db.scalar(select(DormAllocation.bed_id))
    client.request("PATCH", f"/dorm/beds/{used}", json={"is_available": False}, headers=h)
    resp = _act(client, h, cid, "approve")
    assert resp.status_code == 409 and "1 rule violation" in resp.json()["detail"]
    assert _status(db, cid) == "generated"


def test_approve_needs_generated(dorm_env):
    db, client, h = _setup(dorm_env)
    cid = _cycle(client, h, generate=False)
    assert _act(client, h, cid, "approve").status_code == 409
    assert _act(client, h, 9999, "approve").status_code == 404


def test_approve_with_unplaced_students_is_allowed(dorm_env):
    db, client, h = _setup(dorm_env)
    cid = _cycle(client, h, n=8)   # 6 beds
    assert _act(client, h, cid, "approve").status_code == 200


def test_reopen_allows_edits_again(dorm_env):
    db, client, h = _setup(dorm_env)
    cid = _cycle(client, h)
    _act(client, h, cid, "approve")
    assert client.post(f"/dorm/cycles/{cid}/generate", headers=h).status_code == 409
    resp = _act(client, h, cid, "reopen")
    assert resp.status_code == 200 and resp.json()["status"] == "generated"
    cycle = db.get(DormCycle, cid)
    db.refresh(cycle)
    assert cycle.approved_by is None and cycle.approved_at is None
    assert client.post(f"/dorm/cycles/{cid}/generate", headers=h).status_code == 200
    assert _act(client, h, cid, "reopen").status_code == 409


def test_publish_requires_approved(dorm_env):
    db, client, h = _setup(dorm_env)
    cid = _cycle(client, h)
    assert _act(client, h, cid, "publish").status_code == 409
    _act(client, h, cid, "approve")
    resp = _act(client, h, cid, "publish")
    assert resp.status_code == 200 and resp.json()["status"] == "published"
    assert db.get(DormCycle, cid).published_at is not None
    assert _act(client, h, cid, "reopen").status_code == 409, "published allocations are frozen"


def test_second_publish_needs_close_previous(dorm_env):
    db, client, h = _setup(dorm_env)
    old = _cycle(client, h)
    _act(client, h, old, "approve")
    _act(client, h, old, "publish")
    new = _cycle(client, h)
    _act(client, h, new, "approve")
    resp = _act(client, h, new, "publish")
    assert resp.status_code == 409
    assert "is published; confirm closing it first." in resp.json()["detail"]
    assert (_status(db, old), _status(db, new)) == ("published", "approved")


def test_publish_with_close_previous_closes_old(dorm_env):
    db, client, h = _setup(dorm_env)
    old = _cycle(client, h)
    _act(client, h, old, "approve")
    _act(client, h, old, "publish")
    new = _cycle(client, h)
    _act(client, h, new, "approve")
    resp = _act(client, h, new, "publish", close_previous="true")
    assert resp.status_code == 200
    assert (_status(db, old), _status(db, new)) == ("closed", "published")
    closes = list(db.scalars(select(AuditLog).where(AuditLog.action == "dorm_close")))
    assert [c.entity_id for c in closes] == [str(old)]


def test_close_makes_read_only(dorm_env):
    db, client, h = _setup(dorm_env)
    cid = _cycle(client, h)
    _act(client, h, cid, "approve")
    assert _act(client, h, cid, "close").status_code == 409, "only a published cycle closes"
    _act(client, h, cid, "publish")
    assert _act(client, h, cid, "close").json()["status"] == "closed"
    assert client.post(f"/dorm/cycles/{cid}/generate", headers=h).status_code == 409
    assert upload(client, f"/dorm/cycles/{cid}/students/import/preview", STUDENT_HEADER,
                  students(1, "M", "2016", "SE"), h).status_code == 409
    cs = db.scalar(select(DormAllocation).where(DormAllocation.cycle_id == cid))
    assert client.post(f"/dorm/cycles/{cid}/unassign", json={"cycle_student_id": cs.cycle_student_id},
                       headers=h).status_code == 409
    assert client.request("PATCH", f"/dorm/cycles/{cid}/settings", json={"fresh_block_per_batch": False},
                          headers=h).status_code == 409
    for action in ("approve", "reopen", "publish", "close"):
        assert _act(client, h, cid, action).status_code == 409, action


def test_closed_cycle_frees_beds_for_inventory_changes(dorm_env):
    db, client, h = _setup(dorm_env)
    cid = _cycle(client, h)
    used = db.scalar(select(DormAllocation.bed_id))
    _act(client, h, cid, "approve")
    _act(client, h, cid, "publish")
    assert client.request("PATCH", f"/dorm/beds/{used}", json={"is_available": False}, headers=h).status_code == 409
    _act(client, h, cid, "close")
    assert client.request("PATCH", f"/dorm/beds/{used}", json={"is_available": False}, headers=h).status_code == 200


def test_lifecycle_audit_actions(dorm_env):
    db, client, h = _setup(dorm_env)
    cid = _cycle(client, h)
    for action in ("approve", "reopen", "approve", "publish", "close"):
        assert _act(client, h, cid, action).status_code == 200, action
    actions = [e.action for e in db.scalars(select(AuditLog).where(
        AuditLog.action.in_(("dorm_approve", "dorm_reopen", "dorm_publish", "dorm_close"))).order_by(AuditLog.id))]
    assert actions == ["dorm_approve", "dorm_reopen", "dorm_approve", "dorm_publish", "dorm_close"]


def test_database_refuses_a_second_published_cycle(dorm_env):
    """Even if two requests race past the service check, the partial unique index holds."""
    import pytest
    from sqlalchemy.exc import IntegrityError

    db, client, h = _setup(dorm_env)
    a, b = _cycle(client, h), _cycle(client, h)
    db.get(DormCycle, a).status = "published"
    db.commit()
    db.get(DormCycle, b).status = "published"
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.get(DormCycle, b).status = "closed"
    db.commit()
    db.get(DormCycle, a).status = "closed"
    db.commit()   # several closed cycles are fine


def test_publish_race_answers_409(dorm_env, monkeypatch):
    from app.modules.dorm import service

    db, client, h = _setup(dorm_env)
    old = _cycle(client, h)
    _act(client, h, old, "approve")
    _act(client, h, old, "publish")
    new = _cycle(client, h)
    _act(client, h, new, "approve")
    monkeypatch.setattr(service, "published_cycle", lambda _db: None)   # the check misses the other one
    resp = _act(client, h, new, "publish")
    assert resp.status_code == 409
    assert (_status(db, old), _status(db, new)) == ("published", "approved")
