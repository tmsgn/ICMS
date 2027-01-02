"""Every /dorm route is classified as officer-only or proctor-only and enforces it."""

from __future__ import annotations

import re

from app.core.roles import (
    ROLE_ADMIN,
    ROLE_CAFETERIA_GATE,
    ROLE_CAFETERIA_OFFICER,
    ROLE_DORM_OFFICER,
    ROLE_DORM_PROCTOR,
    ROLE_TIMETABLE_OFFICER,
)

from .conftest import auth, make_user

OFFICER_ROLES = {ROLE_ADMIN, ROLE_DORM_OFFICER}
OUTSIDERS = (ROLE_TIMETABLE_OFFICER, ROLE_CAFETERIA_OFFICER, ROLE_CAFETERIA_GATE)
OWNERSHIP_DETAIL = "This block is not assigned to you."


def _routes(app):
    out = []
    for path, methods in app.openapi().get("paths", {}).items():
        if path == "/dorm" or path.startswith("/dorm/"):
            out += [(m.upper(), path) for m in methods if m.upper() not in {"HEAD", "OPTIONS"}]
    return sorted(out)


def _url(path):
    return re.sub(r"\{[^}]+\}", "9999", path)


def _split(routes):
    proctor = [r for r in routes if r[1].startswith("/dorm/proctor/") or r[1] == "/dorm/proctor"]
    return [r for r in routes if r not in proctor], proctor


def test_every_dorm_route_is_classified(dorm_env):
    app, _db, _client = dorm_env
    routes = _routes(app)
    officer, proctor = _split(routes)
    assert set(officer) | set(proctor) == set(routes)
    assert not set(officer) & set(proctor)
    assert ("GET", "/dorm/blocks") in officer


def test_officer_routes_enforce_roles(dorm_env):
    app, db, client = dorm_env
    officer, _proctor = _split(_routes(app))
    tokens = {r: auth(make_user(db, r)) for r in (*OUTSIDERS, ROLE_DORM_PROCTOR, *OFFICER_ROLES)}
    for method, path in officer:
        url = _url(path)
        assert client.request(method, url).status_code == 401, (method, path)
        for role in (*OUTSIDERS, ROLE_DORM_PROCTOR):
            assert client.request(method, url, headers=tokens[role]).status_code == 403, (role, method, path)
        for role in OFFICER_ROLES:
            assert client.request(method, url, headers=tokens[role]).status_code not in {401, 403}, (role, method, path)


def test_proctor_routes_enforce_roles(dorm_env):
    app, db, client = dorm_env
    _officer, proctor = _split(_routes(app))
    tokens = {r: auth(make_user(db, r)) for r in (*OUTSIDERS, *OFFICER_ROLES, ROLE_DORM_PROCTOR)}
    for method, path in proctor:
        url = _url(path)
        assert client.request(method, url).status_code == 401, (method, path)
        for role in (*OUTSIDERS, *OFFICER_ROLES):
            assert client.request(method, url, headers=tokens[role]).status_code == 403, (role, method, path)
        resp = client.request(method, url, headers=tokens[ROLE_DORM_PROCTOR])
        # passes the role gate; a 403 here may only be the ownership check (not this proctor's block)
        assert resp.status_code != 401, (method, path)
        if resp.status_code == 403:
            assert resp.json()["detail"] == OWNERSHIP_DETAIL, (method, path, resp.json())
