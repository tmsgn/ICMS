"""Task 11: proctors verify occupancy in the published cycle, for their own blocks only."""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.audit import AuditLog
from app.core.roles import ROLE_DORM_OFFICER
from app.modules.dorm.models import DormAllocation, DormBed, DormBlock, DormRoom, DormVerification

from .conftest import auth, make_user, seeded_cycle, students

INV = [["M1", None, "M", "101", None, 3, None], ["M2", None, "M", "201", None, 3, None]]


def _published(dorm_env, *, n=4, publish=True):
    """Two male blocks (3 beds each), n students, a proctor for M1. Returns db, client, officer, proctor, cycle."""
    _app, db, client = dorm_env
    h = auth(make_user(db, ROLE_DORM_OFFICER))
    cid = seeded_cycle(client, h, INV, students(n, "M", "2016", "SE"), generate=True)
    if publish:
        assert client.post(f"/dorm/cycles/{cid}/approve", headers=h).status_code == 200
        assert client.post(f"/dorm/cycles/{cid}/publish", headers=h).status_code == 200
    m1 = db.scalar(select(DormBlock).where(DormBlock.code == "M1"))
    created = client.post("/dorm/proctors", json={"username": "p.m1", "full_name": "Proctor One",
                                                   "block_ids": [m1.id]}, headers=h).json()
    login = client.post("/auth/login", json={"username": "p.m1", "password": created["temporary_password"]})
    ph = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return db, client, h, ph, cid, created["proctor"]["user_id"]


def _beds(db, block):
    return [b for b in db.scalars(select(DormBed).join(DormRoom).join(DormBlock)
                                  .where(DormBlock.code == block).order_by(DormBed.id))]


def _verify(client, ph, bed_id, result, note=None):
    return client.post(f"/dorm/proctor/beds/{bed_id}/verify", json={"result": result, "note": note}, headers=ph)


def test_proctor_sees_only_assigned_blocks(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env)
    body = client.get("/dorm/proctor/blocks", headers=ph).json()
    assert body["cycle"]["id"] == cid
    assert [(b["code"], b["beds_assigned"], b["unchecked"]) for b in body["blocks"]] == [("M1", 3, 3)]
    detail = client.get(f"/dorm/proctor/blocks/{body['blocks'][0]['id']}", headers=ph).json()
    beds = detail["rooms"][0]["beds"]
    assert [b["status"] for b in beds] == ["assigned"] * 3
    assert beds[0]["student"]["student_id"].startswith("BDU") and beds[0]["latest"] is None


def test_other_block_detail_403(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env)
    m2 = db.scalar(select(DormBlock).where(DormBlock.code == "M2"))
    assert client.get(f"/dorm/proctor/blocks/{m2.id}", headers=ph).status_code == 403
    assert client.get("/dorm/proctor/blocks/9999", headers=ph).status_code == 403, "no probing for ids"


def test_verify_other_block_bed_403(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env)
    other = _beds(db, "M2")[0]
    assert _verify(client, ph, other.id, "present").status_code == 403
    assert _verify(client, ph, 9999, "present").status_code == 403
    assert db.scalar(select(func.count()).select_from(DormVerification)) == 0


def test_verify_present_then_status_verified(dorm_env):
    db, client, h, ph, cid, uid = _published(dorm_env)
    bed = _beds(db, "M1")[0]
    resp = _verify(client, ph, bed.id, "present")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "verified" and resp.json()["latest"]["result"] == "present"
    v = db.scalar(select(DormVerification))
    assert (v.cycle_id, v.bed_id, v.verified_by) == (cid, bed.id, uid)
    view = client.get(f"/dorm/cycles/{cid}/allocation", headers=h).json()
    assert view["blocks"][0]["rooms"][0]["beds"][0]["status"] == "verified"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "dorm_verify")) is not None
    assert client.get("/dorm/proctors", headers=h).json()[0]["last_verified_at"] is not None


def test_absent_keeps_assignment_and_flags(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env)
    bed = _beds(db, "M1")[1]
    resp = _verify(client, ph, bed.id, "absent", "Not seen for a week")
    assert resp.json()["status"] == "assigned"
    assert resp.json()["latest"] == {"result": "absent", "note": "Not seen for a week",
                                     "verified_at": resp.json()["latest"]["verified_at"]}
    assert db.scalar(select(DormAllocation).where(DormAllocation.bed_id == bed.id)) is not None


