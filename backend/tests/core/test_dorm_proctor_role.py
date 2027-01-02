"""The dorm_proctor role: registered, usable in require_roles, seeded, and kept apart."""

from __future__ import annotations

from fastapi import Depends
from sqlalchemy import select

from app.core.roles import (
    ALL_ROLES,
    ROLE_ADMIN,
    ROLE_DORM_OFFICER,
    ROLE_DORM_PROCTOR,
    SEEDED_ROLES,
    require_roles,
)
from app.core.security import CurrentUser, User, create_access_token, hash_password
from app.core.seed import seed_users


def _user(db, username: str, role: str) -> User:
    user = User(username=username, email=None, password_hash=hash_password("Pass!12345"), role=role, is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_dorm_proctor_role_registered():
    assert ROLE_DORM_PROCTOR == "dorm_proctor"
    assert ROLE_DORM_PROCTOR in ALL_ROLES
    assert len(ALL_ROLES) == len(set(ALL_ROLES))  # no duplicate entries
    require_roles(ROLE_DORM_OFFICER, ROLE_DORM_PROCTOR, ROLE_ADMIN)  # must not raise


def test_seed_does_not_create_a_shared_proctor_account(sqlite_db):
    """Proctors are per-building accounts made by the dorm officer, never a shared seeded login."""
    session, _, _ = sqlite_db
    rows = seed_users(session)
    assert ROLE_DORM_PROCTOR not in {role for _u, role, _p in rows}
    assert ROLE_DORM_PROCTOR not in SEEDED_ROLES
    assert set(SEEDED_ROLES) == set(ALL_ROLES) - {ROLE_DORM_PROCTOR}
    assert session.scalar(select(User).where(User.role == ROLE_DORM_PROCTOR)) is None


def test_seed_on_existing_database_with_a_proctor_changes_nothing(sqlite_db, monkeypatch):
    """Re-seeding after proctors exist leaves them alone and creates nothing new."""
    session, _, _ = sqlite_db
    monkeypatch.setenv("SEED_PASSWORD_DORM_PROCTOR", "ShouldNotBeUsed!1")
    seed_users(session)
    proctor = _user(session, "proctor_block_a", ROLE_DORM_PROCTOR)
    before = session.scalar(select(User.password_hash).where(User.id == proctor.id))
    assert all(pwd is None for *_rest, pwd in seed_users(session))
    assert session.scalar(select(User.password_hash).where(User.id == proctor.id)) == before
    assert session.scalar(select(User).where(User.username == "dorm_proctor")) is None


def test_proctor_and_dorm_officer_routes_are_separate(sqlite_db, test_app):
    """A proctor cannot use an officer-only route, and admin does not pass a proctor-only route."""
    db, _, _ = sqlite_db
    application, client = test_app

    @application.get("/dummy/officer_only")
    def _officer(user: CurrentUser = Depends(require_roles(ROLE_DORM_OFFICER, ROLE_ADMIN))):
        return {"role": user.role}

    @application.get("/dummy/proctor_only")
    def _proctor(user: CurrentUser = Depends(require_roles(ROLE_DORM_PROCTOR))):
        return {"role": user.role}

    def headers(role: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(_user(db, f'u_{role}', role))}"}

    proctor, officer, admin = headers(ROLE_DORM_PROCTOR), headers(ROLE_DORM_OFFICER), headers(ROLE_ADMIN)
    assert client.get("/dummy/proctor_only", headers=proctor).status_code == 200
    assert client.get("/dummy/officer_only", headers=proctor).status_code == 403
    assert client.get("/dummy/proctor_only", headers=officer).status_code == 403
    assert client.get("/dummy/proctor_only", headers=admin).status_code == 403
    assert client.get("/dummy/officer_only", headers=admin).status_code == 200
