"""Stage E1 tests: exam setup GET/sync/audit, cancel, display, sort_order=0, viewer, export, snapshot, validator."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pymupdf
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
from app.modules.timetable.display import format_violation, rule_label
from app.modules.timetable.engine.exam import (
    ExamPlacement,
    solve_exams,
    validate_exams,
)
from app.modules.timetable.exam_export import export_exam_excel, export_exam_pdf
from app.modules.timetable.models import (
    TTExam,
    TTExamInvigilator,
    TTExamSlot,
    TTVersion,
    TTViolation,
)
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient
from tests.timetable.engine.test_exam_scheduling import _small_exam_data


@pytest.fixture
def e1_env(tmp_path: Path):
    db_file = tmp_path / "tt_exam_e1.db"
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
        for role in ALL_ROLES:
            u = User(
                username=f"e1_{role}",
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
        yield db, SyncASGIClient(application), tokens
    finally:
        db.close()
        eng.dispose()


def _seed_term_with_template(client: SyncASGIClient, hdr: dict[str, str], name: str) -> int:
    tid = client.post("/timetable/terms", headers=hdr, json={"name": name}).json()["id"]
    files = {
        "file": (
            "tpl.xlsx",
            template_bytes(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    }
    bid = client.post(f"/timetable/terms/{tid}/import/preview", headers=hdr, files=files).json()["batch_id"]
    conf = client.post(f"/timetable/terms/{tid}/import/{bid}/confirm", headers=hdr)
    assert conf.status_code == 200
    return tid


def _wait_job(client: SyncASGIClient, hdr: dict[str, str], job_id: int, timeout_s: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last = {}
    while time.monotonic() < deadline:
        last = client.get(f"/timetable/jobs/{job_id}", headers=hdr).json()
        if last.get("status") in {"done", "failed", "cancelled"}:
            return last
        time.sleep(0.05)
    return last


def test_exam_setup_get_sync_removals_sort_order_zero_and_audit(e1_env) -> None:
    db, client, tokens = e1_env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = _seed_term_with_template(client, hdr, "E1 Setup Term")

    # 1. Fresh term returns has_setup=False
    empty = client.get(f"/timetable/terms/{tid}/exams/setup", headers=hdr)
    assert empty.status_code == 200
    assert empty.json()["has_setup"] is False

    # RBAC on GET setup
    assert client.get(f"/timetable/terms/{tid}/exams/setup").status_code == 401
    for role in ALL_ROLES:
        expected = 200 if role in {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN} else 403
        assert client.get(f"/timetable/terms/{tid}/exams/setup", headers=tokens[role]).status_code == expected

    # 2. Save setup with sort_order=0 on SECOND slot to prove 0 is never treated as falsy
    payload_v1 = {
        "exam_days": ["Day 1", "Day 2", "Day 3"],
        "slots": [
            {"code": "PM", "label": "Afternoon (8:00-11:00 EC)", "sort_order": 1},
            {"code": "AM", "label": "Morning (2:30-5:30 EC)", "sort_order": 0},
        ],
        "invigilators": [
            {"name": "Inv A", "available_days": ["Day 1", "Day 2"]},
            {"name": "Inv B", "available_days": []},
        ],
        "exams": [
            {
                "code": "EX-1",
                "course_code": "SE301",
                "course_name": "Database Systems",
                "section_codes": ["SE-3A"],
                "common_group": "",
                "invigilators": ["Inv A"],
                "min_capacity": 40,
            },
            {
                "code": "EX-2",
                "course_code": "SE302",
                "course_name": "Operating Systems",
                "section_codes": ["CS-3A"],
                "common_group": "",
                "invigilators": ["Inv B"],
                "min_capacity": 30,
            },
        ],
    }
    r_save = client.post(f"/timetable/terms/{tid}/exams/setup", headers=hdr, json=payload_v1)
    assert r_save.status_code == 200, r_save.text
    assert r_save.json()["warnings"] == []

    loaded = client.get(f"/timetable/terms/{tid}/exams/setup", headers=hdr).json()
    assert loaded["has_setup"] is True
    assert loaded["exam_days"] == ["Day 1", "Day 2", "Day 3"]
    # AM had sort_order=0 so it MUST come first with sort_order == 0
    assert loaded["slots"][0]["code"] == "AM"
    assert loaded["slots"][0]["sort_order"] == 0
    assert loaded["slots"][1]["code"] == "PM"
    assert loaded["slots"][1]["sort_order"] == 1

    # 3. Sync removal before any version exists deletes removed exam, slot, invigilator cleanly
    payload_v2 = {
        "exam_days": ["Day 1", "Day 2"],
        "slots": [{"code": "AM", "label": "Morning (2:30-5:30 EC)", "sort_order": 0}],
        "invigilators": [{"name": "Inv A", "available_days": []}],
        "exams": [payload_v1["exams"][0]],
    }
    r_sync = client.post(f"/timetable/terms/{tid}/exams/setup", headers=hdr, json=payload_v2)
    assert r_sync.status_code == 200
    assert r_sync.json()["warnings"] == []
    assert db.scalar(select(TTExam).where(TTExam.term_id == tid, TTExam.code == "EX-2")) is None
    assert db.scalar(select(TTExamSlot).where(TTExamSlot.term_id == tid, TTExamSlot.code == "PM")) is None
    assert db.scalar(select(TTExamInvigilator).where(TTExamInvigilator.term_id == tid, TTExamInvigilator.name == "Inv B")) is None

    # 4. Generate a version so EX-1 and AM are referenced by TTExamPlacement
    gen = client.post(f"/timetable/terms/{tid}/exams/generate", headers=hdr, json={"time_limit_seconds": 5, "random_seed": 1})
    job = _wait_job(client, hdr, gen.json()["job_id"])
    assert job["status"] == "done", job

    # Now try removing EX-1, AM, and Inv A -> kept with warnings (NO integrity error!)
    payload_v3 = {
        "exam_days": ["Day 1"],
        "slots": [{"code": "NEW-SLOT", "label": "Midday", "sort_order": 2}],
        "invigilators": [],
        "exams": [
            {
                "code": "EX-3",
                "course_code": "SE302",
                "course_name": "Operating Systems",
                "section_codes": ["CS-3A"],
                "common_group": "",
                "invigilators": [],
                "min_capacity": 30,
            }
        ],
    }
    r_ref = client.post(f"/timetable/terms/{tid}/exams/setup", headers=hdr, json=payload_v3)
    assert r_ref.status_code == 200, r_ref.text
    warns = r_ref.json()["warnings"]
    assert any("EX-1" in w for w in warns), warns
    assert any("AM" in w for w in warns), warns
    assert any("Inv A" in w for w in warns), warns

    # Audit log recorded exam_setup_update
    actions = {a.action for a in db.scalars(select(AuditLog))}
    assert "exam_setup_update" in actions


def test_exam_cancel_engine_and_api_saves_no_version(e1_env, monkeypatch) -> None:
    import app.modules.timetable.router as tt_router

    # 1. Pure engine honors pre-set cancel_event
    ev = threading.Event()
    ev.set()
    res = solve_exams(_small_exam_data(), time_limit_seconds=5, random_seed=1, cancel_event=ev)
    assert res.status == "CANCELLED"
    assert res.cancelled is True
    assert res.placements == ()

    # 2. API cancel interrupts a running exam solve and saves NO version
    db, client, tokens = e1_env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = _seed_term_with_template(client, hdr, "E1 Cancel Term")
    client.post(
        f"/timetable/terms/{tid}/exams/setup",
        headers=hdr,
        json={
            "exam_days": ["Day 1", "Day 2"],
            "slots": [{"code": "AM", "label": "Morning", "sort_order": 0}],
            "invigilators": [],
            "exams": [
                {
                    "code": "EX-1",
                    "course_code": "SE301",
                    "course_name": "Database Systems",
                    "section_codes": ["SE-3A"],
                    "common_group": "",
                    "invigilators": [],
                    "min_capacity": 40,
                }
            ],
        },
    )

    entered = threading.Event()
    real_solve = tt_router.solve_exams

    def _slow_solve(data, *, time_limit_seconds=None, random_seed=None, cancel_event=None):
        entered.set()
        if cancel_event is not None:
            cancel_event.wait(timeout=5.0)
        return real_solve(
            data,
            time_limit_seconds=time_limit_seconds,
            random_seed=random_seed,
            cancel_event=cancel_event,
        )

    monkeypatch.setattr(tt_router, "solve_exams", _slow_solve)

    gen = client.post(f"/timetable/terms/{tid}/exams/generate", headers=hdr, json={"time_limit_seconds": 10, "random_seed": 1})
    assert gen.status_code == 202
    job_id = gen.json()["job_id"]
    assert entered.wait(timeout=5.0)

    c_resp = client.post(f"/timetable/jobs/{job_id}/cancel", headers=hdr)
    assert c_resp.status_code == 200
    assert c_resp.json()["status"] == "cancelled"

    # Give worker thread time to exit and confirm status stays cancelled with no version saved
    time.sleep(0.3)
    st = client.get(f"/timetable/jobs/{job_id}", headers=hdr).json()
    assert st["status"] == "cancelled"
    assert st["version_id"] is None
    vers = list(db.scalars(select(TTVersion).where(TTVersion.term_id == tid, TTVersion.schedule_type == "exam")))
    assert vers == []


def test_exam_display_preserves_day_n_and_validator_checks_unknown_section_and_invigilator() -> None:
    # 1. display.py must NOT rewrite "Day 1" -> "Monday" for exam violations
    fmt = format_violation(
        "section_daily_limit",
        "Section 'cs-2a' has 2 exams on Day 1 (EX-1, EX-2).",
        None,
        schedule_type="exam",
    )
    assert "Day 1" in fmt["display_message"]
    assert "Monday" not in fmt["display_message"]
    assert rule_label("unknown_section") == "Unknown section"
    assert rule_label("unknown_invigilator") == "Unknown invigilator"

    # 2. validate_exams catches unknown section codes and unknown invigilators
    data = _small_exam_data()
    sol = solve_exams(data, time_limit_seconds=5, random_seed=1)
    assert validate_exams(data, sol.placements).ok

    bad_sec_exams = tuple(
        replace(e, section_codes=("NO-SUCH-SEC",)) if e.code == "EX-DB-CS2A" else e
        for e in data.exams
    )
    rep_sec = validate_exams(replace(data, exams=bad_sec_exams), sol.placements)
    assert rep_sec.count("unknown_section") == 1

    bad_inv_exams = tuple(
        replace(e, invigilators=("Ghost Invigilator",)) if e.code == "EX-DB-CS2A" else e
        for e in data.exams
    )
    rep_inv = validate_exams(replace(data, exams=bad_inv_exams), sol.placements)
    assert rep_inv.count("unknown_invigilator") == 1


def test_exam_viewer_enrichment_exports_draft_bookmarks_and_snapshot_resilience(e1_env) -> None:
    db, client, tokens = e1_env
    hdr = tokens[ROLE_TIMETABLE_OFFICER]
    tid = _seed_term_with_template(client, hdr, "E1 Snapshot Term")

    # Configure 3 days (Day 3 will be unused) and 2 slots
    client.post(
        f"/timetable/terms/{tid}/exams/setup",
        headers=hdr,
        json={
            "exam_days": ["Day 1", "Day 2", "Day 3"],
            "slots": [
                {"code": "PM", "label": "Afternoon (8:00-11:00 EC)", "sort_order": 1},
                {"code": "AM", "label": "Morning (2:30-5:30 EC)", "sort_order": 0},
            ],
            "invigilators": [{"name": "Inv One", "available_days": []}],
            "exams": [
                {
                    "code": "EX-B",
                    "course_code": "SE301",
                    "course_name": "Database Systems",
                    "section_codes": ["SE-3A"],
                    "common_group": "",
                    "invigilators": ["Inv One"],
                    "min_capacity": 40,
                },
                {
                    "code": "EX-A",
                    "course_code": "SE302",
                    "course_name": "Operating Systems",
                    "section_codes": ["CS-3A"],
                    "common_group": "",
                    "invigilators": [],
                    "min_capacity": 30,
                },
            ],
        },
    )

    gen = client.post(f"/timetable/terms/{tid}/exams/generate", headers=hdr, json={"time_limit_seconds": 5, "random_seed": 2})
    job = _wait_job(client, hdr, gen.json()["job_id"])
    assert job["status"] == "done", job
    vid = job["version_id"]

    # 1. Viewer API returns enriched placements + configured exam_days (including unused Day 3) & ordered slots
    ver_resp = client.get(f"/timetable/versions/{vid}", headers=hdr)
    assert ver_resp.status_code == 200
    vbody = ver_resp.json()
    assert vbody["exam_days"] == ["Day 1", "Day 2", "Day 3"]
    assert [s["code"] for s in vbody["exam_slots"]] == ["AM", "PM"]
    p0 = vbody["placements"][0]
    assert p0["course_code"] in {"SE301", "SE302"}
    assert p0["course_name"] in {"Database Systems", "Operating Systems"}
    assert p0["section_codes"]
    assert p0["slot_label"] in {"Morning (2:30-5:30 EC)", "Afternoon (8:00-11:00 EC)"}

    # Stored snapshot exists on TTVersion
    ver_row = db.get(TTVersion, vid)
    assert ver_row is not None and ver_row.exam_snapshot_json is not None

    # 2. Draft PDF has DRAFT watermark/badge AND bookmarks
    pdf_draft = client.get(f"/timetable/versions/{vid}/export/exam-pdf", headers=hdr)
    assert pdf_draft.status_code == 200
    doc = pymupdf.open(stream=pdf_draft.content, filetype="pdf")
    try:
        assert "DRAFT" in doc[0].get_text()
        toc = doc.get_toc()
        toc_titles = [entry[1] for entry in toc]
        assert "Master Schedule" in toc_titles, toc
        assert "Sections" in toc_titles, toc
    finally:
        doc.close()

    # 3. Published PDF omits DRAFT
    pub = client.post(f"/timetable/versions/{vid}/publish", headers=hdr)
    assert pub.status_code == 200, pub.text
    pdf_pub = client.get(f"/timetable/versions/{vid}/export/exam-pdf", headers=hdr)
    assert pdf_pub.status_code == 200
    doc_pub = pymupdf.open(stream=pdf_pub.content, filetype="pdf")
    try:
        assert "DRAFT" not in doc_pub[0].get_text()
    finally:
        doc_pub.close()

    # 4. Excel export sorted by (day_order, slot_order, exam_code) even when placements passed unsorted
    data_small = _small_exam_data()
    unsorted = (
        ExamPlacement("EX-SE-SE2A", "Day 3", "AFTERNOON", "R1"),
        ExamPlacement("EX-ECON-CS2A", "Day 1", "MORNING", "R1"),
        ExamPlacement("EX-ECON-CS2B", "Day 1", "MORNING", "R2"),
        ExamPlacement("EX-ECON-SE2A", "Day 1", "MORNING", "R3"),
        ExamPlacement("EX-ECON-SE2B", "Day 1", "MORNING", "R4"),
        ExamPlacement("EX-DB-CS2A", "Day 2", "AFTERNOON", "R1"),
        ExamPlacement("EX-DB-CS2B", "Day 2", "MORNING", "R2"),
        ExamPlacement("EX-SE-SE2B", "Day 3", "MORNING", "R3"),
    )
    xl_bytes = export_exam_excel(data_small, unsorted)
    wb = load_workbook(BytesIO(xl_bytes))
    ws = wb["Master Exam Schedule"]
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    order_keys = [(r[0], r[1], r[2]) for r in rows]
    assert order_keys[0][0] == "Day 1"
    assert order_keys[4] == ("Day 2", "2:30-5:30 (Morning)", "EX-DB-CS2B")
    assert order_keys[5] == ("Day 2", "8:00-11:00 (Afternoon)", "EX-DB-CS2A")
    assert order_keys[6][0] == "Day 3" and order_keys[6][1] == "2:30-5:30 (Morning)"
    assert order_keys[7][0] == "Day 3" and order_keys[7][1] == "8:00-11:00 (Afternoon)"

    # 5. Snapshot resilience: radically change live term exam_days after version was saved;
    #    older version STILL views and exports cleanly via its snapshot!
    r_edit = client.post(
        f"/timetable/terms/{tid}/exams/setup",
        headers=hdr,
        json={
            "exam_days": ["Completely Different Day 99"],
            "slots": [{"code": "AM", "label": "Renamed Morning", "sort_order": 0}],
            "invigilators": [],
            "exams": [
                {
                    "code": "EX-NEW",
                    "course_code": "SE302",
                    "course_name": "Changed Course",
                    "section_codes": ["CS-3A"],
                    "common_group": "",
                    "invigilators": [],
                    "min_capacity": 20,
                }
            ],
        },
    )
    assert r_edit.status_code == 200
    assert client.get(f"/timetable/versions/{vid}/export/exam-pdf", headers=hdr).status_code == 200
    assert client.get(f"/timetable/versions/{vid}/export/exam-excel", headers=hdr).status_code == 200
    v_after = client.get(f"/timetable/versions/{vid}", headers=hdr).json()
    assert v_after["exam_days"] == ["Day 1", "Day 2", "Day 3"]

    # 6. Exam violation in get_version preserves "Day 1"
    db.add(TTViolation(version_id=vid, kind="section_daily_limit", message="Clash on Day 1"))
    db.commit()
    v_viol = client.get(f"/timetable/versions/{vid}", headers=hdr).json()
    assert any("Day 1" in v["display_message"] and "Monday" not in v["display_message"] for v in v_viol["violations"])


def test_migration_0005_exam_snapshot_up_down_up_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "mig0005.db"
    backend_dir = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file.as_posix()}"}
    for args in (
        ["-m", "alembic", "upgrade", "head"],
        ["-m", "alembic", "downgrade", "0004_tt_manual_edits"],
        ["-m", "alembic", "upgrade", "head"],
    ):
        proc = subprocess.run([sys.executable, *args], cwd=backend_dir, env=env, capture_output=True, text=True)
        assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"
