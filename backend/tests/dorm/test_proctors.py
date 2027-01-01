"""Task 6: proctor accounts, created and managed by the dorm officer."""

from __future__ import annotations

from sqlalchemy import select

from app.core.audit import AuditLog
from app.core.roles import ROLE_ADMIN, ROLE_DORM_OFFICER, ROLE_DORM_PROCTOR, ROLE_TIMETABLE_OFFICER
from app.core.security import User, verify_password
from app.modules.dorm.models import DormBlock, DormProctor, DormProctorBlock

from .conftest import auth, make_user


def _blocks(db, *codes):
    out = []
    for i, code in enumerate(codes):
        b = DormBlock(code=code, name=code, sex="M", sort_order=i)
        db.add(b)
        out.append(b)
    db.commit()
    return out


def _create(client, h, **over):
    body = {"username": "proctor.b12", "full_name": "Abebe Kebede", "phone": "0911000000", "block_ids": []}
    body.update(over)
    return client.post("/dorm/proctors", json=body, headers=h)


def _login(client, username, password):
    return client.post("/auth/login", json={"username": username, "password": password})


def _officer(db):
    return auth(make_user(db, ROLE_DORM_OFFICER))


def test_create_proctor_returns_password_once_and_stores_hash(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    (b12,) = _blocks(db, "B12")
    resp = _create(client, h, block_ids=[b12.id])
    assert resp.status_code == 201, resp.text
    pw = resp.json()["temporary_password"]
    assert isinstance(pw, str) and len(pw) == 12
    p = resp.json()["proctor"]
    assert (p["username"], p["full_name"], p["phone"], p["is_active"]) == ("proctor.b12", "Abebe Kebede", "0911000000", True)
    assert p["blocks"] == [{"id": b12.id, "code": "B12"}]
    user = db.scalar(select(User).where(User.username == "proctor.b12"))
    assert user.role == ROLE_DORM_PROCTOR and user.password_hash != pw and verify_password(pw, user.password_hash)
    listing = client.get("/dorm/proctors", headers=h)
    assert listing.status_code == 200
    assert "password" not in listing.text.lower()
    assert listing.json()[0]["username"] == "proctor.b12"


def test_created_proctor_can_log_in(dorm_env):
    _app, db, client = dorm_env
    pw = _create(client, _officer(db)).json()["temporary_password"]
    resp = _login(client, "proctor.b12", pw)
    assert resp.status_code == 200 and resp.json()["user"]["role"] == ROLE_DORM_PROCTOR


def test_username_is_lower_cased_and_trimmed(dorm_env):
    _app, db, client = dorm_env
    resp = _create(client, _officer(db), username="  Proctor.G1 ")
    assert resp.status_code == 201 and resp.json()["proctor"]["username"] == "proctor.g1"


def test_duplicate_username_refused(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    make_user(db, ROLE_TIMETABLE_OFFICER, username="timetable_officer")
    assert _create(client, h, username="timetable_officer").status_code == 409
    assert _create(client, h, username="Timetable_Officer").status_code == 409, "case-insensitive"
    assert db.scalar(select(User).where(User.username == "timetable_officer")).role == ROLE_TIMETABLE_OFFICER


def test_bad_username_refused(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    for bad in ("A B", "ab", "x" * 101, "proctor/1", ""):
        assert _create(client, h, username=bad).status_code == 422, bad
    assert _create(client, h, full_name="   ").status_code == 422
    assert db.scalar(select(User).where(User.role == ROLE_DORM_PROCTOR)) is None


def test_unknown_block_refused(dorm_env):
    _app, db, client = dorm_env
    resp = _create(client, _officer(db), block_ids=[9999])
    assert resp.status_code == 422
    assert db.scalar(select(User).where(User.role == ROLE_DORM_PROCTOR)) is None


def test_update_blocks_replaces_assignment(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    b1, b2 = _blocks(db, "B1", "B2")
    uid = _create(client, h, block_ids=[b1.id, b1.id]).json()["proctor"]["user_id"]
    resp = client.request("PATCH", f"/dorm/proctors/{uid}", json={"block_ids": [b2.id]}, headers=h)
    assert resp.status_code == 200, resp.text
    assert resp.json()["blocks"] == [{"id": b2.id, "code": "B2"}]
    assert [r.block_id for r in db.scalars(select(DormProctorBlock))] == [b2.id]
    resp = client.request("PATCH", f"/dorm/proctors/{uid}", json={"full_name": "New Name", "phone": None}, headers=h)
    assert resp.json()["full_name"] == "New Name" and resp.json()["phone"] is None
    assert resp.json()["blocks"] == [{"id": b2.id, "code": "B2"}], "omitted block_ids keep the assignment"


def test_two_proctors_can_share_a_block(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    (b1,) = _blocks(db, "B1")
    assert _create(client, h, username="day.proctor", block_ids=[b1.id]).status_code == 201
    assert _create(client, h, username="night.proctor", block_ids=[b1.id]).status_code == 201
    assert client.get("/dorm/blocks", headers=h).json()[0]["proctor_count"] == 2


def test_reset_password_invalidates_old(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    created = _create(client, h).json()
    old, uid = created["temporary_password"], created["proctor"]["user_id"]
    resp = client.post(f"/dorm/proctors/{uid}/reset-password", headers=h)
    assert resp.status_code == 200
    new = resp.json()["temporary_password"]
    assert new != old and len(new) == 12
    assert _login(client, "proctor.b12", old).status_code == 401
    assert _login(client, "proctor.b12", new).status_code == 200


def test_deactivated_token_rejected_immediately(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    created = _create(client, h).json()
    uid, pw = created["proctor"]["user_id"], created["temporary_password"]
    token = {"Authorization": f"Bearer {_login(client, 'proctor.b12', pw).json()['access_token']}"}
    assert client.get("/auth/me", headers=token).status_code == 200
    assert client.post(f"/dorm/proctors/{uid}/deactivate", headers=h).json()["is_active"] is False
    assert client.get("/auth/me", headers=token).status_code == 401
    assert _login(client, "proctor.b12", pw).status_code == 401
    assert client.post(f"/dorm/proctors/{uid}/reactivate", headers=h).json()["is_active"] is True
    assert client.get("/auth/me", headers=token).status_code == 200


def test_cannot_touch_non_proctor_users(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    for role in (ROLE_TIMETABLE_OFFICER, ROLE_ADMIN, ROLE_DORM_OFFICER):
        other = make_user(db, role)
        before = other.password_hash
        assert client.request("PATCH", f"/dorm/proctors/{other.id}", json={"full_name": "X"}, headers=h).status_code == 404
        assert client.post(f"/dorm/proctors/{other.id}/reset-password", headers=h).status_code == 404
        assert client.post(f"/dorm/proctors/{other.id}/deactivate", headers=h).status_code == 404
        db.refresh(other)
        assert other.is_active is True and other.password_hash == before and other.role == role
    assert client.post("/dorm/proctors/9999/deactivate", headers=h).status_code == 404
    assert db.scalar(select(DormProctor)) is None


def test_seeded_proctor_without_profile_is_listed(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    bare = make_user(db, ROLE_DORM_PROCTOR, username="bare.proctor")
    rows = client.get("/dorm/proctors", headers=h).json()
    assert [(r["user_id"], r["username"], r["full_name"], r["blocks"]) for r in rows] == [
        (bare.id, "bare.proctor", None, [])]
    (b1,) = _blocks(db, "B1")
    resp = client.request("PATCH", f"/dorm/proctors/{bare.id}", json={"full_name": "Now Named", "block_ids": [b1.id]}, headers=h)
    assert resp.status_code == 200 and resp.json()["full_name"] == "Now Named"


def test_audit_entries_have_no_password(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    created = _create(client, h).json()
    uid = created["proctor"]["user_id"]
    secrets = [created["temporary_password"]]
    secrets.append(client.post(f"/dorm/proctors/{uid}/reset-password", headers=h).json()["temporary_password"])
    client.request("PATCH", f"/dorm/proctors/{uid}", json={"full_name": "Y"}, headers=h)
    client.post(f"/dorm/proctors/{uid}/deactivate", headers=h)
    client.post(f"/dorm/proctors/{uid}/reactivate", headers=h)
    entries = list(db.scalars(select(AuditLog).where(AuditLog.action.like("dorm_proctor_%"))))
    assert sorted(e.action for e in entries) == sorted([
        "dorm_proctor_create", "dorm_proctor_reset_password", "dorm_proctor_update",
        "dorm_proctor_deactivate", "dorm_proctor_reactivate"])
    for e in entries:
        assert set(e.details) <= {"username", "block_ids"}
        assert not any(s in str(e.details) for s in secrets)


def test_deleting_a_block_drops_it_from_the_proctor(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    b1, b2 = _blocks(db, "B1", "B2")
    _create(client, h, block_ids=[b1.id, b2.id])
    db.delete(b1)
    db.commit()
    assert client.get("/dorm/proctors", headers=h).json()[0]["blocks"] == [{"id": b2.id, "code": "B2"}]


def test_null_full_name_refused_on_update(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    uid = _create(client, h).json()["proctor"]["user_id"]
    assert client.request("PATCH", f"/dorm/proctors/{uid}", json={"full_name": None}, headers=h).status_code == 422
    assert client.request("PATCH", f"/dorm/proctors/{uid}", json={"full_name": "  "}, headers=h).status_code == 422
    assert client.get("/dorm/proctors", headers=h).json()[0]["full_name"] == "Abebe Kebede"


def test_username_race_is_409_not_500(dorm_env, monkeypatch):
    """The check passes, then the insert hits the unique constraint: still a clean 409."""
    from app.modules.dorm import proctors as mod

    _app, db, client = dorm_env
    h = _officer(db)
    make_user(db, ROLE_TIMETABLE_OFFICER, username="taken.name")
    real_select = mod.select

    def blind_select(*args, **kwargs):  # make the pre-check find nothing
        q = real_select(*args, **kwargs)
        return q.where(False) if args and args[0] is User.id else q

    monkeypatch.setattr(mod, "select", blind_select)
    assert _create(client, h, username="taken.name").status_code == 409
