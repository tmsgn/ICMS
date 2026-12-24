"""Tests for term settings API, near-duplicate teacher import warnings, and generation completeness."""

from __future__ import annotations

import time
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import AuditLog
from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.engine.versions import version_metrics
from app.modules.timetable.importer import read_workbook
from app.modules.timetable.models import TTTerm, TTVersion
from app.modules.timetable.repository import load_term_import_data
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient
from tests.timetable.engine.test_solver_validator import tiny_data, valid_placements

SAMPLE_REAL = Path(__file__).resolve().parents[3] / "docs" / "sample_data" / "sample_input_real.xlsx"


@pytest.fixture
def env(tmp_path: Path):
    db_file = tmp_path / "tt_settings_harden.db"
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    app = create_app()

    def _override():
        s: Session = Local()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override
    db = Local()
    try:
        computing = get_or_create_default_faculty(db)
        tokens: dict[str, dict[str, str]] = {}
        for role in ALL_ROLES:
            u = User(
                username=f"sh_{role}",
                email=None,
                password_hash=hash_password("Pass!123"),
                role=role,
                faculty_id=computing.id if role == "timetable_officer" else None,
                is_active=True,
            )
            db.add(u)
            db.commit()
            db.refresh(u)
            tokens[role] = {"Authorization": f"Bearer {create_access_token(u)}"}
        yield db, SyncASGIClient(app), tokens
    finally:
        db.close()
        eng.dispose()


def _workbook_with_teachers(extra_rows: list[tuple]) -> bytes:
    wb = load_workbook(BytesIO(template_bytes()))
    ws = wb["Teachers"]
    for row in extra_rows:
        ws.append(list(row))
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# ------------------------------------------------------- term settings API