def test_present_on_vacant_bed_409(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env, n=2)
    vacant = _beds(db, "M1")[2]
    resp = _verify(client, ph, vacant.id, "present")
    assert resp.status_code == 409
    assert resp.json()["detail"] == "No student is assigned to this bed; record a discrepancy instead."


def test_discrepancy_note_saved(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env, n=2)
    vacant = _beds(db, "M1")[2]
    resp = _verify(client, ph, vacant.id, "discrepancy", "  Someone not on the list sleeps here ")
    assert resp.status_code == 200 and resp.json()["status"] == "vacant"
    assert resp.json()["latest"]["note"] == "Someone not on the list sleeps here"


def test_bad_result_or_long_note_422(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env)
    bed = _beds(db, "M1")[0]
    assert _verify(client, ph, bed.id, "here").status_code == 422
    assert _verify(client, ph, bed.id, "absent", "x" * 501).status_code == 422
    assert _verify(client, ph, bed.id, "absent", "x" * 500).status_code == 200


def test_history_is_append_only_latest_wins(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env)
    bed = _beds(db, "M1")[0]
    for result in ("absent", "present", "discrepancy", "present"):
        assert _verify(client, ph, bed.id, result).status_code == 200
    assert db.scalar(select(func.count()).select_from(DormVerification)) == 4
    m1 = db.scalar(select(DormBlock).where(DormBlock.code == "M1"))
    detail = client.get(f"/dorm/proctor/blocks/{m1.id}", headers=ph).json()
    assert detail["rooms"][0]["beds"][0]["status"] == "verified"


def test_no_published_cycle_returns_empty(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env, publish=False)
    assert client.get("/dorm/proctor/blocks", headers=ph).json() == {"cycle": None, "blocks": []}
    bed = _beds(db, "M1")[0]
    resp = _verify(client, ph, bed.id, "present")
    assert resp.status_code == 409 and resp.json()["detail"] == "No published allocation yet."


def test_progress_counts(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env, n=5)
    b = _beds(db, "M1")
    _verify(client, ph, b[0].id, "present")
    _verify(client, ph, b[1].id, "absent")
    _verify(client, ph, b[2].id, "present")
    _verify(client, ph, b[2].id, "discrepancy")
    prog = client.get(f"/dorm/cycles/{cid}/verification-progress", headers=h).json()
    assert [(p["code"], p["assigned"], p["verified"], p["absent"], p["discrepancy"], p["unchecked"]) for p in prog] == [
        ("M1", 3, 1, 1, 1, 0), ("M2", 2, 0, 0, 0, 2)]
    assert client.get("/dorm/cycles/9999/verification-progress", headers=h).status_code == 404


def test_closed_cycle_is_no_longer_verifiable(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env)
    client.post(f"/dorm/cycles/{cid}/close", headers=h)
    assert _verify(client, ph, _beds(db, "M1")[0].id, "present").status_code == 409


def test_deactivated_proctor_blocked(dorm_env):
    db, client, h, ph, cid, uid = _published(dorm_env)
    client.post(f"/dorm/proctors/{uid}/deactivate", headers=h)
    assert client.get("/dorm/proctor/blocks", headers=ph).status_code == 401
    assert _verify(client, ph, _beds(db, "M1")[0].id, "present").status_code == 401


def test_absent_on_vacant_bed_409_and_vacant_discrepancy_counted(dorm_env):
    db, client, h, ph, cid, _uid = _published(dorm_env, n=2)
    vacant = _beds(db, "M1")[2]
    resp = _verify(client, ph, vacant.id, "absent")
    assert resp.status_code == 409
    assert _verify(client, ph, vacant.id, "discrepancy", "line one\nline two").status_code == 200
    prog = {p["code"]: p for p in client.get(f"/dorm/cycles/{cid}/verification-progress", headers=h).json()}
    m1 = prog["M1"]
    assert (m1["assigned"], m1["discrepancy"], m1["absent"], m1["unchecked"]) == (2, 1, 0, 2)
    assert db.scalar(select(DormVerification)).note == "line one\nline two", "line breaks are kept"
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "dorm_verify"))
    assert entry.details["has_note"] is True and "line" not in str(entry.details)
