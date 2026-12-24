"""Tests for the officer display layer (plain-language rule labels, Ethiopian clock formatting, enriched placements)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.display import (
    RULE_LABELS,
    format_violation,
    format_violation_message,
    rule_label,
)
from app.modules.timetable.engine.exam.validator import EXAM_VALIDATOR_KINDS
from app.modules.timetable.engine.validator import KINDS as CLASS_VALIDATOR_KINDS
from app.modules.timetable.models import TTViolation
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_every_class_and_exam_validator_kind_has_human_rule_label() -> None:
    for kind in (*CLASS_VALIDATOR_KINDS, *EXAM_VALIDATOR_KINDS):
        assert kind in RULE_LABELS, f"Missing RULE_LABELS entry for {kind}"
        label = rule_label(kind)
        assert label and "_" not in label
    assert rule_label("room_clash") == "Room double-booked"
    assert rule_label("teacher_clash") == "Instructor double-booked"
    assert rule_label("group_clash") == "Student group clash"


def test_format_violation_message_converts_day_and_western_times_to_ethiopian() -> None:
    raw = "Room LH-1 has overlapping sessions on Day 1 at 08:00-10:00 (P3)."
    formatted = format_violation_message(raw)
    assert "Monday" in formatted
    assert "2:00-3:45 EC" in formatted
    assert "3:50-4:30 EC" in formatted
    assert "Day 1" not in formatted
    assert "08:00-10:00" not in formatted

    v = format_violation("room_clash", raw)
    assert v["kind"] == "room_clash"
    assert v["rule_label"] == "Room double-booked"
    assert v["message"] == raw  # original engine/validator message preserved
    assert "Monday" in v["display_message"]


@pytest.fixture
def display_api_env(tmp_path: Path):
    db_file = tmp_path / "tt_display.db"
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
            username="disp_officer",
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
        yield db, SyncASGIClient(application), headers
    finally:
        db.close()
        eng.dispose()


def _poll_job(client: SyncASGIClient, job_id: int, headers: dict[str, str]) -> dict:
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        r = client.get(f"/timetable/jobs/{job_id}", headers=headers)
        data = r.json()
        if data["status"] not in {"queued", "running"}:
            return data
        time.sleep(0.05)
    raise AssertionError("Job timed out")


def test_version_and_move_responses_include_ethiopian_display_messages_and_rule_labels(display_api_env) -> None:
    db, client, headers = display_api_env
    term_id = client.post("/timetable/terms", headers=headers, json={"name": "Display Term"}).json()["id"]
    files = {"file": ("t.xlsx", template_bytes(), XLSX_MIME)}
    bid = client.post(f"/timetable/terms/{term_id}/import/preview", headers=headers, files=files).json()["batch_id"]
    assert client.post(f"/timetable/terms/{term_id}/import/{bid}/confirm", headers=headers).status_code == 200

    job_id = client.post(
        f"/timetable/terms/{term_id}/generate",
        headers=headers,
        json={"time_limit_seconds": 15},
    ).json()["job_id"]
    done = _poll_job(client, job_id, headers)
    vid = int(done["version_id"])

    # 1. GET /versions/{id} returns enriched placements with human display labels
    ver = client.get(f"/timetable/versions/{vid}", headers=headers).json()
    assert len(ver["placements"]) >= 3
    p0 = ver["placements"][0]
    assert p0["course_name"] == "Database Systems"
    assert p0["day_name"] in {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}
    assert "EC" in p0["time_label"]
    assert p0["display_label"].startswith("Database Systems (")
    assert p0["session_code"] not in p0["display_label"]

    # 2. Invalid move (onto lunch block or wrong room type) returns rule_label and Ethiopian display_message
    lec = next(p for p in ver["placements"] if p["session_type"] == "Lec")
    bad_mv = client.post(
        f"/timetable/versions/{vid}/move",
        headers=headers,
        json={
            "session_code": lec["session_code"],
            "occurrence": lec["occurrence"],
            "day": 1,
            "start_block": "P1",
            "room_code": "LAB-1",  # lecture in project_lab -> room_type + room_capacity violation
        },
    )
    assert bad_mv.status_code == 422
    detail = bad_mv.json()["detail"]
    assert len(detail["rule_labels"]) >= 1
    assert any(v["rule_label"] in {"Wrong room type", "Room capacity too small"} for v in detail["violations"])
    assert all("display_message" in v for v in detail["violations"])

    # 3. Valid move returns Ethiopian clock display_message (no "Day 1 P1")
    moved_msg = None
    for d in (5, 4, 3, 2, 1):
        for blk in ("P8", "P6", "P3", "P1"):
            ok_mv = client.post(
                f"/timetable/versions/{vid}/move",
                headers=headers,
                json={
                    "session_code": lec["session_code"],
                    "occurrence": lec["occurrence"],
                    "day": d,
                    "start_block": blk,
                    "room_code": lec["room_code"],
                },
            )
            if ok_mv.status_code == 200:
                moved_msg = ok_mv.json()["display_message"]
                break
        if moved_msg:
            break
    assert moved_msg is not None
    assert "Database Systems" in moved_msg
    assert "EC" in moved_msg
    assert "Day " not in moved_msg

    # 4. Violations on GET /versions/{id} include rule_label & display_message
    db.add(TTViolation(version_id=vid, kind="teacher_clash", message="Dr. Abebe double-booked on Day 2 at 10:00-11:00."))
    db.commit()
    ver2 = client.get(f"/timetable/versions/{vid}", headers=headers).json()
    assert len(ver2["violations"]) == 1
    assert ver2["violations"][0]["rule_label"] == "Instructor double-booked"
    assert "Tuesday" in ver2["violations"][0]["display_message"]
    assert "3:50-4:30 EC" in ver2["violations"][0]["display_message"]


def test_format_violation_message_converts_non_hour_exam_times_to_ec() -> None:
    from app.modules.timetable.display import format_time_range, format_violation_message

    assert format_time_range(None, 8 * 60 + 30, 10 * 60) == "2:30-4:00 EC"
    assert format_time_range(None, 14 * 60, 15 * 60 + 30) == "8:00-9:30 EC"
    msg = format_violation_message(
        "Room NDA 5 is booked by Faculty of Computing (Exam) on Monday, 08:30-10:00."
    )
    assert "2:30-4:00 EC" in msg
    assert "08:30-10:00" not in msg
    msg_pm = format_violation_message(
        "Room NDA 5 is booked by Faculty of Computing (Exam) on Monday, 14:00-15:30."
    )
    assert "8:00-9:30 EC" in msg_pm
    assert "14:00-15:30" not in msg_pm
