"""Tests for auth login/me, token expiry, inactive users, RBAC matrix, audit log, and seed."""

from __future__ import annotations

from fastapi import Depends
from sqlalchemy import select

from app.core.audit import AuditLog
from app.core.faculties import DEFAULT_FACULTY_CODE, Faculty
from app.core.roles import (
    ALL_ROLES,
    SEEDED_ROLES,
    ROLE_ADMIN,
    ROLE_TIMETABLE_OFFICER,
    require_roles,
)
from app.core.security import (
    CurrentUser,
    User,
    create_access_token,
    hash_password,
)
from app.core.seed import seed_users


def _create_user(db, username: str, password: str, role: str, *, is_active: bool = True) -> User:
    user = User(
        username=username,
        email=f"{username}@bdu.edu.et",
        password_hash=hash_password(password),
        role=role,
        is_active=is_active,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_health_endpoint(test_app) -> None:
    _app, client = test_app
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_login_success_and_me_and_audit_log(sqlite_db, test_app) -> None:
    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app
    user = _create_user(db, "tt_officer", "StrongPass!123", ROLE_TIMETABLE_OFFICER)

    resp = client.post("/auth/login", json={"username": "tt_officer", "password": "StrongPass!123"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["user"] == {
        "id": user.id,
        "username": "tt_officer",
        "role": ROLE_TIMETABLE_OFFICER,
        "faculty_id": None,
        "faculty_code": None,
        "faculty_name": None,
    }

    me_resp = client.get(
        "/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me_resp.status_code == 200
    assert me_resp.json() == {
        "id": user.id,
        "username": "tt_officer",
        "role": ROLE_TIMETABLE_OFFICER,
        "faculty_id": None,
        "faculty_code": None,
        "faculty_name": None,
    }

    audits = list(db.scalars(select(AuditLog).where(AuditLog.action == "login_success")))
    assert len(audits) == 1
    assert audits[0].actor_id == user.id


def test_login_failures_return_401_and_write_audit_log(sqlite_db, test_app) -> None:
    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app
    _create_user(db, "active_user", "CorrectPass1", ROLE_ADMIN, is_active=True)
    _create_user(db, "inactive_user", "CorrectPass1", ROLE_ADMIN, is_active=False)

    # Wrong password
    r1 = client.post("/auth/login", json={"username": "active_user", "password": "Wrong"})
    assert r1.status_code == 401

    # Unknown user — exact same status and error message as wrong password (no enumeration)
    r2 = client.post("/auth/login", json={"username": "ghost", "password": "Any"})
    assert r2.status_code == 401
    assert r1.json() == r2.json() == {"detail": "Invalid username or password."}

    # Inactive user — also identical error message
    r3 = client.post("/auth/login", json={"username": "inactive_user", "password": "CorrectPass1"})
    assert r3.status_code == 401
    assert r3.json() == {"detail": "Invalid username or password."}

    audits = list(db.scalars(select(AuditLog).where(AuditLog.action == "login_failed")))
    assert len(audits) == 3
    reasons = {entry.details["reason"] for entry in audits if entry.details}
    assert reasons == {"invalid_credentials", "inactive_user"}


def test_login_throttling_returns_429_after_5_failed_attempts(sqlite_db, test_app) -> None:
    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app
    _create_user(db, "throttled_user", "GoodPass!1", ROLE_ADMIN)
    _create_user(db, "other_user", "GoodPass!2", ROLE_ADMIN)

    for _ in range(5):
        resp = client.post("/auth/login", json={"username": "throttled_user", "password": "Bad"})
        assert resp.status_code == 401

    # 6th attempt returns 429 even with the correct password
    blocked = client.post(
        "/auth/login", json={"username": "throttled_user", "password": "GoodPass!1"}
    )
    assert blocked.status_code == 429
    assert "Too many failed login attempts" in blocked.json()["detail"]

    # Audit log recorded throttling
    throttled_audits = list(db.scalars(select(AuditLog).where(AuditLog.action == "login_throttled")))
    assert len(throttled_audits) == 1

    # Another username is unaffected and succeeds
    other = client.post("/auth/login", json={"username": "other_user", "password": "GoodPass!2"})
    assert other.status_code == 200


def test_expired_invalid_and_inactive_token_rejected_with_401(sqlite_db, test_app) -> None:
    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app
    user = _create_user(db, "officer1", "Pass1234", ROLE_TIMETABLE_OFFICER)

    # Missing token -> 401
    assert client.get("/auth/me").status_code == 401
    # Garbage token -> 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401
    # Expired token -> 401
    expired = create_access_token(user, expires_minutes=-5)
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    # Valid token becomes 401 once user is deactivated
    valid = create_access_token(user, expires_minutes=60)
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {valid}"}).status_code == 200
    user.is_active = False
    db.commit()
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {valid}"}).status_code == 401


def test_permission_matrix_across_all_roles(sqlite_db, test_app) -> None:
    """Every role hits one dummy route per role; admin passes ONLY where listed."""
    db, _LocalSession, _eng = sqlite_db
    application, client = test_app

    # Register one dummy route per individual role
    for role in ALL_ROLES:
        def _make_handler(target_role: str):
            def _handler(user: CurrentUser = Depends(require_roles(target_role))):
                return {"route": target_role, "user": user.username}
            return _handler

        application.add_api_route(f"/dummy/{role}", _make_handler(role), methods=["GET"])

    # Also register a combined route (timetable_officer + admin)
    @application.get("/dummy/timetable_or_admin")
    def _tt_or_admin(
        user: CurrentUser = Depends(require_roles(ROLE_TIMETABLE_OFFICER, ROLE_ADMIN)),
    ):
        return {"role": user.role}

    tokens: dict[str, str] = {}
    for role in ALL_ROLES:
        u = _create_user(db, f"user_{role}", "SecretPass!1", role)
        tokens[role] = create_access_token(u)

    # Anonymous gets 401 everywhere
    for role in ALL_ROLES:
        assert client.get(f"/dummy/{role}").status_code == 401
    assert client.get("/dummy/timetable_or_admin").status_code == 401

    # Role matrix: each role gets 200 ONLY on its own route, 403 on every other route
    for caller_role, token in tokens.items():
        headers = {"Authorization": f"Bearer {token}"}
        for route_role in ALL_ROLES:
            resp = client.get(f"/dummy/{route_role}", headers=headers)
            expected = 200 if caller_role == route_role else 403
            assert resp.status_code == expected, (
                f"caller={caller_role} route={route_role} got {resp.status_code}"
            )
        combined = client.get("/dummy/timetable_or_admin", headers=headers)
        assert combined.status_code == (
            200 if caller_role in {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN} else 403
        )


def test_seed_users_creates_all_roles_and_is_idempotent(sqlite_db, monkeypatch) -> None:
    db, _LocalSession, _eng = sqlite_db
    monkeypatch.setenv("SEED_PASSWORD_ADMIN", "FixedAdminPass!99")

    first = seed_users(db)
    assert len(first) == len(SEEDED_ROLES)
    by_role = {role: pwd for _u, role, pwd in first}
    assert by_role["admin"] == "FixedAdminPass!99"
    assert all(pwd is not None and len(pwd) >= 12 for pwd in by_role.values())

    second = seed_users(db)
    assert all(pwd is None for _u, _role, pwd in second)

    # Default COMPUTING faculty created and assigned ONLY to timetable_officer.
    computing = db.scalar(select(Faculty).where(Faculty.code == DEFAULT_FACULTY_CODE))
    assert computing is not None
    users_by_role = {u.role: u for u in db.scalars(select(User))}
    assert users_by_role[ROLE_TIMETABLE_OFFICER].faculty_id == computing.id
    for role in SEEDED_ROLES:
        if role != ROLE_TIMETABLE_OFFICER:
            assert users_by_role[role].faculty_id is None