def test_term_settings_get_patch_validation_rbac_and_audit(env) -> None:
    db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    t = client.post("/timetable/terms", headers=hdr, json={"name": "Settings Term"}).json()
    tid = t["id"]

    # 1. Defaults returned
    r_get = client.get(f"/timetable/terms/{tid}/settings", headers=hdr)
    assert r_get.status_code == 200
    body = r_get.json()
    assert body["settings"]["solver_time_limit_seconds"] == 120
    assert body["settings"]["w_home_room"] == 120
    assert body["settings"]["w_extra_room"] == 80
    assert body["settings"]["w_room_switch"] == 60
    assert body["settings"]["w_gap"] == 10
    assert body["settings"]["band_mode"] is False
    assert body["settings"]["one_lab_per_half_day"] is True
    assert body["settings"]["random_seed"] is None

    # 2. RBAC: 401 anonymous, 403 non-timetable roles, 200 admin & officer
    assert client.get(f"/timetable/terms/{tid}/settings").status_code == 401
    assert client.request("PATCH", f"/timetable/terms/{tid}/settings", json={"w_gap": 15}).status_code == 401
    for role in ALL_ROLES:
        expected = 200 if role in {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN} else 403
        assert client.get(f"/timetable/terms/{tid}/settings", headers=tokens[role]).status_code == expected
        assert (
            client.request("PATCH", f"/timetable/terms/{tid}/settings", headers=tokens[role], json={"w_gap": 15}).status_code
            == expected
        )

    # 3. Invalid ranges -> 422
    for bad in (
        {"solver_time_limit_seconds": 1},
        {"solver_time_limit_seconds": 999},
        {"w_gap": -1},
        {"w_home_room": 5000},
        {"w_extra_room": -10},
        {"w_room_switch": 1001},
        {"random_seed": -5},
        {"w_gap": None},
    ):
        r_bad = client.request("PATCH", f"/timetable/terms/{tid}/settings", headers=hdr, json=bad)
        assert r_bad.status_code == 422, (bad, r_bad.status_code, r_bad.text)

    # 4. Valid patch persists & flows into load_term_import_data
    r_patch = client.request(
        "PATCH",
        f"/timetable/terms/{tid}/settings",
        headers=hdr,
        json={
            "solver_time_limit_seconds": 90,
            "w_home_room": 150,
            "w_extra_room": 95,
            "w_room_switch": 70,
            "band_mode": True,
            "one_lab_per_half_day": False,
            "random_seed": 42,
        },
    )
    assert r_patch.status_code == 200, r_patch.text
    s = r_patch.json()["settings"]
    assert s["solver_time_limit_seconds"] == 90
    assert s["w_home_room"] == 150
    assert s["w_extra_room"] == 95
    assert s["w_room_switch"] == 70
    assert s["band_mode"] is True
    assert s["one_lab_per_half_day"] is False
    assert s["random_seed"] == 42

    loaded = load_term_import_data(db, tid)
    assert loaded.settings.solver_time_limit_seconds == 90
    assert loaded.settings.w_home_room == 150
    assert loaded.settings.w_extra_room == 95
    assert loaded.settings.w_room_switch == 70
    assert loaded.settings.band_mode is True
    assert loaded.settings.one_lab_per_half_day is False
    assert loaded.settings.random_seed == 42

    # 5. Clearing random_seed with null works
    r_clear = client.request(
        "PATCH",
        f"/timetable/terms/{tid}/settings",
        headers=hdr,
        json={"random_seed": None},
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["settings"]["random_seed"] is None

    # 6. Audit entry written
    actions = {a.action for a in db.scalars(select(AuditLog))}
    assert "timetable_settings_update" in actions


# ------------------------------------------- near-duplicate teacher warnings


def test_near_duplicate_teacher_warnings_non_blocking() -> None:
    raw = _workbook_with_teachers(
        [
            ("Dr. Sample A", "Dr.", "1,2,3,4,5", None, None, None, None),
            ("Sample A", "Lecturer", "1,2,3,4,5", None, None, None, None),
            ("Sample B", "Lecturer", "1,2,3,4,5", None, None, None, None),
            ("Sample B Junior", "Lecturer", "1,2,3,4,5", None, None, None, None),
            ("Instructor 01", "Lecturer", "1,2,3,4,5", None, None, None, None),
            ("Instructor 010", "Lecturer", "1,2,3,4,5", None, None, None, None),
        ]
    )
    parsed = read_workbook(BytesIO(raw))
    assert parsed.ok, [e.as_dict() for e in parsed.errors]
    msgs = [w.message for w in parsed.warnings if w.sheet == "Teachers"]
    assert any("Dr. Sample A" in m and "Sample A" in m for m in msgs), msgs
    assert any("Sample B" in m and "Sample B Junior" in m for m in msgs), msgs
    assert not any("Instructor 01" in m and "Instructor 010" in m for m in msgs), msgs


def test_real_sample_has_no_near_duplicate_teacher_warnings() -> None:
    parsed = read_workbook(SAMPLE_REAL)
    assert parsed.ok
    near_dups = [w for w in parsed.warnings if "near-duplicate" in w.message.lower()]
    assert near_dups == [], near_dups


def test_import_preview_exposes_near_duplicate_warning_and_allows_confirm(env) -> None:
    _db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Warn Term"}).json()["id"]
    raw = _workbook_with_teachers(
        [
            ("Sample Alpha", "Lecturer", "1,2,3,4,5", None, None, None, None),
            ("Dr. Sample Alpha", "Dr.", "1,2,3,4,5", None, None, None, None),
        ]
    )
    prev = client.post(
        f"/timetable/terms/{tid}/import/preview",
        headers=hdr,
        files={"file": ("warn.xlsx", raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert prev.status_code == 200, prev.text
    pbody = prev.json()
    assert pbody["ok"] is True
    assert pbody["counts"]["errors"] == 0
    assert pbody["counts"]["warnings"] >= 1
    assert any("Sample Alpha" in w["message"] and "Dr. Sample Alpha" in w["message"] for w in pbody["warnings"])

    conf = client.post(f"/timetable/terms/{tid}/import/{pbody['batch_id']}/confirm", headers=hdr)
    assert conf.status_code == 200, conf.text
    assert conf.json()["status"] == "committed"


# ------------------------------------------- generation completeness metrics


def test_version_metrics_completeness_exact_and_missing_placement() -> None:
    data = tiny_data()
    full = valid_placements()
    m_full = version_metrics(data, full)
    assert m_full["required_sessions"] == 7
    assert m_full["scheduled_sessions"] == 7
    assert m_full["unplaced_sessions"] == 0
    assert m_full["required_periods"] == 11
    assert m_full["scheduled_periods"] == 11

    partial = full[:-1]
    m_part = version_metrics(data, partial)
    assert m_part["required_sessions"] == 7
    assert m_part["scheduled_sessions"] == 6
    assert m_part["unplaced_sessions"] == 1
    assert m_part["scheduled_periods"] < m_part["required_periods"]


def test_job_status_and_versions_report_completeness(env) -> None:
    _db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Comp Term"}).json()["id"]
    raw = template_bytes()
    prev = client.post(
        f"/timetable/terms/{tid}/import/preview",
        headers=hdr,
        files={"file": ("tpl.xlsx", raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()
    client.post(f"/timetable/terms/{tid}/import/{prev['batch_id']}/confirm", headers=hdr)

    gen = client.post(
        f"/timetable/terms/{tid}/generate",
        headers=hdr,
        json={"time_limit_seconds": 10, "random_seed": 7},
    )
    assert gen.status_code == 202
    job_id = gen.json()["job_id"]

    job = None
    for _ in range(60):
        job = client.get(f"/timetable/jobs/{job_id}", headers=hdr).json()
        if job["status"] in {"done", "failed", "cancelled"}:
            break
        time.sleep(0.25)
    assert job is not None and job["status"] == "done", job
    comp = job["completeness"]
    assert comp is not None
    assert comp["required_sessions"] > 0
    assert comp["scheduled_sessions"] == comp["required_sessions"]
    assert comp["unplaced_sessions"] == 0
    assert comp["scheduled_periods"] == comp["required_periods"]

    vers = client.get(f"/timetable/terms/{tid}/versions", headers=hdr).json()
    assert vers[0]["metrics"]["unplaced_sessions"] == 0
    assert vers[0]["metrics"]["scheduled_sessions"] == comp["required_sessions"]


def _workbook_with_settings(overrides: dict[str, object], *, drop_keys: set[str] | None = None) -> bytes:
    drop = {k.casefold() for k in (drop_keys or set())}
    wb = load_workbook(BytesIO(template_bytes()))
    ws = wb["Settings"]
    kept_rows: list[tuple[object, object]] = []
    seen: set[str] = set()
    for row in ws.iter_rows(min_row=2, values_only=True):
        key = str(row[0]).strip() if row and row[0] is not None else ""
        if not key:
            continue
        k = key.casefold()
        if k in drop:
            continue
        val = overrides[key] if key in overrides else row[1]
        seen.add(k)
        kept_rows.append((key, val))
    for key, val in overrides.items():
        if key.casefold() not in seen and key.casefold() not in drop:
            kept_rows.append((key, val))
    ws.delete_rows(2, ws.max_row)
    for key, val in kept_rows:
        ws.append([key, val])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def test_patched_settings_reach_solver_and_version_snapshot(env, monkeypatch) -> None:
    import app.modules.timetable.router as tt_router

    db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Precedence Term"}).json()["id"]

    # 1. Workbook Settings sheet sets initial term defaults
    wb1 = _workbook_with_settings(
        {
            "w_home_room": 175,
            "w_gap": 22,
            "band_mode": "yes",
            "one_lab_per_half_day": "no",
            "solver_time_limit_seconds": 45,
        }
    )
    prev1 = client.post(
        f"/timetable/terms/{tid}/import/preview",
        headers=hdr,
        files={"file": ("wb1.xlsx", wb1, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()
    assert prev1["ok"] is True, prev1["errors"]
    conf1 = client.post(f"/timetable/terms/{tid}/import/{prev1['batch_id']}/confirm", headers=hdr)
    assert conf1.status_code == 200, conf1.text

    s1 = client.get(f"/timetable/terms/{tid}/settings", headers=hdr).json()["settings"]
    assert s1["w_home_room"] == 175
    assert s1["w_gap"] == 22
    assert s1["band_mode"] is True
    assert s1["one_lab_per_half_day"] is False
    assert s1["solver_time_limit_seconds"] == 45

    # 2. PATCH overrides workbook defaults (PATCH wins over prior import)
    patched = {
        "w_gap": 18,
        "w_day_length": 4,
        "w_home_room": 310,
        "w_extra_room": 140,
        "w_room_switch": 95,
        "w_afternoon": 35,
        "w_start": 12,
        "band_mode": False,
        "one_lab_per_half_day": True,
    }
    r_patch = client.request("PATCH", f"/timetable/terms/{tid}/settings", headers=hdr, json=patched)
    assert r_patch.status_code == 200, r_patch.text
    s2 = client.get(f"/timetable/terms/{tid}/settings", headers=hdr).json()["settings"]
    for key, val in patched.items():
        assert s2[key] == val, (key, s2[key], val)

    # 3. Spy on router.solve and run class generation
    real_solve = tt_router.solve
    captured_settings = []

    def _spy_solve(data, options):
        captured_settings.append(data.settings)
        return real_solve(data, options)

    monkeypatch.setattr(tt_router, "solve", _spy_solve)

    gen = client.post(
        f"/timetable/terms/{tid}/generate",
        headers=hdr,
        json={"time_limit_seconds": 10, "random_seed": 77},
    )
    assert gen.status_code == 202, gen.text
    job_id = gen.json()["job_id"]

    job = None
    for _ in range(60):
        job = client.get(f"/timetable/jobs/{job_id}", headers=hdr).json()
        if job["status"] in {"done", "failed", "cancelled"}:
            break
        time.sleep(0.25)
    assert job is not None and job["status"] == "done", job
    version_id = job["version_id"]

    # 4. All 9 patched settings reached the solver and were recorded on the version
    assert len(captured_settings) == 1
    used = captured_settings[0]
    for key, val in patched.items():
        assert getattr(used, key) == val, (key, getattr(used, key), val)
    assert used.solver_time_limit_seconds == 10
    assert used.random_seed == 77

    ver_db = db.get(TTVersion, version_id)
    assert ver_db is not None
    for key, val in patched.items():
        assert ver_db.settings_json[key] == val, (key, ver_db.settings_json.get(key), val)
    assert ver_db.settings_json["solver_time_limit_seconds"] == 10
    assert ver_db.settings_json["random_seed"] == 77

    ver_api = client.get(f"/timetable/versions/{version_id}", headers=hdr)
    assert ver_api.status_code == 200, ver_api.text
    api_settings = ver_api.json()["settings"]
    for key, val in patched.items():
        assert api_settings[key] == val, (key, api_settings.get(key), val)
    assert api_settings["solver_time_limit_seconds"] == 10
    assert api_settings["random_seed"] == 77

    # 5. Re-importing a workbook later overwrites ONLY keys explicitly present;
    # omitted keys keep their current PATCHed values.
    wb2 = _workbook_with_settings({"w_home_room": 160}, drop_keys={"w_extra_room"})
    prev2 = client.post(
        f"/timetable/terms/{tid}/import/preview",
        headers=hdr,
        files={"file": ("wb2.xlsx", wb2, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()
    assert prev2["ok"] is True, prev2["errors"]
    conf2 = client.post(f"/timetable/terms/{tid}/import/{prev2['batch_id']}/confirm", headers=hdr)
    assert conf2.status_code == 200, conf2.text

    s3 = client.get(f"/timetable/terms/{tid}/settings", headers=hdr).json()["settings"]
    assert s3["w_home_room"] == 160
    assert s3["w_extra_room"] == 140


def test_reimport_preserves_omitted_settings_and_preview_lists_changes(env) -> None:
    _db, client, tokens = env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = client.post("/timetable/terms", headers=hdr, json={"name": "Selective Reimport"}).json()["id"]

    # 1. First import omits optional keys -> fills global defaults
    wb_first = _workbook_with_settings(
        {},
        drop_keys={"w_home_room", "w_extra_room", "band_mode", "one_lab_per_half_day"},
    )
    prev_first = client.post(
        f"/timetable/terms/{tid}/import/preview",
        headers=hdr,
        files={"file": ("first.xlsx", wb_first, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()
    assert prev_first["ok"] is True, prev_first["errors"]
    conf_first = client.post(f"/timetable/terms/{tid}/import/{prev_first['batch_id']}/confirm", headers=hdr)
    assert conf_first.status_code == 200, conf_first.text

    s_first = client.get(f"/timetable/terms/{tid}/settings", headers=hdr).json()["settings"]
    assert s_first["w_home_room"] == 120
    assert s_first["w_extra_room"] == 80
    assert s_first["band_mode"] is False
    assert s_first["one_lab_per_half_day"] is True

    # 2. Officer tunes settings via PATCH
    r_patch = client.request(
        "PATCH",
        f"/timetable/terms/{tid}/settings",
        headers=hdr,
        json={"w_home_room": 250, "w_extra_room": 150, "band_mode": True, "random_seed": 99},
    )
    assert r_patch.status_code == 200, r_patch.text

    # 3. Preview re-import: w_home_room changed (250 -> 180), w_gap unchanged (10),
    # random_seed blank (ignored), w_extra_room & band_mode omitted (preserved)
    wb_re = _workbook_with_settings(
        {"w_home_room": 180, "w_gap": 10, "random_seed": ""},
        drop_keys={"w_extra_room", "band_mode"},
    )
    prev_re = client.post(
        f"/timetable/terms/{tid}/import/preview",
        headers=hdr,
        files={"file": ("reimport.xlsx", wb_re, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()
    assert prev_re["ok"] is True, prev_re["errors"]
    assert prev_re["settings_changes"] == [
        {
            "key": "w_home_room",
            "label": "Keep classes in home room",
            "current_value": 250,
            "new_value": 180,
        }
    ]

    # 4. Confirm re-import: only listed key overwrites; omitted keys & blank random_seed keep PATCHed values
    conf_re = client.post(f"/timetable/terms/{tid}/import/{prev_re['batch_id']}/confirm", headers=hdr)
    assert conf_re.status_code == 200, conf_re.text

    s_after = client.get(f"/timetable/terms/{tid}/settings", headers=hdr).json()["settings"]
    assert s_after["w_home_room"] == 180
    assert s_after["w_extra_room"] == 150
    assert s_after["band_mode"] is True
    assert s_after["random_seed"] == 99

    # 5. Re-previewing the same workbook reports no setting changes
    prev_again = client.post(
        f"/timetable/terms/{tid}/import/preview",
        headers=hdr,
        files={"file": ("reimport.xlsx", wb_re, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()
    assert prev_again["ok"] is True
    assert prev_again["settings_changes"] == []
