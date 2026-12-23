"""Part 2 route permission matrix: auto-discovers every registered timetable route on FastAPI."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app

from tests.core.conftest import SyncASGIClient

EXPLICIT_PUBLIC_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/public/timetable/faculties"),
        ("GET", "/public/timetable/departments"),
        ("GET", "/public/timetable/departments/{department_code}/sections/{section_code}"),
        ("GET", "/public/timetable/exams/faculties"),
        ("GET", "/public/timetable/exams/departments"),
        ("GET", "/public/timetable/exams/departments/{department_code}/sections/{section_code}"),
    }
)

EXPLICIT_ADMIN_ONLY_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/timetable/faculties"),
    }
)


@pytest.fixture
def matrix_env(tmp_path: Path):
    db_file = tmp_path / "tt_matrix.db"
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    application = create_app()

    def _override():
        s: Session = Local()
        try:
            yield s
        finally:
            s.close()

    application.dependency_overrides[get_db] = _override
    db = Local()
    try:
        yield application, db, SyncASGIClient(application)
    finally:
        db.close()
        eng.dispose()


def _concrete_path(path: str) -> str:
    return (
        path.replace("{term_id}", "9999")
        .replace("{batch_id}", "9999")
        .replace("{room_id}", "9999")
        .replace("{job_id}", "9999")
        .replace("{version_id}", "9999")
        .replace("{placement_ref}", "CS-1A-LEC:0")
        .replace("{department_code}", "COMPUTING")
        .replace("{section_code}", "SE-3A")
    )


def test_every_timetable_route_enforces_auth_and_all_five_roles(matrix_env) -> None:
    """Discover all registered timetable routes and assert 401/403/auth-pass across all 5 roles."""
    application, db, client = matrix_env

    # Create one user per role (timetable_officer scoped to default COMPUTING faculty)
    computing = get_or_create_default_faculty(db)
    db.commit()
    tokens: dict[str, dict[str, str]] = {}
    for role in ALL_ROLES:
        u = User(
            username=f"mat_{role}",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=role,
            faculty_id=computing.id if role == ROLE_TIMETABLE_OFFICER else None,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        tokens[role] = {"Authorization": f"Bearer {create_access_token(u)}"}

    discovered_officer: list[tuple[str, str]] = []
    discovered_public: list[tuple[str, str]] = []

    schema = application.openapi()
    for path, methods_dict in schema.get("paths", {}).items():
        if not (path.startswith("/timetable") or path.startswith("/public/timetable")):
            continue
        for method_lower in sorted(methods_dict.keys()):
            method = method_lower.upper()
            if method in {"HEAD", "OPTIONS"}:
                continue
            key = (method, path)
            if key in EXPLICIT_PUBLIC_ROUTES:
                discovered_public.append(key)
            else:
                discovered_officer.append(key)

    assert set(discovered_public) == EXPLICIT_PUBLIC_ROUTES
    # Expect all 28+ officer endpoints discovered (including faculty endpoints)
    assert len(discovered_officer) >= 28, discovered_officer
    for expected_route in (
        ("GET", "/timetable/faculties"),
        ("POST", "/timetable/faculties"),
        ("GET", "/timetable/versions/{version_id}/resources"),
        ("GET", "/timetable/versions/{version_id}/grid"),
        ("GET", "/timetable/terms/{term_id}/import/batches"),
        ("POST", "/timetable/terms/{term_id}/import/{batch_id}/cancel"),
        ("GET", "/timetable/versions/{version_id}/sessions/{placement_ref}/feasible-moves"),
        ("GET", "/timetable/versions/{version_id}/history"),
        ("POST", "/timetable/versions/{version_id}/undo"),
        ("POST", "/timetable/versions/{version_id}/redo"),
        ("GET", "/timetable/terms/{term_id}/rooms"),
        ("POST", "/timetable/terms/{term_id}/rooms"),
        ("DELETE", "/timetable/terms/{term_id}/rooms/{room_id}"),
        ("POST", "/timetable/versions/{version_id}/exams/move"),
        ("POST", "/timetable/versions/{version_id}/exams/swap"),
    ):
        assert expected_route in discovered_officer, f"Missing route {expected_route}"

    # 1. Public routes must NOT return 401/403 when unauthenticated
    for method, path in discovered_public:
        resp = client.request(method, _concrete_path(path))
        if path in {"/public/timetable/faculties", "/public/timetable/exams/faculties"}:
            assert resp.status_code == 200 and resp.json() == [], (method, path, resp.status_code)
        else:
            assert resp.status_code == 404, (method, path, resp.status_code)

    # 2. EVERY officer route must return 401 anonymous, 403 for non-timetable roles,
    #    403 for timetable_officer on admin-only routes, and NOT 401/403 for permitted roles.
    for method, path in discovered_officer:
        url = _concrete_path(path)
        anon = client.request(method, url)
        assert anon.status_code == 401, f"Route {method} {path} missing auth check (got {anon.status_code})"

        allowed = {ROLE_ADMIN} if (method, path) in EXPLICIT_ADMIN_ONLY_ROUTES else {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN}
        for role, headers in tokens.items():
            resp = client.request(method, url, headers=headers)
            if role in allowed:
                assert resp.status_code not in {401, 403}, (
                    f"Allowed role {role} blocked on {method} {path}: {resp.status_code}"
                )
            else:
                assert resp.status_code == 403, (
                    f"Disallowed role {role} not 403 on {method} {path}: {resp.status_code}"
                )
