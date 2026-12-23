"""T5 API tests: officer routes, RBAC 401/403, background generation/regen/cancel, manual move/swap, publish/export, exams, audit."""

from __future__ import annotations

import time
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
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient


@pytest.fixture
def api_env(tmp_path: Path):
    db_file = tmp_path / "tt_api.db"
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
        yield db, SyncASGIClient(application)
    finally:
        db.close()
        eng.dispose()


def _make_headers(db: Session, role: str, username: str | None = None) -> dict[str, str]:
    uname = username or f"u_{role}"
    fac_id = get_or_create_default_faculty(db).id if role == ROLE_TIMETABLE_OFFICER else None
    u = User(
        username=uname,
        email=None,
        password_hash=hash_password("Pass!123"),
        role=role,
        faculty_id=fac_id,
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return {"Authorization": f"Bearer {create_access_token(u)}"}


def _poll_job(client: SyncASGIClient, job_id: int, headers: dict[str, str], timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        resp = client.get(f"/timetable/jobs/{job_id}", headers=headers)
        assert resp.status_code == 200
        last = resp.json()
        if last["status"] not in {"queued", "running"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish in {timeout}s: {last}")


def test_officer_routes_enforce_401_anonymous_and_403_other_roles(api_env) -> None:
    db, client = api_env

    # Anonymous gets 401
    assert client.get("/timetable/template").status_code == 401
    assert client.get("/timetable/terms").status_code == 401
    assert client.post("/timetable/terms", json={"name": "T1"}).status_code == 401

    for role in ALL_ROLES:
        hdr = _make_headers(db, role)
        r_tmpl = client.get("/timetable/template", headers=hdr)
        r_terms = client.get("/timetable/terms", headers=hdr)
        expected = 200 if role in {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN} else 403
        assert r_tmpl.status_code == expected, role
        assert r_terms.status_code == expected, role


def test_full_officer_lifecycle_generate_regenerate_move_publish_export_and_audit(api_env) -> None:
    db, client = api_env
    hdr = _make_headers(db, ROLE_TIMETABLE_OFFICER)

    # 1. Create term + download template
    t_resp = client.post("/timetable/terms", headers=hdr, json={"name": "2019 Sem I", "academic_year": "2019", "semester": "I"})
    assert t_resp.status_code == 201
    term_id = t_resp.json()["id"]

    tmpl_resp = client.get("/timetable/template", headers=hdr)
    assert tmpl_resp.status_code == 200
    assert len(tmpl_resp.content) > 1000

    # 2. Preview & confirm workbook into term
    files = {"file": ("template.xlsx", template_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    prev = client.post(f"/timetable/terms/{term_id}/import/preview", headers=hdr, files=files)
    assert prev.status_code == 200 and prev.json()["ok"] is True
    batch_id = prev.json()["batch_id"]

    conf = client.post(f"/timetable/terms/{term_id}/import/{batch_id}/confirm", headers=hdr)
    assert conf.status_code == 200
    assert conf.json()["counts"]["offerings"] == 3

    # 3. Generate in background & poll
    gen = client.post(f"/timetable/terms/{term_id}/generate", headers=hdr, json={"time_limit_seconds": 5, "random_seed": 7})
    assert gen.status_code == 202
    done = _poll_job(client, gen.json()["job_id"], hdr)
    assert done["status"] == "done", done
    v1_id = done["version_id"]

    # 4. Regenerate with fresh seed
    regen = client.post(f"/timetable/terms/{term_id}/regenerate", headers=hdr, json={"time_limit_seconds": 5})
    assert regen.status_code == 202
    assert regen.json()["seed"] != 7
    done2 = _poll_job(client, regen.json()["job_id"], hdr)
    assert done2["status"] == "done"

    versions = client.get(f"/timetable/terms/{term_id}/versions", headers=hdr).json()
    assert len(versions) == 2

    # 5. Inspect version with violations (0)
    v1 = client.get(f"/timetable/versions/{v1_id}", headers=hdr).json()
    assert v1["violations"] == []
    assert len(v1["placements"]) == 3

    # 6. Manual invalid move (wrong room type: move lecture into LAB-1) -> 422, rule named, stored timetable UNCHANGED
    lec = next(p for p in v1["placements"] if p["session_code"] == "SE301-LEC")
    placements_before = v1["placements"]
    bad_move = client.post(
        f"/timetable/versions/{v1_id}/move",
        headers=hdr,
        json={
            "session_code": "SE301-LEC",
            "occurrence": 0,
            "day": lec["day"],
            "start_block": "P1",
            "room_code": "LAB-1",
        },
    )
    assert bad_move.status_code == 422
    detail = bad_move.json()["detail"]
    assert "room_type" in detail["violation_kinds"]
    # Stored timetable must be completely unchanged
    v1_after_bad = client.get(f"/timetable/versions/{v1_id}", headers=hdr).json()
    assert v1_after_bad["placements"] == placements_before
    assert v1_after_bad["violations"] == []

    # 6b. Stored violation blocks publish (409) and both PDF & Excel export (409)
    from app.modules.timetable.models import TTViolation

    viol = TTViolation(version_id=v1_id, kind="room_clash", message="Injected clash")
    db.add(viol)
    db.commit()
    assert client.post(f"/timetable/versions/{v1_id}/publish", headers=hdr).status_code == 409
    assert client.get(f"/timetable/versions/{v1_id}/export/pdf", headers=hdr).status_code == 409
    assert client.get(f"/timetable/versions/{v1_id}/export/excel", headers=hdr).status_code == 409
    db.delete(viol)
    db.commit()

    # 7. Valid move -> 0 violations -> publish + PDF/Excel export succeed
    fix_move = client.post(
        f"/timetable/versions/{v1_id}/move",
        headers=hdr,
        json={
            "session_code": "SE301-LEC",
            "occurrence": 0,
            "day": 5,
            "start_block": "P1",
            "room_code": "LH-1",
        },
    )
    assert fix_move.status_code == 200
    assert fix_move.json()["ok"] is True

    pub = client.post(f"/timetable/versions/{v1_id}/publish", headers=hdr)
    assert pub.status_code == 200 and pub.json()["status"] == "published"

    # Second published version replaces the first cleanly via unpublish/publish
    v2_id = done2["version_id"]
    pub2 = client.post(f"/timetable/versions/{v2_id}/publish", headers=hdr)
    assert pub2.status_code == 200 and pub2.json()["status"] == "published"
    assert client.get(f"/timetable/versions/{v1_id}", headers=hdr).json()["status"] == "draft"
    # Publish v1 back for export check
    assert client.post(f"/timetable/versions/{v1_id}/publish", headers=hdr).status_code == 200

    pdf_resp = client.get(f"/timetable/versions/{v1_id}/export/pdf?sections=true&teachers=true&rooms=true", headers=hdr)
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF")
    doc = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    try:
        assert doc.page_count >= 2
        assert "3:50-4:30" in doc[0].get_text()
    finally:
        doc.close()

    xl_resp = client.get(f"/timetable/versions/{v1_id}/export/excel", headers=hdr)
    assert xl_resp.status_code == 200
    wb = load_workbook(BytesIO(xl_resp.content))
    assert "Rooms" in wb.sheetnames

    unpub = client.post(f"/timetable/versions/{v1_id}/unpublish", headers=hdr)
    assert unpub.status_code == 200 and unpub.json()["status"] == "draft"

    # 8. Verify audit trail covers import_commit, generate, regenerate, manual_edit, publish, unpublish, export
    actions = {row.action for row in db.scalars(select(AuditLog))}
    assert {
        "import_commit",
        "timetable_generate",
        "timetable_regenerate",
        "timetable_manual_edit",
        "timetable_publish",
        "timetable_unpublish",
        "timetable_export",
    }.issubset(actions)


def test_exam_schedule_endpoints_on_same_term(api_env) -> None:
    db, client = api_env
    hdr = _make_headers(db, ROLE_ADMIN)

    term_id = client.post("/timetable/terms", headers=hdr, json={"name": "Exam Term"}).json()["id"]
    files = {"file": ("t.xlsx", template_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    bid = client.post(f"/timetable/terms/{term_id}/import/preview", headers=hdr, files=files).json()["batch_id"]
    client.post(f"/timetable/terms/{term_id}/import/{bid}/confirm", headers=hdr)

    setup = client.post(
        f"/timetable/terms/{term_id}/exams/setup",
        headers=hdr,
        json={
            "exam_days": ["Day 1", "Day 2", "Day 3"],
            "slots": [
                {"code": "MORNING", "label": "2:30-5:30", "sort_order": 0},
                {"code": "AFTERNOON", "label": "8:00-11:00", "sort_order": 1},
            ],
            "invigilators": [{"name": "Inv A", "available_days": []}],
            "exams": [
                {
                    "code": "EX-1",
                    "course_code": "SE301",
                    "course_name": "Database Systems",
                    "section_codes": ["SE-3A"],
                    "common_group": "CMN-1",
                    "invigilators": ["Inv A"],
                    "min_capacity": 60,
                },
                {
                    "code": "EX-2",
                    "course_code": "SE301",
                    "course_name": "Database Systems",
                    "section_codes": ["CS-3A"],
                    "common_group": "CMN-1",
                    "invigilators": [],
                    "min_capacity": 40,
                },
            ],
        },
    )
    assert setup.status_code == 200, setup.text

    gen = client.post(f"/timetable/terms/{term_id}/exams/generate", headers=hdr, json={"time_limit_seconds": 5, "random_seed": 1})
    assert gen.status_code == 202
    done = _poll_job(client, gen.json()["job_id"], hdr)
    assert done["status"] == "done", done
    v = client.get(f"/timetable/versions/{done['version_id']}", headers=hdr).json()
    assert v["schedule_type"] == "exam"
    assert v["violations"] == []
    assert len(v["placements"]) == 2
    # Common group CMN-1 synchronized on exact same day & slot
    assert (v["placements"][0]["day"], v["placements"][0]["slot_code"]) == (
        v["placements"][1]["day"],
        v["placements"][1]["slot_code"],
    )


def test_cancel_running_job_and_startup_recovery(api_env) -> None:
    from app.modules.timetable.models import TTGenerationJob
    from app.modules.timetable.repository import mark_running_jobs_failed

    db, client = api_env
    hdr = _make_headers(db, ROLE_TIMETABLE_OFFICER, "tt_cancel")
    term_id = client.post("/timetable/terms", headers=hdr, json={"name": "Cancel Term"}).json()["id"]

    # Create a running job and cancel it via API
    job = TTGenerationJob(term_id=term_id, schedule_type="class", status="running")
    db.add(job)
    db.commit()
    db.refresh(job)

    cancel_resp = client.post(f"/timetable/jobs/{job.id}/cancel", headers=hdr)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    # Startup recovery marks orphaned running jobs as failed
    orphan = TTGenerationJob(term_id=term_id, schedule_type="class", status="running")
    db.add(orphan)
    db.commit()
    db.refresh(orphan)
    assert mark_running_jobs_failed(db) == 1
    db.commit()
    assert client.get(f"/timetable/jobs/{orphan.id}", headers=hdr).json()["status"] == "failed"


def test_regenerate_respects_10_version_cap_and_protects_published(api_env) -> None:
    from app.modules.timetable.models import TTVersion

    db, client = api_env
    hdr = _make_headers(db, ROLE_TIMETABLE_OFFICER, "tt_cap")
    term_id = client.post("/timetable/terms", headers=hdr, json={"name": "Cap Term"}).json()["id"]
    files = {"file": ("t.xlsx", template_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    bid = client.post(f"/timetable/terms/{term_id}/import/preview", headers=hdr, files=files).json()["batch_id"]
    client.post(f"/timetable/terms/{term_id}/import/{bid}/confirm", headers=hdr)

    # Generate v1 and publish it with artificially high objective so it would be worst if unprotected
    gen = client.post(f"/timetable/terms/{term_id}/generate", headers=hdr, json={"time_limit_seconds": 5, "random_seed": 1}).json()
    v1_id = _poll_job(client, gen["job_id"], hdr)["version_id"]
    v1_obj = db.get(TTVersion, v1_id)
    v1_obj.objective_value = 99999.0
    db.commit()
    assert client.post(f"/timetable/versions/{v1_id}/publish", headers=hdr).status_code == 200

    # Add 9 draft versions directly to reach 10, then regenerate an 11th via API
    for i in range(2, 11):
        db.add(
            TTVersion(
                term_id=term_id,
                schedule_type="class",
                version_number=i,
                status="draft",
                seed=i,
                solver_status="FEASIBLE",
                objective_value=float(i * 100),
                settings_json={},
                metrics_json={},
            )
        )
    db.commit()

    regen = client.post(f"/timetable/terms/{term_id}/regenerate", headers=hdr, json={"time_limit_seconds": 5}).json()
    assert regen["seed"] not in set(range(1, 11))
    done = _poll_job(client, regen["job_id"], hdr)
    assert done["status"] == "done"

    versions = client.get(f"/timetable/terms/{term_id}/versions", headers=hdr).json()
    assert len(versions) == 10
    assert any(v["id"] == v1_id and v["status"] == "published" for v in versions)
