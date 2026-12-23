"""Tests for the four closed timetable API gaps:
1. Officer grid (GET /timetable/versions/{id}/grid) & resource keys (GET /timetable/versions/{id}/resources)
2. Version list summary metrics & violations_count (GET /timetable/terms/{id}/versions)
3. Per-term import batch history (GET /timetable/terms/{id}/import/batches)
4. Server-side preview cancel with audit (POST /timetable/terms/{id}/import/{batch_id}/cancel)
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
from app.core.imports import ImportBatch
import app.core.models  # noqa: F401
from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.models import TTViolation
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def gaps_env(tmp_path: Path):
    db_file = tmp_path / "tt_gaps.db"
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


def _make_role_headers(db: Session) -> dict[str, dict[str, str]]:
    computing = get_or_create_default_faculty(db)
    out: dict[str, dict[str, str]] = {}
    for role in ALL_ROLES:
        u = User(
            username=f"gap_{role}",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=role,
            faculty_id=computing.id if role == ROLE_TIMETABLE_OFFICER else None,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        out[role] = {"Authorization": f"Bearer {create_access_token(u)}"}
    return out


def _poll_job(client: SyncASGIClient, job_id: int, headers: dict[str, str], timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        r = client.get(f"/timetable/jobs/{job_id}", headers=headers)
        assert r.status_code == 200
        last = r.json()
        if last["status"] not in {"queued", "running"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish: {last}")


def _seed_term_and_version(client: SyncASGIClient, headers: dict[str, str], name: str = "Gap Term 1") -> tuple[int, int]:
    term_id = client.post(
        "/timetable/terms",
        headers=headers,
        json={"name": name, "academic_year": "2019 EC", "semester": "I"},
    ).json()["id"]
    files = {"file": ("template.xlsx", template_bytes(), XLSX_MIME)}
    prev = client.post(f"/timetable/terms/{term_id}/import/preview", headers=headers, files=files)
    assert prev.status_code == 200 and prev.json()["ok"]
    batch_id = prev.json()["batch_id"]
    conf = client.post(f"/timetable/terms/{term_id}/import/{batch_id}/confirm", headers=headers)
    assert conf.status_code == 200
    gen = client.post(
        f"/timetable/terms/{term_id}/generate",
        headers=headers,
        json={"time_limit_seconds": 15},
    )
    assert gen.status_code == 202
    done = _poll_job(client, gen.json()["job_id"], headers)
    assert done["status"] == "done" and done["version_id"] is not None
    return term_id, int(done["version_id"])


def test_officer_resources_and_grid_for_section_teacher_room(gaps_env) -> None:
    db, client = gaps_env
    role_hdrs = _make_role_headers(db)
    hdr = role_hdrs[ROLE_TIMETABLE_OFFICER]
    admin_hdr = role_hdrs[ROLE_ADMIN]

    term_id, version_id = _seed_term_and_version(client, hdr)

    # 1. Resources endpoint
    res_resp = client.get(f"/timetable/versions/{version_id}/resources", headers=hdr)
    assert res_resp.status_code == 200
    resources = res_resp.json()
    assert resources["version_id"] == version_id
    assert resources["term_id"] == term_id
    assert len(resources["sections"]) >= 1
    assert len(resources["teachers"]) >= 1
    assert len(resources["rooms"]) >= 1

    assert any(s["key"] == "SE-3A" for s in resources["sections"])
    assert any(t["key"] == "Dr. Abebe Kebede" for t in resources["teachers"])
    assert any(r["key"] == "LH-1" for r in resources["rooms"])

    sec_key = "SE-3A"
    teacher_key = "Dr. Abebe Kebede"
    room_key = "LH-1"

    # Empty section (CS-3A has no offerings in template) still returns 200 with empty cells
    empty_sec = client.get(
        f"/timetable/versions/{version_id}/grid?kind=section&key=CS-3A",
        headers=hdr,
    )
    assert empty_sec.status_code == 200
    assert empty_sec.json()["cells"] == []

    # 2. Officer grid by section, teacher, and room
    for kind, key in [("section", sec_key), ("teacher", teacher_key), ("room", room_key)]:
        g_resp = client.get(
            f"/timetable/versions/{version_id}/grid?kind={kind}&key={key}",
            headers=hdr,
        )
        assert g_resp.status_code == 200, (kind, key, g_resp.text)
        g = g_resp.json()
        assert g["version_id"] == version_id
        assert g["kind"] == kind
        assert g["manually_edited"] is False
        assert g["days"] == ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
        assert len(g["cells"]) >= 1, (kind, key)
        # Same rows/lunch/time-label structure as public grid (including 3:50-4:30)
        time_labels = [
            cell.get("label")
            for row in g["rows"]
            for cell in row
            if cell.get("type") == "time"
        ]
        assert "3:50-4:30" in time_labels
        assert any(cell.get("type") == "lunch" for row in g["rows"] for cell in row)

    # Verify structured cell metadata fields on section grid
    sec_grid = client.get(
        f"/timetable/versions/{version_id}/grid?kind=section&key={sec_key}",
        headers=admin_hdr,
    ).json()
    assert len(sec_grid["cells"]) >= 1
    sample = sec_grid["cells"][0]
    for field in (
        "session_code",
        "occurrence",
        "day",
        "day_name",
        "start",
        "end",
        "start_block",
        "end_block",
        "course_code",
        "course_name",
        "session_type",
        "group",
        "teachers",
        "sections",
        "section_codes",
        "room",
        "room_display",
        "lines",
        "manually_edited",
    ):
        assert field in sample, f"Missing field {field} in cell"
    assert sample["session_type"] in {"Lec", "Tut", "Lab", "Lec & Tut"}
    assert sample["group"] in {None, "G1", "G2"}
    assert isinstance(sample["teachers"], list) and len(sample["teachers"]) >= 1
    assert isinstance(sample["sections"], list) and len(sample["sections"]) >= 1
    assert sample["manually_edited"] is False

    # Verify group lab metadata (G1/G2) exists on template workbook
    has_group_lab = any(c["group"] in {"G1", "G2"} and c["session_type"] == "Lab" for c in sec_grid["cells"])
    assert has_group_lab

    # Verify manually_edited flips to True after a valid move
    target = sample
    # Find a free teaching slot on another day/period for that session
    moved = False
    for day in (5, 4, 3, 2, 1):
        for blk in ("P8", "P6", "P3", "P1"):
            mv = client.post(
                f"/timetable/versions/{version_id}/move",
                headers=hdr,
                json={
                    "session_code": target["session_code"],
                    "occurrence": target["occurrence"],
                    "day": day,
                    "start_block": blk,
                    "room_code": target["room"],
                },
            )
            if mv.status_code == 200:
                moved = True
                break
        if moved:
            break
    assert moved, "Expected at least one valid move slot on template schedule"
    after_grid = client.get(
        f"/timetable/versions/{version_id}/grid?kind=section&key={sec_key}",
        headers=hdr,
    ).json()
    assert after_grid["manually_edited"] is True
    assert all(c["manually_edited"] is True for c in after_grid["cells"])

    # 3. Error cases
    assert client.get("/timetable/versions/99999/resources", headers=hdr).status_code == 404
    assert client.get("/timetable/versions/99999/grid?kind=section&key=X", headers=hdr).status_code == 404
    assert client.get(f"/timetable/versions/{version_id}/grid?kind=invalid&key={sec_key}", headers=hdr).status_code == 400
    assert client.get(f"/timetable/versions/{version_id}/grid?kind=section&key=", headers=hdr).status_code == 400
    assert client.get(f"/timetable/versions/{version_id}/grid?kind=section&key=NO_SUCH_SEC", headers=hdr).status_code == 404
    assert client.get(f"/timetable/versions/{version_id}/grid?kind=teacher&key=NO_SUCH_T", headers=hdr).status_code == 404
    assert client.get(f"/timetable/versions/{version_id}/grid?kind=room&key=NO_SUCH_R", headers=hdr).status_code == 404

    # 4. RBAC: 401 anonymous, 403 all other roles, 200 for officer & admin
    assert client.get(f"/timetable/versions/{version_id}/resources").status_code == 401
    assert client.get(f"/timetable/versions/{version_id}/grid?kind=section&key={sec_key}").status_code == 401
    for role, h in role_hdrs.items():
        expected = 200 if role in {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN} else 403
        assert client.get(f"/timetable/versions/{version_id}/resources", headers=h).status_code == expected, role
        assert (
            client.get(f"/timetable/versions/{version_id}/grid?kind=section&key={sec_key}", headers=h).status_code
            == expected
        ), role


def test_list_versions_includes_violations_count_and_summary_metrics(gaps_env) -> None:
    db, client = gaps_env
    role_hdrs = _make_role_headers(db)
    hdr = role_hdrs[ROLE_TIMETABLE_OFFICER]

    term_id, version_id = _seed_term_and_version(client, hdr, name="Metrics Term")

    r0 = client.get(f"/timetable/terms/{term_id}/versions?schedule_type=class", headers=hdr)
    assert r0.status_code == 200
    items = r0.json()
    assert len(items) == 1
    v = items[0]
    assert v["id"] == version_id
    assert v["violations_count"] == 0
    assert isinstance(v["metrics"], dict)
    assert "total_gaps" in v["metrics"]
    assert "group_days_over_8_periods" in v["metrics"]
    assert "sections_using_more_than_one_room" in v["metrics"]
    # Bulky list omitted from summary list payload
    assert "rooms_per_section" not in v["metrics"]

    # Insert 2 violations and verify violations_count reflects 2
    db.add_all(
        [
            TTViolation(version_id=version_id, kind="room_clash", message="Overlap 1"),
            TTViolation(version_id=version_id, kind="teacher_clash", message="Overlap 2"),
        ]
    )
    db.commit()

    r1 = client.get(f"/timetable/terms/{term_id}/versions?schedule_type=class", headers=hdr)
    assert r1.status_code == 200
    assert r1.json()[0]["violations_count"] == 2

    # RBAC: 401 anonymous, 403 non-timetable roles, 200 officer & admin
    assert client.get(f"/timetable/terms/{term_id}/versions").status_code == 401
    for role, h in role_hdrs.items():
        expected = 200 if role in {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN} else 403
        assert client.get(f"/timetable/terms/{term_id}/versions", headers=h).status_code == expected, role


def test_term_import_history_and_server_side_cancel_with_audit(gaps_env) -> None:
    db, client = gaps_env
    role_hdrs = _make_role_headers(db)
    hdr = role_hdrs[ROLE_TIMETABLE_OFFICER]
    admin_hdr = role_hdrs[ROLE_ADMIN]

    term1 = client.post("/timetable/terms", headers=hdr, json={"name": "Hist Term 1"}).json()["id"]
    term2 = client.post("/timetable/terms", headers=hdr, json={"name": "Hist Term 2"}).json()["id"]

    files1 = {"file": ("first.xlsx", template_bytes(), XLSX_MIME)}
    files2 = {"file": ("second.xlsx", template_bytes(), XLSX_MIME)}
    files_other = {"file": ("other_term.xlsx", template_bytes(), XLSX_MIME)}

    # Preview 1 on term1 -> confirm
    b1 = client.post(f"/timetable/terms/{term1}/import/preview", headers=hdr, files=files1).json()["batch_id"]
    assert client.post(f"/timetable/terms/{term1}/import/{b1}/confirm", headers=hdr).status_code == 200

    # Preview 2 on term1 -> cancel server-side
    b2 = client.post(f"/timetable/terms/{term1}/import/preview", headers=hdr, files=files2).json()["batch_id"]

    # Preview on term2 (must not appear in term1 history or be cancellable under term1)
    b_other = client.post(f"/timetable/terms/{term2}/import/preview", headers=hdr, files=files_other).json()["batch_id"]

    # Wrong-term cancel is 404
    assert client.post(f"/timetable/terms/{term1}/import/{b_other}/cancel", headers=hdr).status_code == 404
    # Unknown term / unknown batch -> 404
    assert client.post(f"/timetable/terms/99999/import/{b2}/cancel", headers=hdr).status_code == 404
    assert client.post(f"/timetable/terms/{term1}/import/99999/cancel", headers=hdr).status_code == 404
    # Cancelling already-committed batch -> 409
    assert client.post(f"/timetable/terms/{term1}/import/{b1}/cancel", headers=hdr).status_code == 409

    # RBAC before actually cancelling b2: 401 anonymous, 403 non-timetable roles
    assert client.post(f"/timetable/terms/{term1}/import/{b2}/cancel").status_code == 401
    for role, h in role_hdrs.items():
        if role not in {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN}:
            assert client.post(f"/timetable/terms/{term1}/import/{b2}/cancel", headers=h).status_code == 403, role

    # Cancel b2 succeeds
    c_resp = client.post(f"/timetable/terms/{term1}/import/{b2}/cancel", headers=hdr)
    assert c_resp.status_code == 200
    assert c_resp.json() == {"batch_id": b2, "term_id": term1, "status": "cancelled"}

    # Payload wiped and audit log recorded
    db.expire_all()
    stored_b2 = db.get(ImportBatch, b2)
    assert stored_b2 is not None
    assert stored_b2.status == "cancelled"
    assert stored_b2.preview_payload is None

    audit_row = db.scalar(
        select(AuditLog).where(
            AuditLog.action == "import_cancel",
            AuditLog.entity_type == "timetable_term_workbook",
            AuditLog.entity_id == b2,
        )
    )
    assert audit_row is not None
    assert audit_row.details["term_id"] == term1
    assert audit_row.details["filename"] == "second.xlsx"

    # Re-cancelling or confirming a cancelled batch -> 409
    assert client.post(f"/timetable/terms/{term1}/import/{b2}/cancel", headers=admin_hdr).status_code == 409
    assert client.post(f"/timetable/terms/{term1}/import/{b2}/confirm", headers=hdr).status_code == 409

    # Per-term import history for term1 returns [b2 (cancelled), b1 (committed)] and NOT b_other
    h_resp = client.get(f"/timetable/terms/{term1}/import/batches", headers=hdr)
    assert h_resp.status_code == 200
    batches = h_resp.json()
    assert [b["batch_id"] for b in batches] == [b2, b1]
    assert batches[0]["status"] == "cancelled"
    assert batches[0]["filename"] == "second.xlsx"
    assert batches[1]["status"] == "committed"
    assert batches[1]["filename"] == "first.xlsx"
    assert batches[1]["committed_at"] is not None
    for item in batches:
        assert item["term_id"] == term1
        assert "term_id" not in item["counts"]

    # Term2 history only contains b_other
    h2 = client.get(f"/timetable/terms/{term2}/import/batches", headers=admin_hdr).json()
    assert [b["batch_id"] for b in h2] == [b_other]
    assert h2[0]["status"] == "preview"

    # Unknown term history -> 404
    assert client.get("/timetable/terms/99999/import/batches", headers=hdr).status_code == 404

    # History RBAC: 401 anonymous, 403 non-timetable roles, 200 officer & admin
    assert client.get(f"/timetable/terms/{term1}/import/batches").status_code == 401
    for role, h in role_hdrs.items():
        expected = 200 if role in {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN} else 403
        assert client.get(f"/timetable/terms/{term1}/import/batches", headers=h).status_code == expected, role
