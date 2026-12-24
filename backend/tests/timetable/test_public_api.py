"""T9 tests: public read-only timetable endpoints + full real-data end-to-end test."""

from __future__ import annotations

import time
from pathlib import Path

import pymupdf
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient

SAMPLE_REAL = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "sample_data"
    / "sample_input_real.xlsx"
)

FORBIDDEN_PUBLIC_KEYS = {
    "violations",
    "seed",
    "settings_json",
    "default_settings",
    "solver_status",
    "objective_value",
    "metrics",
    "created_by",
    "published_by",
    "manually_edited",
}


@pytest.fixture
def pub_env(tmp_path: Path):
    db_file = tmp_path / "tt_public.db"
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
            username="tt_pub_officer",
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


def _poll(client: SyncASGIClient, job_id: int, headers: dict[str, str], timeout: float = 45.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = client.get(f"/timetable/jobs/{job_id}", headers=headers).json()
        if body["status"] not in {"queued", "running"}:
            return body
        time.sleep(0.1)
    raise AssertionError(f"Job {job_id} timed out")


def test_public_endpoints_return_404_when_unpublished_and_hide_drafts(pub_env) -> None:
    _db, client, hdr = pub_env

    # Nothing published yet -> 404 (no auth required)
    assert client.get("/public/timetable/departments").status_code == 404
    assert client.get("/public/timetable/departments/COMPUTING/sections/SE-3A").status_code == 404

    # Create term, import template, generate DRAFT version -> still 404 publicly!
    term_id = client.post("/timetable/terms", headers=hdr, json={"name": "Draft Term"}).json()["id"]
    files = {"file": ("t.xlsx", template_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    bid = client.post(f"/timetable/terms/{term_id}/import/preview", headers=hdr, files=files).json()["batch_id"]
    client.post(f"/timetable/terms/{term_id}/import/{bid}/confirm", headers=hdr)
    gen = client.post(f"/timetable/terms/{term_id}/generate", headers=hdr, json={"time_limit_seconds": 5, "random_seed": 1}).json()
    done = _poll(client, gen["job_id"], hdr)
    assert done["status"] == "done"

    # Draft must NEVER be visible publicly
    assert client.get("/public/timetable/departments").status_code == 404

    # Publish -> now visible publicly without any Authorization header
    pub = client.post(f"/timetable/versions/{done['version_id']}/publish", headers=hdr)
    assert pub.status_code == 200

    depts = client.get("/public/timetable/departments")
    assert depts.status_code == 200
    dept_list = depts.json()
    assert len(dept_list) == 1
    dept_code = dept_list[0]["code"]

    grid_resp = client.get(f"/public/timetable/departments/{dept_code}/sections/SE-3A")
    assert grid_resp.status_code == 200
    body = grid_resp.json()
    assert body["section"]["code"] == "SE-3A"
    assert body["days"]
    assert body["rows"]
    # Zero officer-only / internal fields exposed
    assert FORBIDDEN_PUBLIC_KEYS.isdisjoint(body.keys())

    # Unpublish -> returns 404 again
    client.post(f"/timetable/versions/{done['version_id']}/unpublish", headers=hdr)
    assert client.get("/public/timetable/departments").status_code == 404


def test_end_to_end_anonymised_real_sample_import_generate_publish_public_and_pdf(pub_env) -> None:
    """Full E2E: import anonymised 30-section sample, generate, 0 violations, publish, read publicly, export PDF."""
    _db, client, hdr = pub_env

    term_id = client.post(
        "/timetable/terms",
        headers=hdr,
        json={"name": "BDU FC 2019 Sem I", "academic_year": "2019", "semester": "I"},
    ).json()["id"]

    raw = SAMPLE_REAL.read_bytes()
    files = {"file": ("sample_input_real.xlsx", raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    prev = client.post(f"/timetable/terms/{term_id}/import/preview", headers=hdr, files=files)
    assert prev.status_code == 200 and prev.json()["ok"] is True
    conf = client.post(f"/timetable/terms/{term_id}/import/{prev.json()['batch_id']}/confirm", headers=hdr)
    assert conf.status_code == 200
    assert conf.json()["counts"]["offerings"] == 386

    gen = client.post(
        f"/timetable/terms/{term_id}/generate",
        headers=hdr,
        json={"time_limit_seconds": 30, "random_seed": 1},
    )
    assert gen.status_code == 202
    done = _poll(client, gen.json()["job_id"], hdr, timeout=60.0)
    assert done["status"] == "done", done
    version_id = done["version_id"]

    ver = client.get(f"/timetable/versions/{version_id}", headers=hdr).json()
    assert ver["violations"] == []
    assert len(ver["placements"]) >= 386

    pub = client.post(f"/timetable/versions/{version_id}/publish", headers=hdr)
    assert pub.status_code == 200

    # Read publicly without login
    depts = client.get("/public/timetable/departments")
    assert depts.status_code == 200
    first_dept = depts.json()[0]
    first_sec = first_dept["sections"][0]["code"]
    sec_grid = client.get(
        f"/public/timetable/departments/{first_dept['code']}/sections/{first_sec}"
    )
    assert sec_grid.status_code == 200
    grid_body = sec_grid.json()
    assert FORBIDDEN_PUBLIC_KEYS.isdisjoint(grid_body.keys())
    assert any(
        cell.get("type") == "session"
        for row in grid_body["rows"]
        for cell in row
    )

    # Export PDF from stored version
    pdf_resp = client.get(
        f"/timetable/versions/{version_id}/export/pdf?sections=true&teachers=false&rooms=false",
        headers=hdr,
    )
    assert pdf_resp.status_code == 200
    doc = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    try:
        assert doc.page_count == 30
        assert "3:50-4:30" in doc[0].get_text()
    finally:
        doc.close()
