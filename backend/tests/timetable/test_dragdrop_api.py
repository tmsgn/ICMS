"""API tests for drag-and-drop feasibility, lab-pair moves, swaps, optimistic concurrency,
published-version locking, undo/redo history, audit logging, and RBAC (401/403/409/422).
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import AuditLog
from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import (
    ROLE_ADMIN,
    ROLE_CAFETERIA_GATE,
    ROLE_CAFETERIA_OFFICER,
    ROLE_DORM_OFFICER,
    ROLE_TIMETABLE_OFFICER,
)
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import validate
from app.modules.timetable.engine.versions import version_metrics
from app.modules.timetable.importer import read_workbook
from app.modules.timetable.importers import upsert_import_data_into_term
from app.modules.timetable.models import TTManualEdit, TTTerm, TTVersion
from app.modules.timetable.repository import load_term_import_data, save_solver_version

from tests.core.conftest import SyncASGIClient
from tests.timetable.engine.test_feasibility import _rich_synthetic_data

REPO_ROOT = Path(__file__).resolve().parents[3]
REAL_SAMPLE = REPO_ROOT / "docs" / "sample_data" / "sample_input_real.xlsx"


@pytest.fixture
def dragdrop_env(tmp_path: Path):
    db_file = tmp_path / "tt_dragdrop.db"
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
        computing = get_or_create_default_faculty(db)
        tokens: dict[str, dict[str, str]] = {}
        users: dict[str, User] = {}
        for role in (
            ROLE_ADMIN,
            ROLE_TIMETABLE_OFFICER,
            ROLE_DORM_OFFICER,
            ROLE_CAFETERIA_OFFICER,
            ROLE_CAFETERIA_GATE,
        ):
            u = User(
                username=f"dd_{role}",
                email=None,
                password_hash=hash_password("Pass!123"),
                role=role,
                faculty_id=computing.id if role == ROLE_TIMETABLE_OFFICER else None,
                is_active=True,
            )
            db.add(u)
            db.commit()
            db.refresh(u)
            users[role] = u
            tokens[role] = {"Authorization": f"Bearer {create_access_token(u)}"}

        # Seed rich synthetic term (lab pair, combined lecture, co-teachers, weekly_frequency=2)
        term = TTTerm(
            faculty_id=computing.id,
            name="DragDrop Term",
            academic_year="2026/27",
            semester="1",
            working_days=[1, 2, 3, 4, 5],
            default_settings={"band_mode": True, "ethiopian_time_labels": True, "one_lab_per_half_day": True},
            created_by=users[ROLE_TIMETABLE_OFFICER].id,
        )
        db.add(term)
        db.flush()
        synth = _rich_synthetic_data(band_mode=True)
        upsert_import_data_into_term(db, term, synth)
        db.commit()

        loaded = load_term_import_data(db, term.id)
        solved = solve(loaded, SolveOptions(time_limit_seconds=10, random_seed=42))
        report = validate(loaded, solved.placements)
        assert report.ok, report.violations
        metrics = version_metrics(loaded, solved.placements)
        version, _ = save_solver_version(
            db,
            term.id,
            solved,
            report,
            seed=42,
            settings_snapshot=term.default_settings,
            metrics=metrics,
            created_by=users[ROLE_TIMETABLE_OFFICER].id,
        )
        db.commit()

        yield db, SyncASGIClient(application), tokens, term.id, version.id
    finally:
        db.close()
        eng.dispose()


def test_feasible_moves_lecture_pair_combined_and_swap(dragdrop_env) -> None:
    _db, client, tokens, _term_id, vid = dragdrop_env
    h = tokens[ROLE_TIMETABLE_OFFICER]

    # 1. Lecture with weekly_frequency=2 -> home room ranked first, Ethiopian times, blocking_summary
    r = client.get(f"/timetable/versions/{vid}/sessions/SE1A-CS101-LEC:0/feasible-moves", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["locked"] is False
    assert body["is_lab_pair"] is False
    assert body["last_modified"] == "rev-0"
    assert len(body["slots"]) == 50
    assert body["has_any_valid_move"] is True
    assert isinstance(body["compute_ms"], (int, float))
    assert len(body["blocking_summary"]) >= 1
    assert all("rule_label" in item for item in body["blocking_summary"])

    valid_slots = [s for s in body["slots"] if s["valid"] and not s["is_current"]]
    assert valid_slots
    for s in valid_slots:
        assert "EC" in s["time_label"]
        assert len(s["valid_rooms"]) >= 1
        assert "quality_delta" in s["valid_rooms"][0]
        assert "summary" in s["valid_rooms"][0]["quality_delta"]
        room_codes = [vr["room_code"] for vr in s["valid_rooms"]]
        if "LH-1" in room_codes:
            assert s["valid_rooms"][0]["room_code"] == "LH-1"
            assert s["valid_rooms"][0]["is_home_room"] is True

    # Blocked slots carry plain-language rule_label + display_message
    blocked = [s for s in body["slots"] if not s["valid"]]
    assert blocked
    assert all(s["blocking_reasons"] for s in blocked)
    assert all("rule_label" in b and "display_message" in b for s in blocked for b in s["blocking_reasons"])

    # 2. Lab pair reports unit_description and is_lab_pair=True
    r_pair = client.get(f"/timetable/versions/{vid}/sessions/SE1A-CS104-LAB-G1:0/feasible-moves", headers=h)
    assert r_pair.status_code == 200
    pair_body = r_pair.json()
    assert pair_body["is_lab_pair"] is True
    assert pair_body["partner_session_code"] == "SE1A-CS104-LAB-G2"
    assert "G1 and G2 labs together" in (pair_body["unit_description"] or "")

    # 3. Combined lecture reports is_combined=True
    r_comb = client.get(f"/timetable/versions/{vid}/sessions/COMB-CS102-LEC:0/feasible-moves", headers=h)
    assert r_comb.status_code == 200
    comb_body = r_comb.json()
    assert comb_body["is_combined"] is True
    assert "2 sections" in (comb_body["unit_description"] or "")

    # 4. Unknown session returns 404
    r_404 = client.get(f"/timetable/versions/{vid}/sessions/NO-SUCH-SESSION:0/feasible-moves", headers=h)
    assert r_404.status_code == 404


def test_lab_pair_move_swap_undo_redo_concurrency_and_audit(dragdrop_env) -> None:
    db, client, tokens, _term_id, vid = dragdrop_env
    h = tokens[ROLE_TIMETABLE_OFFICER]

    # Initial version state
    ver0 = client.get(f"/timetable/versions/{vid}", headers=h).json()
    rev0 = ver0["last_modified"]
    assert ver0["can_undo"] is False
    assert ver0["can_redo"] is False

    # 1. Move a lab pair atomically using feasibility data
    feas_pair = client.get(
        f"/timetable/versions/{vid}/sessions/SE1A-CS104-LAB-G1:0/feasible-moves", headers=h
    ).json()
    pair_slot = next(s for s in feas_pair["slots"] if s["valid"] and not s["is_current"])
    mv_pair = client.post(
        f"/timetable/versions/{vid}/move",
        headers=h,
        json={
            "session_code": "SE1A-CS104-LAB-G1",
            "occurrence": 0,
            "day": pair_slot["day"],
            "start_block": pair_slot["primary_start_block"],
            "partner_start_block": pair_slot["partner_start_block"],
            "room_code": pair_slot["valid_rooms"][0]["room_code"],
            "expected_last_modified": rev0,
        },
    )
    assert mv_pair.status_code == 200, mv_pair.text
    mv_body = mv_pair.json()
    assert mv_body["moved_pair"] is True
    assert mv_body["can_undo"] is True
    assert mv_body["can_redo"] is False
    assert "G1 & G2 labs" in mv_body["display_message"]
    rev1 = mv_body["last_modified"]
    assert rev1 != rev0

    # Verify BOTH G1 and G2 moved to the target day and room
    ver1 = client.get(f"/timetable/versions/{vid}", headers=h).json()
    p_g1 = next(p for p in ver1["placements"] if p["session_code"] == "SE1A-CS104-LAB-G1")
    p_g2 = next(p for p in ver1["placements"] if p["session_code"] == "SE1A-CS104-LAB-G2")
    assert p_g1["day"] == pair_slot["day"]
    assert p_g2["day"] == pair_slot["day"]
    assert p_g1["room_code"] == p_g2["room_code"] == pair_slot["valid_rooms"][0]["room_code"]
    assert ver1["manually_edited"] is True

    # 2. Optimistic concurrency: stale rev0 MUST return 409 Conflict
    stale_mv = client.post(
        f"/timetable/versions/{vid}/move",
        headers=h,
        json={
            "session_code": "SE1A-CS101-LEC",
            "occurrence": 0,
            "day": 1,
            "start_block": "P1",
            "room_code": "LH-1",
            "expected_last_modified": rev0,
        },
    )
    assert stale_mv.status_code == 409

    # 3. Forced invalid move (wrong room type LAB-1 for a lecture) MUST return 422 and NOT mutate rev1
    bad_mv = client.post(
        f"/timetable/versions/{vid}/move",
        headers=h,
        json={
            "session_code": "SE1A-CS101-LEC",
            "occurrence": 0,
            "day": 1,
            "start_block": "P1",
            "room_code": "LAB-1",
            "expected_last_modified": rev1,
        },
    )
    assert bad_mv.status_code == 422
    assert "room_type" in bad_mv.json()["detail"]["violation_kinds"]
    assert client.get(f"/timetable/versions/{vid}", headers=h).json()["last_modified"] == rev1

    # 4. Perform a second valid move on a lecture
    feas_lec = client.get(
        f"/timetable/versions/{vid}/sessions/SE1A-CS101-LEC:0/feasible-moves", headers=h
    ).json()
    lec_slot = next(s for s in feas_lec["slots"] if s["valid"] and not s["is_current"])
    mv2 = client.post(
        f"/timetable/versions/{vid}/move",
        headers=h,
        json={
            "session_code": "SE1A-CS101-LEC",
            "occurrence": 0,
            "day": lec_slot["day"],
            "start_block": lec_slot["start_block"],
            "room_code": lec_slot["valid_rooms"][0]["room_code"],
            "expected_last_modified": rev1,
        },
    )
    assert mv2.status_code == 200
    rev2 = mv2.json()["last_modified"]
    assert len(mv2.json()["edit_history"]) == 2

    # 5. Undo lecture move -> rev3, can_undo=True, can_redo=True
    # First check stale undo gets 409
    assert (
        client.post(
            f"/timetable/versions/{vid}/undo", headers=h, json={"expected_last_modified": rev0}
        ).status_code
        == 409
    )
    u1 = client.post(
        f"/timetable/versions/{vid}/undo", headers=h, json={"expected_last_modified": rev2}
    )
    assert u1.status_code == 200
    assert u1.json()["can_undo"] is True
    assert u1.json()["can_redo"] is True
    rev3 = u1.json()["last_modified"]

    # 6. Undo lab pair move -> back to original solver placements (cursor 0 -> manually_edited=False)
    u2 = client.post(
        f"/timetable/versions/{vid}/undo", headers=h, json={"expected_last_modified": rev3}
    )
    assert u2.status_code == 200
    assert u2.json()["can_undo"] is False
    assert u2.json()["can_redo"] is True
    rev4 = u2.json()["last_modified"]

    # Nothing left to undo -> 409
    assert client.post(f"/timetable/versions/{vid}/undo", headers=h).status_code == 409

    ver_back = client.get(f"/timetable/versions/{vid}", headers=h).json()
    assert ver_back["manually_edited"] is False
    orig_g1 = next(p for p in ver0["placements"] if p["session_code"] == "SE1A-CS104-LAB-G1")
    back_g1 = next(p for p in ver_back["placements"] if p["session_code"] == "SE1A-CS104-LAB-G1")
    assert (back_g1["day"], back_g1["start"], back_g1["room_code"]) == (
        orig_g1["day"],
        orig_g1["start"],
        orig_g1["room_code"],
    )

    # 7. Redo lab pair move -> reapplied!
    r1 = client.post(
        f"/timetable/versions/{vid}/redo", headers=h, json={"expected_last_modified": rev4}
    )
    assert r1.status_code == 200
    assert r1.json()["can_undo"] is True
    assert r1.json()["can_redo"] is True
    ver_redone = client.get(f"/timetable/versions/{vid}", headers=h).json()
    assert ver_redone["manually_edited"] is True
    redone_g1 = next(p for p in ver_redone["placements"] if p["session_code"] == "SE1A-CS104-LAB-G1")
    assert redone_g1["day"] == pair_slot["day"]

    # 8. History endpoint matches
    hist = client.get(f"/timetable/versions/{vid}/history", headers=h).json()
    assert hist["cursor"] == 1
    assert len(hist["edit_history"]) == 2
    assert hist["edit_history"][0]["active"] is True
    assert hist["edit_history"][1]["active"] is False

    # 9. Audit log contains move, undo, redo
    actions = list(
        db.scalars(
            select(AuditLog.action).where(
                AuditLog.entity_type == "timetable_version", AuditLog.entity_id == vid
            )
        )
    )
    assert "timetable_manual_edit" in actions
    assert "timetable_undo" in actions
    assert "timetable_redo" in actions


def test_swap_concurrency_and_feasible_moves_on_manually_edited_version(dragdrop_env) -> None:
    _db, client, tokens, _term_id, vid = dragdrop_env
    h = tokens[ROLE_TIMETABLE_OFFICER]

    # 1. Move a lecture first so the version is manually edited
    ver0 = client.get(f"/timetable/versions/{vid}", headers=h).json()
    rev0 = ver0["last_modified"]
    feas0 = client.get(
        f"/timetable/versions/{vid}/sessions/SE1A-CS101-LEC:0/feasible-moves", headers=h
    ).json()
    target = next(s for s in feas0["slots"] if s["valid"] and not s["is_current"])
    mv = client.post(
        f"/timetable/versions/{vid}/move",
        headers=h,
        json={
            "session_code": "SE1A-CS101-LEC",
            "occurrence": 0,
            "day": target["day"],
            "start_block": target["start_block"],
            "room_code": target["valid_rooms"][0]["room_code"],
            "expected_last_modified": rev0,
        },
    )
    assert mv.status_code == 200
    rev1 = mv.json()["last_modified"]

    # 2. Feasible-moves on the manually edited version reflects the new current slot!
    feas1 = client.get(
        f"/timetable/versions/{vid}/sessions/SE1A-CS101-LEC:0/feasible-moves", headers=h
    ).json()
    assert feas1["last_modified"] == rev1
    current_slots = [s for s in feas1["slots"] if s["is_current"]]
    assert len(current_slots) == 1
    assert current_slots[0]["day"] == target["day"]
    assert current_slots[0]["start_block"] == target["start_block"]

    # 3. Swap SE1A-CS101-LEC:0 with SE1B-CS103-LEC:0 (both 2-period lectures with Dr. Ada)
    # First check stale expected_last_modified returns 409 on /swap
    stale_sw = client.post(
        f"/timetable/versions/{vid}/swap",
        headers=h,
        json={
            "first_session_code": "SE1A-CS101-LEC",
            "first_occurrence": 0,
            "second_session_code": "SE1B-CS103-LEC",
            "second_occurrence": 0,
            "expected_last_modified": rev0,
        },
    )
    assert stale_sw.status_code == 409

    # Find any valid swap candidate from feasible-moves across our 2-period lectures
    swapped = False
    for ref in ("SE1A-CS101-LEC:0", "SE1A-CS101-LEC:1", "SE1B-CS103-LEC:0"):
        f_resp = client.get(
            f"/timetable/versions/{vid}/sessions/{ref}/feasible-moves", headers=h
        ).json()
        cand_slot = next((s for s in f_resp["slots"] if s["swap_candidates"]), None)
        if cand_slot is not None:
            sc = cand_slot["swap_candidates"][0]
            first_code, first_occ = ref.split(":")
            sw = client.post(
                f"/timetable/versions/{vid}/swap",
                headers=h,
                json={
                    "first_session_code": first_code,
                    "first_occurrence": int(first_occ),
                    "second_session_code": sc["session_code"],
                    "second_occurrence": sc["occurrence"],
                    "expected_last_modified": f_resp["last_modified"],
                },
            )
            assert sw.status_code == 200, sw.text
            assert sw.json()["can_undo"] is True
            # Undo the swap cleanly
            u = client.post(
                f"/timetable/versions/{vid}/undo",
                headers=h,
                json={"expected_last_modified": sw.json()["last_modified"]},
            )
            assert u.status_code == 200
            swapped = True
            break

    # Even if two lectures didn't collide, directly swap SE1A-CS101-LEC:0 and SE1B-CS103-LEC:0 if valid
    if not swapped:
        sw = client.post(
            f"/timetable/versions/{vid}/swap",
            headers=h,
            json={
                "first_session_code": "SE1A-CS101-LEC",
                "first_occurrence": 0,
                "second_session_code": "SE1B-CS103-LEC",
                "second_occurrence": 0,
                "expected_last_modified": rev1,
            },
        )
        assert sw.status_code in {200, 422}
        if sw.status_code == 200:
            u = client.post(
                f"/timetable/versions/{vid}/undo",
                headers=h,
                json={"expected_last_modified": sw.json()["last_modified"]},
            )
            assert u.status_code == 200


def test_published_version_requires_unpublish_before_editing(dragdrop_env) -> None:
    _db, client, tokens, _term_id, vid = dragdrop_env
    h = tokens[ROLE_TIMETABLE_OFFICER]

    # Publish version
    pub = client.post(f"/timetable/versions/{vid}/publish", headers=h)
    assert pub.status_code == 200

    # feasible-moves returns locked=True with explicit unpublish reason
    feas = client.get(
        f"/timetable/versions/{vid}/sessions/SE1A-CS101-LEC:0/feasible-moves", headers=h
    )
    assert feas.status_code == 200
    assert feas.json()["locked"] is True
    assert "Unpublish" in feas.json()["lock_reason"]

    # /move, /swap, /undo, /redo ALL return 409 Conflict mentioning Unpublish
    for path, payload in (
        (
            f"/timetable/versions/{vid}/move",
            {"session_code": "SE1A-CS101-LEC", "occurrence": 0, "day": 1, "start_block": "P1", "room_code": "LH-1"},
        ),
        (
            f"/timetable/versions/{vid}/swap",
            {"first_session_code": "SE1A-CS101-LEC", "second_session_code": "SE1B-CS103-LEC"},
        ),
        (f"/timetable/versions/{vid}/undo", {}),
        (f"/timetable/versions/{vid}/redo", {}),
    ):
        resp = client.post(path, headers=h, json=payload)
        assert resp.status_code == 409, (path, resp.status_code, resp.text)
        assert "Unpublish" in resp.json()["detail"]

    # Unpublish -> feasible-moves unlocks and moves work again
    unpub = client.post(f"/timetable/versions/{vid}/unpublish", headers=h)
    assert unpub.status_code == 200
    feas2 = client.get(
        f"/timetable/versions/{vid}/sessions/SE1A-CS101-LEC:0/feasible-moves", headers=h
    ).json()
    assert feas2["locked"] is False


def test_lab_pair_accepts_other_band_drop_and_history_caps_at_100(dragdrop_env) -> None:
    _db, client, tokens, _term_id, vid = dragdrop_env
    h = tokens[ROLE_TIMETABLE_OFFICER]

    # 1. Drag G2 (2-period) onto G1's band cell (P3 or P8) with partner_start_block omitted -> server resolves both!
    feas_g2 = client.get(
        f"/timetable/versions/{vid}/sessions/SE1A-CS104-LAB-G2:0/feasible-moves", headers=h
    ).json()
    other_band_slot = next(
        s for s in feas_g2["slots"] if s["valid"] and not s["is_current"] and s["start_block"] in {"P3", "P8"}
    )
    mv_other = client.post(
        f"/timetable/versions/{vid}/move",
        headers=h,
        json={
            "session_code": "SE1A-CS104-LAB-G2",
            "occurrence": 0,
            "day": other_band_slot["day"],
            "start_block": other_band_slot["start_block"],  # P3 or P8 (the partner's band cell!)
            "room_code": other_band_slot["valid_rooms"][0]["room_code"],
            "expected_last_modified": feas_g2["last_modified"],
        },
    )
    assert mv_other.status_code == 200, mv_other.text
    assert mv_other.json()["moved_pair"] is True

    # 2. Manual edit history caps at 100 entries per version, dropping oldest and reporting history_trimmed
    feas_lec = client.get(
        f"/timetable/versions/{vid}/sessions/SE1A-CS101-LEC:0/feasible-moves", headers=h
    ).json()
    cur_slot = next(s for s in feas_lec["slots"] if s["is_current"])
    alt_slot = next(s for s in feas_lec["slots"] if s["valid"] and not s["is_current"])
    cur_room = cur_slot["valid_rooms"][0]["room_code"]
    alt_room = alt_slot["valid_rooms"][0]["room_code"]

    # Already have 1 edit (lab pair move); apply 104 more alternating moves -> total 105 edits!
    rev = mv_other.json()["last_modified"]
    for step in range(104):
        target = alt_slot if step % 2 == 0 else cur_slot
        room = alt_room if step % 2 == 0 else cur_room
        r = client.post(
            f"/timetable/versions/{vid}/move",
            headers=h,
            json={
                "session_code": "SE1A-CS101-LEC",
                "occurrence": 0,
                "day": target["day"],
                "start_block": target["start_block"],
                "room_code": room,
                "expected_last_modified": rev,
            },
        )
        assert r.status_code == 200, (step, r.text)
        rev = r.json()["last_modified"]

    hist = client.get(f"/timetable/versions/{vid}/history", headers=h).json()
    assert hist["history_limit"] == 100
    assert hist["history_trimmed"] is True
    assert hist["trimmed_count"] == 5
    assert len(hist["edit_history"]) == 100
    assert hist["edit_history"][0]["seq"] == 6
    assert hist["edit_history"][-1]["seq"] == 105
    assert hist["can_undo"] is True

    # GET /versions/{id} exposes the same trim metadata
    ver = client.get(f"/timetable/versions/{vid}", headers=h).json()
    assert ver["history_trimmed"] is True
    assert ver["trimmed_count"] == 5
    assert len(ver["edit_history"]) == 100

    # Undo still works cleanly on the trimmed stack
    u = client.post(f"/timetable/versions/{vid}/undo", headers=h, json={"expected_last_modified": rev})
    assert u.status_code == 200
    assert u.json()["history_trimmed"] is True
    assert u.json()["trimmed_count"] == 5

    # Verify edits are stored in the normalized tt_manual_edits table (NOT inline in settings_json)
    rows = list(_db.scalars(select(TTManualEdit).where(TTManualEdit.version_id == vid)))
    assert len(rows) == 100
    ver_obj = _db.get(TTVersion, vid)
    assert ver_obj is not None
    assert "_manual_history" not in (ver_obj.settings_json or {})

    # Verify deleting the version cascades and removes all tt_manual_edits rows
    _db.delete(ver_obj)
    _db.commit()
    remaining = list(_db.scalars(select(TTManualEdit).where(TTManualEdit.version_id == vid)))
    assert remaining == []


def test_dragdrop_routes_rbac_401_403_200(dragdrop_env) -> None:
    _db, client, tokens, _term_id, vid = dragdrop_env

    endpoints = [
        ("GET", f"/timetable/versions/{vid}/sessions/SE1A-CS101-LEC:0/feasible-moves", None),
        ("GET", f"/timetable/versions/{vid}/history", None),
        ("POST", f"/timetable/versions/{vid}/undo", {}),
        ("POST", f"/timetable/versions/{vid}/redo", {}),
    ]
    for method, url, body in endpoints:
        # Anonymous -> 401
        assert client.request(method, url, json=body).status_code == 401
        # Disallowed roles -> 403
        for bad_role in (ROLE_DORM_OFFICER, ROLE_CAFETERIA_OFFICER, ROLE_CAFETERIA_GATE):
            assert client.request(method, url, headers=tokens[bad_role], json=body).status_code == 403
        # Allowed roles -> not 401/403
        for good_role in (ROLE_TIMETABLE_OFFICER, ROLE_ADMIN):
            resp = client.request(method, url, headers=tokens[good_role], json=body)
            assert resp.status_code not in {401, 403}


def test_real_sample_api_feasible_moves_under_500ms(tmp_path: Path) -> None:
    """Measure end-to-end API latency (DB load + fast feasibility + display formatting) on 386 sessions."""
    assert REAL_SAMPLE.exists()
    db_file = tmp_path / "tt_real_perf.db"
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
        computing = get_or_create_default_faculty(db)
        u = User(
            username="perf_officer",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=ROLE_TIMETABLE_OFFICER,
            faculty_id=computing.id,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        headers = {"Authorization": f"Bearer {create_access_token(u)}"}

        parsed = read_workbook(REAL_SAMPLE)
        assert parsed.ok and parsed.data is not None
        term = TTTerm(
            faculty_id=computing.id,
            name="Real Sample Perf",
            academic_year="2026/27",
            semester="1",
            working_days=list(parsed.data.settings.working_days),
            default_settings={
                "band_mode": parsed.data.settings.band_mode,
                "ethiopian_time_labels": parsed.data.settings.ethiopian_time_labels,
                "one_lab_per_half_day": parsed.data.settings.one_lab_per_half_day,
            },
            created_by=u.id,
        )
        db.add(term)
        db.flush()
        upsert_import_data_into_term(db, term, parsed.data)
        db.commit()

        loaded = load_term_import_data(db, term.id)
        solved = solve(loaded, SolveOptions(time_limit_seconds=30, random_seed=101))
        report = validate(loaded, solved.placements)
        assert report.ok
        version, _ = save_solver_version(
            db,
            term.id,
            solved,
            report,
            seed=101,
            settings_snapshot=term.default_settings,
            metrics=version_metrics(loaded, solved.placements),
            created_by=u.id,
        )
        db.commit()

        import statistics

        client = SyncASGIClient(application)
        sample_refs = [f"{p.session_code}:{p.occurrence}" for p in solved.placements[:7]]
        api_ms: list[float] = []
        timings: list[dict] = []
        for idx, ref in enumerate(sample_refs):
            t0 = time.perf_counter()
            r = client.get(
                f"/timetable/versions/{version.id}/sessions/{ref}/feasible-moves",
                headers=headers,
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            assert r.status_code == 200, r.text
            body = r.json()
            tm = body["timings_ms"]
            timings.append(tm)
            api_ms.append(elapsed)
            if idx == 0:
                assert tm["cache_hit"] is False
            else:
                assert tm["cache_hit"] is True

        warm_ms = api_ms[1:]
        warm_median = statistics.median(warm_ms)
        max_ms = max(api_ms)
        print(
            f"\n[API PERF 386-session real sample] cold={api_ms[0]:.2f}ms "
            f"warm_median={warm_median:.2f}ms max={max_ms:.2f}ms "
            f"timings={[(round(t['load_ms'], 1), round(t['compute_ms'], 1), round(t['serialize_ms'], 1), t['cache_hit']) for t in timings]}"
        )
        assert warm_median < 500.0, f"Warm median feasible-moves exceeded 500ms: {warm_median:.2f}ms"
        assert max_ms < 1500.0, f"API feasible-moves max exceeded 1500ms: {max_ms:.2f}ms"

        # Applying a manual move changes last_modified and cleanly misses the stale cache entry.
        p0 = solved.placements[0]
        r_feas0 = client.get(
            f"/timetable/versions/{version.id}/sessions/{p0.session_code}:{p0.occurrence}/feasible-moves",
            headers=headers,
        ).json()
        alt_slot = next((s for s in r_feas0["slots"] if s["valid"] and not s["is_current"]), None)
        if alt_slot is not None:
            r_mv = client.post(
                f"/timetable/versions/{version.id}/move",
                headers=headers,
                json={
                    "session_code": p0.session_code,
                    "occurrence": p0.occurrence,
                    "day": alt_slot["day"],
                    "start_block": alt_slot["primary_start_block"],
                    "room_code": alt_slot["valid_rooms"][0]["room_code"],
                    "expected_last_modified": r_feas0["last_modified"],
                },
            )
            assert r_mv.status_code == 200, r_mv.text
            r_after = client.get(
                f"/timetable/versions/{version.id}/sessions/{p0.session_code}:{p0.occurrence}/feasible-moves",
                headers=headers,
            ).json()
            assert r_after["timings_ms"]["cache_hit"] is False
            assert r_after["last_modified"] != r_feas0["last_modified"]
    finally:
        db.close()
        eng.dispose()
